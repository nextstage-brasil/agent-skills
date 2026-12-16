#!/usr/bin/env python3
"""report.md renderer for ns-qa-homologation (references/report-rendering.md). Stdlib only.

Renders RUN_DIR/report.md from the run artifacts in the profile `language`; the agent fills only the narrative
slots. `check` proves a report equals its rendering (qa_publish_plan.py preview runs it for runs created by
0.7.0+).

Usage (every subcommand: --run-dir RUN_DIR --profile PROFILE_MD [--repo .] [--verbose]):
  qa_report.py render [--cleanup-plan JSON]   write report.md (existing slot text kept)
  qa_report.py check  [--cleanup-plan JSON]   report.md = rendering + slot rules + balanced <details>
  --cleanup-plan: RUN_DIR/cleanup-plan.json after Q10 (L1: re-render the kept resources)

Exit codes (1 never returned by design):
  0  done
  2  refused: a gate not passed (ledger), verdict/judgment stale, profile changed since Q0, check failed
  3  invalid input: unreadable/unparseable/invalid artifact or profile, bad usage
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "report", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import (  # noqa: E402
    ACCEPTANCE_FILE,
    ENV_FILE,
    JUDGMENT_FILE,
    LEDGER_FILE,
    PLAN_FILE,
    RUN_FILE,
    TEMPLATES,
    VERDICT_FILE,
    checked_ledger,
    read_json,
    read_text,
    read_yaml,
    require_profile_pin,
)
from qa_common import SKILL_VERSION, InvalidInput, Rejected, write_text_atomic  # noqa: E402
from qa_i18n import Labels  # noqa: E402
from qa_ledger_rules import ledger_fingerprint  # noqa: E402
from qa_markdown import read_slots  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_profile_rules import load_valid_profile  # noqa: E402
from qa_report_facts import load_facts  # noqa: E402
from qa_report_rules import KeptResources, ReportInputs, check, render, slot_names  # noqa: E402
from qa_run_rules import check_run  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
REPORT_FILE = "report.md"
ANCESTRY_FILE = "commit-ancestry.json"


def _valid(path: Path, schema: str, data: object) -> None:
    errors = load_schema(TEMPLATES / schema).validate(data)
    if errors:
        raise InvalidInput(*(f"{path.name} {error}" for error in errors))


def _optional_json(path: Path) -> dict | None:
    """Context-only artifacts (env.json, commit-ancestry.json): absent or not an object = not shown."""
    if not path.is_file():
        return None
    data = read_json(path, path.name)
    return data if isinstance(data, dict) else None


def _results(run_dir: Path, run: dict) -> tuple[dict, dict, dict]:
    """Ledger (Q6 gate rules) + verdict.json + qa-judgment.json computed from that same ledger."""
    if not (run_dir / LEDGER_FILE).is_file():
        raise InvalidInput(f"{LEDGER_FILE} missing: effective {run['level']['effective']} renders results")
    checked = checked_ledger(run_dir / LEDGER_FILE, run_dir)
    if checked.report.errors:
        raise Rejected(*(f"ledger rejected: {error}" for error in checked.report.errors))
    fingerprint = ledger_fingerprint(checked.ledger)
    found = []
    for name, schema, rerun in ((VERDICT_FILE, "qa-verdict.schema.json", "qa_gate.py --verdict"),
                                (JUDGMENT_FILE, "qa-judgment.schema.json", "qa_judge.py")):
        data = read_json(run_dir / name, name)
        _valid(run_dir / name, schema, data)
        if data["ledger_fingerprint"] != fingerprint:
            raise Rejected(f"{name} stale (ledger changed since): re-run {rerun}")
        found.append(data)
    return checked.ledger, found[0], found[1]


def load_report_inputs(run_dir: Path, profile: Path, repo: Path, cleanup_plan: Path | None = None
                       ) -> tuple[ReportInputs, Labels]:
    """Every artifact the report states, validated; L0 (plan only) reads no results."""
    data = load_valid_profile(profile, repo, load_schema(TEMPLATES / "qa-profile.schema.json"))
    run = read_json(run_dir / RUN_FILE, RUN_FILE)
    errors = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json")).errors
    if errors:
        raise InvalidInput(*(f"{RUN_FILE} {error}" for error in errors))
    require_profile_pin(run, profile)
    acceptance = read_yaml(run_dir / ACCEPTANCE_FILE)
    _valid(run_dir / ACCEPTANCE_FILE, "qa-acceptance.schema.json", acceptance)
    plan = read_yaml(run_dir / PLAN_FILE)
    _valid(run_dir / PLAN_FILE, "qa-plan.schema.json", plan)
    ledger = verdict = judgment = None
    if run["level"]["effective"] != "L0":
        ledger, verdict, judgment = _results(run_dir, run)
    kept = None
    if cleanup_plan is not None:
        kept = KeptResources.from_cleanup_plan(read_json(cleanup_plan, cleanup_plan.name))
    inputs = ReportInputs(run=run, acceptance=acceptance, plan=plan, skill_version=SKILL_VERSION,
                          runner=data["execution"]["runner"], ledger=ledger, verdict=verdict, judgment=judgment,
                          env=_optional_json(run_dir / ENV_FILE), ancestry=_optional_json(run_dir / ANCESTRY_FILE),
                          kept=kept, facts=load_facts(run_dir, acceptance, ledger))
    return inputs, Labels.for_tag(data["language"])


def command_render(run_dir: Path, inputs: ReportInputs, labels: Labels) -> dict:
    path = run_dir / REPORT_FILE
    slots = read_slots(read_text(path))[0] if path.is_file() else {}
    write_text_atomic(path, render(inputs, labels, slots))
    names = slot_names(inputs)
    return {"language": labels.language, "slots": names,
            "empty_slots": [name for name in names if not slots.get(name, "").strip()]}


def command_check(run_dir: Path, inputs: ReportInputs, labels: Labels) -> dict:
    errors = check(inputs, labels, read_text(run_dir / REPORT_FILE))
    if errors:
        raise Rejected(*errors)
    return {"language": labels.language}


_COMMANDS = {"render": command_render, "check": command_check}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("report").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation report.md renderer")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in _COMMANDS:
        sub = commands.add_parser(name)
        sub.add_argument("--run-dir", required=True, metavar="RUN_DIR")
        sub.add_argument("--profile", required=True, metavar="PROFILE_MD")
        sub.add_argument("--repo", default=".", help="repo root (profile cross-checks)")
        sub.add_argument("--cleanup-plan", metavar="JSON", help="cleanup-plan.json after Q10 (kept resources)")
        add_verbose(sub)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    run_dir = Path(args.run_dir)
    output = Output("report", verbose=args.verbose, errors_dir=run_dir)
    try:
        cleanup = Path(args.cleanup_plan) if args.cleanup_plan else None
        inputs, labels = load_report_inputs(run_dir, Path(args.profile), Path(args.repo), cleanup)
        result = _COMMANDS[args.command](run_dir, inputs, labels)
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]}
    else:
        code, payload = EXIT_OK, {"ok": True, "errors": [], **result}
        if args.command == "render":
            output.wrote = [str(run_dir / REPORT_FILE)]
    output.emit({"command": args.command, **payload})
    return code


if __name__ == "__main__":
    sys.exit(main())
