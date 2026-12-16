#!/usr/bin/env python3
"""Runner command for one round of ns-qa-homologation (Q6 runner lane, Q8 stability runs). Stdlib only.
Executes nothing but read-only git; prints the argv the agent runs.

One round = one runner invocation. `command` lints the specs (new/adjusted: clean; reused: warnings, except the
result rules in-spec-retries / expected-failure, which always block), snapshots them, checks the E2E worktree
(created from <remote>/<base>, same HEAD every round), and writes RUN_DIR/runner/<dir>-<round>.json before
printing the argv: retries 0, base URL = the run environment (env.json), JUnit reports into the round folder,
screenshots/videos under raw/, run id + data prefix in the environment (references/runner-rounds.md). The agent
redirects the runner console into raw/runner-<dir>-run-<n>.log (`log`) and reads only the merge result, plus its
last 40 lines when the round failed.

Usage:
  qa_runner.py command --run-dir RUN_DIR --profile PROFILE_MD [--repo .] --spec PATH... [--reused PATH]...
                       [--phase Q6|Q8] [--url-name app]
  PATH = spec file relative to the runner working dir (worktree E2E dir). --reused = a --spec run as-is.

Exit codes (1 never returned by design):
  0  manifest written, argv printed
  2  refused: level, runner none, no worktree, worktree not from <remote>/<base> or moved, lint finding,
     spec missing/symlink, base URL differs from the ledger, env.json without the URL
  3  invalid input: unreadable/invalid artifact or profile, git unavailable, bad usage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "runner", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lint_e2e_antipatterns import CONFIG_NAME, RESULT_RULES, LintInputError, lint_files, load_config  # noqa: E402
from qa_artifacts import ENV_FILE, LEDGER_FILE, RUN_FILE, TEMPLATES, read_json, require_profile_pin  # noqa: E402
from qa_automation_rules import repo_path_problem  # noqa: E402
from qa_common import InvalidInput, Rejected, sha256_file, utc_timestamp, write_json_atomic  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_profile_rules import load_valid_profile  # noqa: E402
from qa_rounds import MANIFEST_DIR, PHASE_DIRS, manifest_relative, round_key, snapshot_relative, specs_sha256  # noqa: E402
from qa_run_rules import check_run  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402
from qa_worktree import E2EWorktree, rev_parse  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
LOG_TAIL_LINES = 40
DEFAULT_REMOTE = "origin"
_PHASE_LEVELS = {"Q6": ("L1", "L2", "L3"), "Q8": ("L3",)}
_ROUND = re.compile(r"^run-([0-9]{1,6})(?:\.xml|\.json)?$")
_SAFE_VALUE = re.compile(r"^[^,\n]+$")  # Cypress --config values are comma-separated key=value pairs


@dataclass(frozen=True)
class _Inputs:
    run_dir: Path
    run: dict
    profile: dict
    worktree: E2EWorktree


def _load(args: argparse.Namespace) -> _Inputs:
    run_dir = Path(args.run_dir)
    profile = load_valid_profile(Path(args.profile), Path(args.repo), load_schema(TEMPLATES / "qa-profile.schema.json"))
    run = read_json(run_dir / RUN_FILE, RUN_FILE)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    require_profile_pin(run, Path(args.profile))
    level = run["level"]["effective"]
    if level not in _PHASE_LEVELS[args.phase]:
        raise Rejected(f"effective {level}: {args.phase} runner rounds run at {', '.join(_PHASE_LEVELS[args.phase])}")
    if profile["execution"]["runner"] == "none":
        raise Rejected("execution.runner none: there is no runner to build a command for")
    worktree = E2EWorktree.of_run(Path(args.repo), profile["execution"].get("e2e_root"), run)
    return _Inputs(run_dir, run, profile, worktree)


def _base_url(inputs: _Inputs, name: str) -> str:
    """URL of the run environment (env.json urls[name]); the ledger must already point at the same one."""
    env = read_json(inputs.run_dir / ENV_FILE, ENV_FILE)
    urls = env.get("urls") if isinstance(env, dict) else None
    found = [item.get("url") for item in urls or [] if isinstance(item, dict) and item.get("name") == name]
    if len(found) != 1 or not isinstance(found[0], str) or not re.match(r"^https?://[^\s,]+$", found[0]):
        raise Rejected(f"{ENV_FILE} has no single http(s) url named {name!r} (Q5 records the run environment urls)")
    ledger_path = inputs.run_dir / LEDGER_FILE
    if ledger_path.is_file():
        ledger = read_json(ledger_path, LEDGER_FILE)
        recorded = (ledger.get("environment") or {}).get("url") if isinstance(ledger, dict) else None
        if recorded != found[0]:
            raise Rejected(f"ledger environment.url {recorded!r} differs from {ENV_FILE} {name} {found[0]}: the runner "
                           "must target the run environment the ledger records")
    return found[0]


def _earlier_manifests(run_dir: Path) -> list[dict]:
    folder = run_dir / MANIFEST_DIR
    if not folder.is_dir():
        return []
    return [read_json(path, path.name) for path in sorted(folder.glob("*.json")) if not path.is_symlink()]


def _e2e_commit(inputs: _Inputs, worktree: str) -> str:
    """Worktree HEAD: first round = <remote>/<base> (Q6 start point); later rounds = the first round's commit."""
    head = rev_parse(worktree, "HEAD")
    if head is None:
        raise InvalidInput(f"git rev-parse HEAD failed in {worktree}")
    earlier = [item["e2e_commit"] for item in _earlier_manifests(inputs.run_dir) if isinstance(item, dict)
               and isinstance(item.get("e2e_commit"), str)]
    if earlier:
        if head != earlier[0]:
            raise Rejected(f"E2E worktree HEAD {head[:12]} moved since the first round ({earlier[0][:12]}): rounds of "
                           "one run share one E2E commit (specs change as uncommitted edits)")
        return head
    git = inputs.profile["execution"].get("e2e_git") or {}
    remote = git.get("remote", DEFAULT_REMOTE)
    start = f"{remote}/{git['base_branch']}" if git.get("base_branch") else f"{remote}/HEAD"
    expected = rev_parse(worktree, start)
    if expected is None:
        raise Rejected(f"{start} unknown in the E2E worktree: fetch it, then create the worktree from it")
    if head != expected:
        raise Rejected(f"E2E worktree HEAD {head[:12]} is not {start} ({expected[:12]}): create the run worktree from "
                       f"{start} (references/execution-lanes.md), never from the human checkout")
    return head


def _spec_entries(e2e_dir: Path, specs: list[str]) -> list[tuple[str, bytes]]:
    found = []
    for path in specs:
        problem = repo_path_problem(path)
        if problem:
            raise Rejected(problem)
        target = e2e_dir
        for part in PurePosixPath(path).parts:
            target = target / part
            if target.is_symlink():
                raise Rejected(f"spec {path}: symlink refused")
        if not target.is_file():
            raise Rejected(f"spec {path}: not a file in the E2E worktree ({e2e_dir})")
        try:
            found.append((path, target.read_bytes()))
        except OSError as exc:
            raise InvalidInput(f"spec {path}: {exc.strerror or exc}") from exc
    return found


def _lint(inputs: _Inputs, e2e_dir: Path, specs: list[str], reused: set[str]) -> tuple[dict, dict[str, str]]:
    """Lint result for the manifest + no-assertion state per spec. Blocks new specs on any finding and every
    spec on a result rule (references/runner-rounds.md)."""
    checkout = inputs.worktree.checkout()
    config_path = checkout / CONFIG_NAME
    lint_flags = inputs.profile["execution"].get("e2e_lint") or {}
    try:
        config = load_config(checkout, None)
        result = lint_files(e2e_dir, specs, config, lint_flags.get("forbid_spec_intercepts", False))
    except LintInputError as exc:
        raise InvalidInput(f"lint: {exc}") from exc
    blocking = [item for item in result["findings"] if item["file"] not in reused or item["rule"] in RESULT_RULES]
    if blocking:
        raise Rejected(*(f"lint {item['location']} {item['rule']}: {item['message']} (failure class TEST: fix the "
                         "spec, then build the command again)" for item in blocking))
    missing = {item["file"] for item in result["findings"] if item["rule"] == "no-assertion"}
    lint = {"rules": result["rules"],
            "warnings": [{"location": item["location"], "rule": item["rule"]} for item in result["findings"]],
            "config_sha256": sha256_file(config_path) if config_path.is_file() and not config_path.is_symlink()
            else None}
    return lint, {path: "missing" if path in missing else "ok" for path in specs}


def _next_round(run_dir: Path, directory: str) -> str:
    """run-<n>: one more than any round of this run in <directory>/ or runner/ manifests."""
    used = [0]
    for folder, prefix in ((run_dir / directory, ""), (run_dir / MANIFEST_DIR, f"{directory}-")):
        if folder.is_dir():
            for entry in folder.iterdir():
                name = entry.name[len(prefix):] if entry.name.startswith(prefix) else ""
                match = _ROUND.match(name)
                if match:
                    used.append(int(match.group(1)))
    return f"run-{max(used) + 1}"


def _checked(value: str, label: str) -> str:
    if not _SAFE_VALUE.match(value):
        raise Rejected(f"{label} {value!r} must have no comma or line break (comma-separated runner argument)")
    return value


def runner_argv(runner: str, specs: list[str], base_url: str, results: Path, raw: Path,
                e2e_dir: Path) -> tuple[list[str], dict]:
    """argv + environment of one round. Retries 0 and the base URL always come from here, never from the repo
    config. Playwright's junit reporter writes no `file` attribute unless asked: without it no case can be tied
    to a declared spec, so it is always on, relative to the E2E root (the root declared spec paths use)."""
    if runner == "cypress":
        config = (f"retries=0,baseUrl={base_url},screenshotsFolder={raw / 'screenshots'},"
                  f"videosFolder={raw / 'videos'}")
        argv = ["npx", "cypress", "run", "--spec", ",".join(specs), "--config", config, "--reporter", "junit",
                "--reporter-options", f"mochaFile={results / 'junit-[hash].xml'}"]
        return argv, {"CYPRESS_BASE_URL": base_url}
    argv = ["npx", "playwright", "test", *specs, "--retries=0", "--reporter=junit", f"--output={raw}"]
    return argv, {"PLAYWRIGHT_JUNIT_OUTPUT_NAME": str(results / "junit.xml"), "BASE_URL": base_url,
                  "PLAYWRIGHT_BASE_URL": base_url, "PLAYWRIGHT_JUNIT_ADD_FILE_ATTRIBUTE": "1",
                  "PLAYWRIGHT_JUNIT_FILE_ROOT": str(e2e_dir)}


def command(args: argparse.Namespace) -> dict:
    inputs = _load(args)
    reused = set(args.reused)
    if not reused <= set(args.spec):
        raise Rejected(f"--reused {', '.join(sorted(reused - set(args.spec)))} is not a --spec of this round")
    if len(set(args.spec)) != len(args.spec):
        raise Rejected("spec listed twice")
    base_url = _base_url(inputs, args.url_name)
    worktree = inputs.worktree.path()
    e2e_dir = inputs.worktree.e2e_dir()
    commit = _e2e_commit(inputs, worktree)
    contents = _spec_entries(e2e_dir, args.spec)
    lint, assertions = _lint(inputs, e2e_dir, args.spec, reused)
    directory = PHASE_DIRS[args.phase]
    name = _next_round(inputs.run_dir, directory)
    source = f"{directory}/{name}/"
    results = (inputs.run_dir / source).resolve()
    raw = (inputs.run_dir / "raw" / round_key(source)).resolve()
    for path in (str(results), str(raw)):
        _checked(path, "run dir path")
    specs = [{"path": path, "sha256": hashlib.sha256(data).hexdigest(), "reused": path in reused,
              "assertions": assertions[path]} for path, data in contents]
    argv, env = runner_argv(inputs.profile["execution"]["runner"], args.spec, _checked(base_url, "base URL"),
                            results, raw, e2e_dir)
    prefix = f"{inputs.profile.get('data', {}).get('run_prefix', '')}{inputs.run['run_id']}"
    env.update({"QA_RUN_ID": inputs.run["run_id"], "QA_DATA_PREFIX": prefix})
    manifest = {"round_version": 1, "phase": args.phase, "results": source,
                "runner": inputs.profile["execution"]["runner"], "base_url": base_url, "e2e_commit": commit,
                "specs": specs, "specs_sha256": specs_sha256(specs), "lint": lint, "argv": argv, "env": env,
                "cwd": str(e2e_dir), "at": utc_timestamp()}
    errors = load_schema(TEMPLATES / "qa-round.schema.json").validate(manifest)
    if errors:
        raise Rejected(*(f"round manifest {error}" for error in errors))
    for path, data in contents:
        target = inputs.run_dir / snapshot_relative(source, path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    results.mkdir(parents=True, exist_ok=False)
    (inputs.run_dir / "raw").mkdir(exist_ok=True)  # the runner log goes there before the runner creates anything
    (inputs.run_dir / MANIFEST_DIR).mkdir(exist_ok=True)
    write_json_atomic(inputs.run_dir / manifest_relative(source), manifest)
    merge = (f"junit_to_ledger.py --junit {source}" if args.phase == "Q6"
             else f"qa_automation.py record-run --junit {source}")
    log = f"raw/runner-{round_key(source)}.log"  # beside the round's raw folder: the runner may wipe that folder
    return {"round": name, "results": source, "manifest": manifest_relative(source), "cwd": str(e2e_dir),
            "argv": argv, "env": env, "base_url": base_url, "e2e_commit": commit, "specs": specs,
            "warnings": lint["warnings"], "log": log,
            "next": f"run argv in cwd with env, stdout + stderr into {log} (never read whole), then {merge}; "
                    f"failed round: tail -n {LOG_TAIL_LINES} {log}"}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("runner").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation runner command for one round (executes nothing)",
                     allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    sub = commands.add_parser("command", allow_abbrev=False)
    sub.add_argument("--run-dir", required=True, metavar="RUN_DIR")
    sub.add_argument("--profile", required=True, metavar="PROFILE_MD")
    sub.add_argument("--repo", default=".", help="project root (worktree repo_root is relative to it)")
    sub.add_argument("--spec", action="append", required=True, metavar="PATH")
    sub.add_argument("--reused", action="append", default=[], metavar="PATH",
                     help="a --spec run as-is (plan existing hit): its lint findings only warn")
    sub.add_argument("--phase", choices=sorted(PHASE_DIRS), default="Q6")
    sub.add_argument("--url-name", default="app", help="env.json urls entry the runner targets (default app)")
    add_verbose(sub)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    output = Output("runner", verbose=args.verbose, errors_dir=Path(args.run_dir))
    try:
        code, payload = EXIT_OK, {"ok": True, "errors": [], **command(args)}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]}
    if payload.get("manifest"):
        output.wrote = [str(Path(args.run_dir) / payload["manifest"])]
        output.summary = {key: payload[key] for key in ("round", "results", "argv", "env", "cwd", "log", "warnings")}
    output.emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
