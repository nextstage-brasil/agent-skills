#!/usr/bin/env python3
"""Deterministic gate for ns-qa-homologation. Stdlib only.

Modes (exactly one):
  --check-profile PATH   QA profile Markdown (one fenced yaml block); provider auto: local environment cache
                         present, fresh, answered (else exit 3), not validated -> L1 cap, env_cache_sha256 printed
  --check-plan RUN_DIR   L0 artifacts RUN_DIR/acceptance.yml + RUN_DIR/plan.yml (+ issue-lines.json:
                         every issue criteria line maps to an AC or an exclusion; required from 0.8.0)
  --check-ledger PATH    qa-ledger.json; evidence/JUnit paths relative to the run dir
                         (--evidence-dir, default: ledger dir); RUN_DIR/plan.yml, when present,
                         must match the ledger scenarios ("plan_checked"); required once
                         RUN_DIR/run.json shows Q4 passed
  --check-run PATH       run.json manifest (schema + run-owned resource rules)
  --check-resume PATH    run.json of an earlier run of the same dev issue + --mr-head SHA|none (MR head read now):
                         action resume / superseded (marks run.json superseded) / done (scripts/qa_resume.py)
  --check-env PATH       stdout JSON of one qa-env subcommand (optional --run-id)
  --verdict PATH         Q7 verdict of qa-ledger.json (needs --profile); ledger must pass
                         --check-ledger first; writes RUN_DIR/verdict.json (references/verdict-rubric.md)

Exit codes:
  0  consistent (ledger may report blocked=true; run may report paused=true); verdict computed; resume decided
  2  rejected: plan, ledger, run manifest or qa-env output inconsistent; reasons in JSON "errors"
  3  invalid input: invalid profile, unreadable/unparseable file, bad usage
Exit 1 is never returned by design (unlike ns-judge, where 1 = skip scripts);
a Python traceback (exit 1) means a script bug. Homologation score: qa_judge.py.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": None, "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import (  # noqa: E402
    RUN_FILE,
    VERDICT_FILE,
    checked_ledger,
    checked_plan,
    read_json,
    require_profile_pin,
)
from qa_common import InvalidInput, Rejected, utc_timestamp, write_json_atomic  # noqa: E402
from qa_env_cache import assess  # noqa: E402
from qa_env_rules import check_env_output  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_policy import load_policy  # noqa: E402
from qa_profile_rules import ProfileReport, check_profile  # noqa: E402
from qa_resume import NO_MR, SUPERSEDED, decide, mark_superseded  # noqa: E402
from qa_run_rules import AUTO_PROVIDER, check_run  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402
from qa_verdict_rules import evaluate  # noqa: E402
from qa_yaml_lite import YamlLiteError  # noqa: E402

ENV_CACHE_CAP = "L1"  # an environment recipe not yet proven by a healthy run caps autonomy like `# inferred`
EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
_SHA = re.compile(r"^[0-9a-f]{7,64}$")
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output(None).emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _run_profile(args: argparse.Namespace) -> tuple[int, dict]:
    try:
        report = check_profile(
            Path(args.check_profile), Path(args.repo).resolve(), load_schema(TEMPLATES / "qa-profile.schema.json")
        )
    except OSError as exc:
        raise InvalidInput(f"profile: {exc.strerror or exc}") from exc
    except (YamlLiteError, UnicodeDecodeError) as exc:
        raise InvalidInput(f"profile: {exc}") from exc
    if report.provider == AUTO_PROVIDER and not report.errors:
        _with_env_cache(report, Path(args.repo).resolve())
    return (EXIT_OK if not report.errors else EXIT_INVALID), report.as_dict()


def _with_env_cache(report: ProfileReport, repo: Path) -> None:
    """provider auto (Q0 only, not every profile reader): cache present, fresh, answered; not yet validated by a
    healthy run -> effective level capped at L1. Pins the recipe hash for run.json."""
    assessment = assess(repo)
    report.errors.extend(assessment.errors)
    report.env_cache_sha256 = assessment.recipe_sha256
    if assessment.cap_reason and not assessment.errors:
        report.add_cap(ENV_CACHE_CAP, assessment.cap_reason)


def _run_plan(args: argparse.Namespace) -> tuple[int, dict]:
    report = checked_plan(Path(args.check_plan))
    return (EXIT_OK if not report.errors else EXIT_REJECTED), report.as_dict()


def _ledger_run_dir(args: argparse.Namespace, path: Path) -> Path:
    return Path(args.evidence_dir) if args.evidence_dir else path.resolve().parent


def _run_ledger(args: argparse.Namespace) -> tuple[int, dict]:
    path = Path(args.check_ledger)
    report = checked_ledger(path, _ledger_run_dir(args, path)).report
    return (EXIT_OK if not report.errors else EXIT_REJECTED), report.as_dict()


def _require_run_profile(run_dir: Path, profile: Path) -> None:
    """When the run manifest exists, the profile must be the one hashed at Q0."""
    path = run_dir / RUN_FILE
    if not path.exists():
        return
    run = read_json(path, RUN_FILE)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    require_profile_pin(run, profile)


def _run_verdict(args: argparse.Namespace) -> tuple[int, dict]:
    if args.profile is None:
        raise InvalidInput("usage: --verdict needs --profile <qa-profile.md>")
    policy = load_policy(Path(args.profile), Path(args.repo).resolve())
    path = Path(args.verdict)
    run_dir = _ledger_run_dir(args, path)
    _require_run_profile(run_dir, Path(args.profile))
    checked = checked_ledger(path, run_dir)
    if checked.report.errors:
        return EXIT_REJECTED, {"ok": False, "errors": [f"ledger rejected: {error}" for error in checked.report.errors]}
    verdict = evaluate(checked.ledger, checked.report.blocked_reasons, policy, checked.report.commit)
    target = run_dir / VERDICT_FILE
    try:
        write_json_atomic(target, verdict)
    except OSError as exc:
        raise InvalidInput(f"{VERDICT_FILE}: {exc.strerror or exc}") from exc
    return EXIT_OK, {"ok": True, "errors": [], "verdict_file": str(target), **verdict}


def _run_manifest(args: argparse.Namespace) -> tuple[int, dict]:
    report = check_run(read_json(Path(args.check_run), "run"), load_schema(TEMPLATES / "qa-run.schema.json"))
    return (EXIT_OK if not report.errors else EXIT_REJECTED), report.as_dict()


def _run_resume(args: argparse.Namespace) -> tuple[int, dict]:
    """May the run continue? The MR head moved (or appeared / vanished) -> superseded, recorded in run.json."""
    if args.mr_head is None or not (args.mr_head == NO_MR or _SHA.match(args.mr_head)):
        raise InvalidInput(f"--check-resume needs --mr-head <commit sha read with read_merge_request> or {NO_MR}")
    path = Path(args.check_resume)
    run = read_json(path, "run")
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        return EXIT_REJECTED, {"ok": False, "errors": [f"run.json {error}" for error in report.errors]}
    decision = decide(run, args.mr_head)
    if decision.action == SUPERSEDED and "superseded" not in run:
        mark_superseded(run, args.mr_head, utc_timestamp())
        write_json_atomic(path, run)
    return EXIT_OK, {"ok": True, "errors": [], **decision.as_dict()}


def _run_env(args: argparse.Namespace) -> tuple[int, dict]:
    report = check_env_output(
        read_json(Path(args.check_env), "qa-env output"),
        load_schema(TEMPLATES / "qa-env-output.schema.json"),
        args.run_id,
    )
    return (EXIT_OK if not report.errors else EXIT_REJECTED), report.as_dict()


_MODES = {
    "check_profile": ("profile", _run_profile),
    "check_plan": ("plan", _run_plan),
    "check_ledger": ("ledger", _run_ledger),
    "check_run": ("run", _run_manifest),
    "check_resume": ("resume", _run_resume),
    "check_env": ("env", _run_env),
    "verdict": ("verdict", _run_verdict),
}
_ATTRIBUTE = {mode: attribute for attribute, (mode, _runner) in _MODES.items()}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation deterministic gate")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--check-profile", metavar="PROFILE_MD")
    group.add_argument("--check-plan", metavar="RUN_DIR")
    group.add_argument("--check-ledger", metavar="LEDGER_JSON")
    group.add_argument("--check-run", metavar="RUN_JSON")
    group.add_argument("--check-resume", metavar="RUN_JSON")
    group.add_argument("--check-env", metavar="QA_ENV_OUTPUT_JSON")
    group.add_argument("--verdict", metavar="LEDGER_JSON")
    parser.add_argument("--profile", metavar="PROFILE_MD", help="--verdict: QA profile (verdict.*, execution.runner)")
    parser.add_argument("--repo", default=".", help="repo root (tracker.status_source, environment cache)")
    parser.add_argument("--evidence-dir", metavar="RUN_DIR",
                        help="run dir that ledger evidence/JUnit paths are relative to (default: ledger dir)")
    parser.add_argument("--run-id", help="--check-env: expected run_id")
    parser.add_argument("--mr-head", help=f"--check-resume: MR head sha read now, or {NO_MR}")
    add_verbose(parser)
    return parser.parse_args(argv)


# Compact success summary per mode (None = the whole result: small reports the next step reads).
_SUMMARIES = {
    "profile": ("autonomy_declared", "autonomy_effective", "autonomy_caps", "inferred", "warnings",
                "profile_sha256", "env_cache_sha256", "skill_version"),
    "verdict": ("verdict", "label_key", "confidence"),
}


def _output(args: argparse.Namespace, mode: str, payload: dict) -> Output:
    path = Path(getattr(args, _ATTRIBUTE[mode]))
    run_dir = Path(args.evidence_dir) if args.evidence_dir else (path if path.is_dir() else path.resolve().parent)
    output = Output(mode, verbose=args.verbose, errors_dir=run_dir if mode in ("plan", "ledger", "verdict") else None)
    if mode in _SUMMARIES:
        output.summary = {key: payload[key] for key in _SUMMARIES[mode] if key in payload}
    if payload.get("verdict_file"):
        output.wrote = [payload["verdict_file"]]
    return output


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    attribute = next(name for name in _MODES if getattr(args, name) is not None)
    mode, runner = _MODES[attribute]
    try:
        code, payload = runner(args)
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    _output(args, mode, payload).emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
