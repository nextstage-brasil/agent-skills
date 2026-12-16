#!/usr/bin/env python3
"""Run navigator + scaffolds for ns-qa-homologation. Stdlib only. Executes nothing but read-only git.

Subcommands (all: --run-dir RUN_DIR):
  next         [--profile MD] [--repo .]  next step: phase, card (references/phases/<Qn>.md), gate argv with the run's
               paths filled, record argv. Reads run.json only (+ qa-judgment.json loop state)
  phase        --profile MD --set Qn --state passed|running|failed|skipped [--note TEXT] [--repo .]
               passed: re-runs that phase's exit gate first (references/gate-commands.md); skipped: Q8 only.
               Then updates run.json phases[] (+ phase on passed), --check-run rules. Q5 passed + provider auto:
               marks the environment cache validated (healthy up, verified commit, pinned recipe)
  register     --kind KIND --id ID --via qa-env|agent [--repo-root PATH] [--phase Qn]
               appends a created_resources entry (default phase = the one after run.json phase), --check-run rules
  init-ledger  [--url-name app] [--browser-tool ID [--tool-missing CAP]...] [--repo .]
               Q6 start: qa-ledger.json skeleton from run.json + env.json + acceptance.yml + plan.yml (never
               overwrites)
  diff-plan    --base REF --head REF [--repo .] [--max-lines 300]
               Q3: changed files of base...head (local git, read-only), skipped by path, argv prefix to read the rest
  status-guard --profile MD --dev-status LABEL [--qa-status LABEL] [--repo .]
               Q1: each applicable issue (dev; QA unless qa_issues.mode none) from a *_from state to *_running, or
               stop; writes status-guard.json (`apply` = set_issue_status writes, >= L1). Exit 2 = stop at Q1
  handoff      [--comments FILE] [--repo .]
               Q1: dev handoff = local docs/qa/handoff/<iid>/qa-handoff.md, else the latest dev issue comment marked
               ns-dev:handoff (FILE = list_issue_comments JSON saved in the run dir); fresh = its commit is the
               pinned MR head. Writes handoff.json (+ dev-handoff.md copy)

  criteria     --profile MD [--repo .] [--answer approve|adjust|plan_only|stop --answer-text TEXT]
               Q2: without --answer: origin of every criterion checked; inferred criteria at >= L1 -> criteria.md +
               open criteria_approval pause (`needed` true: show the file, wait). With --answer: records the human's
               reply; approve = the list as shown (derived -> confirmed), plan_only = the run goes on as L0

Exit codes (1 never returned by design):
  0  done (written / printed)
  2  refused: run.json or ledger rule, gate not holding, phase not at this level / out of order, ledger exists,
     commit not local, status guard stop (>= L1), MR not pinned yet (handoff)
  3  invalid input: unreadable artifact, invalid profile, bad usage, git unavailable
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "run", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import (  # noqa: E402
    ACCEPTANCE_FILE,
    ENV_FILE,
    LEDGER_FILE,
    PLAN_FILE,
    RUN_FILE,
    TEMPLATES,
    read_json,
    read_text,
    read_yaml,
    require_profile_pin,
)
from qa_common import (  # noqa: E402
    DEFAULT_PROFILE,
    InvalidInput,
    Rejected,
    created_since,
    run_dir_file,
    utc_timestamp,
    write_json_atomic,
    write_text_atomic,
)
from qa_criteria_rules import (  # noqa: E402
    CRITERIA_FILE,
    CRITERIA_SINCE,
    PLAN_ONLY_CAP,
    basis_problems,
    confirmation_pending,
    confirmed_text,
    criteria_sha256,
    render_criteria,
    searched_problems,
)
from qa_diff_plan import DIFF_PLAN_FILE, MAX_LINES, diff_plan  # noqa: E402
from qa_env_cache import load as load_env_cache  # noqa: E402
from qa_env_cache import matches_pin  # noqa: E402
from qa_env_cache import save as save_env_cache  # noqa: E402
from qa_env_cache import validated  # noqa: E402
from qa_env_shell import Shell  # noqa: E402
from qa_handoff_rules import (  # noqa: E402
    HANDOFF_COPY,
    HANDOFF_FILE,
    HANDOFF_PATH,
    NO_HANDOFF,
    Handoff,
    comment_list,
    from_comments,
    from_file,
    handoff_record,
)
from qa_i18n import Labels  # noqa: E402
from qa_next import RunPaths, decide, next_step  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_phase_gates import SKIPPABLE, GateInput, gate_errors, level_problem, order_problems  # noqa: E402
from qa_profile_rules import load_valid_profile, status_labels  # noqa: E402
from qa_resume import PHASE_ORDER  # noqa: E402
from qa_run_rules import AUTO_PROVIDER, CRITERIA_REASON, PLAN_ONLY, check_run  # noqa: E402
from qa_scaffold import BrowserTool, ledger_skeleton, with_phase, with_resource  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402
from qa_status_rules import STATUS_GUARD_FILE, STOP, StatusTransitions, guard_record, q1_actions  # noqa: E402
from qa_yaml_lite import YamlLiteError  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
ENV_PHASE = "Q5"


def _checked_run(run: object) -> dict:
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    return run


def _read_run(run_dir: Path) -> dict:
    return _checked_run(read_json(run_dir / RUN_FILE, RUN_FILE))


def _write_run(run_dir: Path, run: dict) -> str:
    _checked_run(run)
    path = run_dir / RUN_FILE
    write_json_atomic(path, run)
    return str(path)


def _profile_data(args: argparse.Namespace, run: dict) -> dict:
    """Profile valid under the Q0 rules and pinned by this run (run.json profile_sha256)."""
    profile = Path(args.profile)
    data = load_valid_profile(profile, Path(args.repo).resolve(), load_schema(TEMPLATES / "qa-profile.schema.json"))
    require_profile_pin(run, profile)
    return data


def _valid_profile(args: argparse.Namespace, run: dict) -> Path:
    _profile_data(args, run)
    return Path(args.profile)


def _schema_valid(run_dir: Path, name: str, schema: str) -> dict:
    data = read_yaml(run_dir / name)
    errors = load_schema(TEMPLATES / schema).validate(data)
    if errors:
        raise Rejected(*(f"{name} {error}" for error in errors))
    return data


def cmd_next(args: argparse.Namespace) -> dict:
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir) if (run_dir / RUN_FILE).exists() else None
    return {"step": next_step(run, RunPaths(run_dir, Path(args.profile), Path(args.repo)))}


def cmd_phase(args: argparse.Namespace) -> dict:
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir)
    problem = level_problem(args.set, run["level"]["effective"])
    if problem:
        raise Rejected(problem)
    if args.state == "skipped" and args.set not in SKIPPABLE:
        raise Rejected(f"only {', '.join(SKIPPABLE)} may be skipped (no-op recorded by qa_automation.py plan)")
    updated = with_phase(run, args.set, args.state, utc_timestamp(), args.note)
    if args.state in ("passed", "skipped"):
        errors = order_problems(updated, args.set)
        gate = GateInput(run_dir, updated, _valid_profile(args, run), Path(args.repo))
        errors += gate_errors(args.set, gate)
        if errors:
            raise Rejected(*(f"{args.set} gate: {error}" for error in errors))
    result = {"wrote": _write_run(run_dir, updated), "phase": updated["phase"], "set": args.set, "state": args.state}
    if args.set == ENV_PHASE and args.state == "passed" and run["environment"]["provider"] == AUTO_PROVIDER:
        result["env_cache"] = _validate_env_cache(run_dir, run, Path(args.repo).resolve())
    return result


def _validate_env_cache(run_dir: Path, run: dict, repo: Path) -> str:
    """Q5 passed (healthy, commit verified) with the pinned recipe: the recipe is now proven (no L1 cap next run)."""
    cache = load_env_cache(repo)
    if not matches_pin(cache, run):
        return "not validated: cache is not the recipe pinned at Q0"
    env = read_json(run_dir / ENV_FILE, ENV_FILE)
    save_env_cache(repo, validated(cache, run["run_id"], env["commit"], utc_timestamp()), Shell())
    return "validated"


def cmd_register(args: argparse.Namespace) -> dict:
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir)
    phase = args.phase or decide(run, run_dir).phase
    if phase not in PHASE_ORDER:
        raise Rejected("no phase to attribute the resource to: pass --phase Qn")
    resource = {"kind": args.kind, "id": args.id, "created_at": utc_timestamp(), "created_by_phase": phase,
                "via": args.via, **({"repo_root": args.repo_root} if args.repo_root else {})}
    updated = with_resource(run, resource)
    return {"wrote": _write_run(run_dir, updated), "resource": resource}


def cmd_init_ledger(args: argparse.Namespace) -> dict:
    run_dir = Path(args.run_dir)
    target = run_dir / LEDGER_FILE
    if target.exists():
        raise Rejected(f"{LEDGER_FILE} exists: edit it (never rebuild a ledger that may hold results)")
    run = _read_run(run_dir)
    tool = BrowserTool(args.browser_tool, tuple(args.tool_missing)) if args.browser_tool else None
    if args.tool_missing and tool is None:
        raise InvalidInput("usage: --tool-missing needs --browser-tool")
    ledger = ledger_skeleton(run, read_json(run_dir / ENV_FILE, ENV_FILE),
                             _schema_valid(run_dir, ACCEPTANCE_FILE, "qa-acceptance.schema.json"),
                             _schema_valid(run_dir, PLAN_FILE, "qa-plan.schema.json"), args.url_name, tool)
    errors = load_schema(TEMPLATES / "qa-ledger.schema.json").validate(ledger)
    if errors:
        raise Rejected(*(f"ledger skeleton {error} (fix the source artifact)" for error in errors))
    write_json_atomic(target, ledger)
    return {"wrote": str(target), "scenarios": len(ledger["scenarios"]), "criteria": len(ledger["criteria"])}


def cmd_diff_plan(args: argparse.Namespace) -> dict:
    plan = diff_plan(args.repo, args.base, args.head, args.max_lines)
    target = Path(args.run_dir) / DIFF_PLAN_FILE
    write_json_atomic(target, plan)
    return {"wrote": str(target), **plan}


def _current_statuses(args: argparse.Namespace, transitions: StatusTransitions) -> dict:
    current = {"dev": args.dev_status}
    if transitions.qa is None:
        if args.qa_status is not None:
            raise InvalidInput("usage: --qa-status with tracker.qa_issues.mode none (no QA issue)")
        return current
    if args.qa_status is None:
        raise InvalidInput("usage: --qa-status required (tracker.qa_issues.mode is not none)")
    return {**current, "qa": args.qa_status}


def cmd_status_guard(args: argparse.Namespace) -> dict:
    """Q1 status guard: every applicable side decided before any write; the agent applies `apply` only."""
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir)
    tracker = _profile_data(args, run)["tracker"]
    transitions = StatusTransitions.from_tracker(tracker)
    source = tracker["status_source"]
    path = Path(args.repo).resolve() / source
    labels = status_labels(read_text(path)) if path.is_file() else {}
    actions = q1_actions(transitions, labels, _current_statuses(args, transitions), source)
    record = guard_record(run["run_id"], run["level"]["effective"], actions, utc_timestamp())
    target = run_dir / STATUS_GUARD_FILE
    write_json_atomic(target, record)
    if not record["proceed"] and record["level"] != "L0":
        raise Rejected(*(f"{action.side} issue: {action.reason}" for action in actions if action.action == STOP),
                       f"{STATUS_GUARD_FILE} written: stop at Q1, change nothing on either issue")
    return {"wrote": str(target), "proceed": record["proceed"], "apply": record["apply"], "sides": record["sides"]}


def _comment_handoff(run_dir: Path, comments: str | None) -> Handoff:
    """Latest marked dev issue comment of the saved list_issue_comments JSON (none without the file)."""
    if comments is None:
        return NO_HANDOFF
    try:
        return from_comments(comment_list(read_json(run_dir_file(run_dir, comments, "comments"), comments)))
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc


_HANDOFF_SUMMARY = ("source", "ref", "commit", "fresh", "ac_ids")


def cmd_handoff(args: argparse.Namespace) -> dict:
    """Q1 dev handoff: local file first (same checkout), else the latest marked comment (any machine)."""
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir)
    if "mr" not in run:
        raise Rejected("run.json mr not pinned: pin the MR (Q1) before the handoff lookup")
    relative = HANDOFF_PATH.format(iid=run["issue"]["dev"].rsplit("#", 1)[1])
    local = Path(args.repo).resolve() / relative
    handoff = from_file(relative, read_text(local)) if local.is_file() else _comment_handoff(run_dir, args.comments)
    record = handoff_record(run["run_id"], handoff, (run["mr"] or {}).get("head_sha"))
    copies = []
    if handoff.text is not None:
        write_text_atomic(run_dir / HANDOFF_COPY, handoff.text)
        copies.append(str(run_dir / HANDOFF_COPY))
    target = run_dir / HANDOFF_FILE
    write_json_atomic(target, record)
    return {"wrote": str(target), "copies": copies, **{key: record[key] for key in _HANDOFF_SUMMARY}}


def _open_pause(run: dict) -> dict | None:
    return next((pause for pause in run["pauses"] if pause["resolved_at"] is None), None)


def _ask_criteria(run_dir: Path, run: dict, acceptance: dict, repo: Path, labels: Labels) -> dict:
    if not confirmation_pending(run, acceptance):
        return {"needed": False}
    errors = searched_problems(acceptance, run_dir, repo)
    if errors:
        raise Rejected(*errors)
    pause = _open_pause(run)
    if pause and pause["reason"] != CRITERIA_REASON:
        raise Rejected(f"open {pause['reason']} pause: answer it first")
    if pause is None:
        pause = {"at": utc_timestamp(), "phase": "Q2", "reason": CRITERIA_REASON, "resolved_at": None, "answer": None}
        run["pauses"].append(pause)
    pause["criteria_sha256"] = criteria_sha256(acceptance)
    target = run_dir / CRITERIA_FILE
    write_text_atomic(target, render_criteria(acceptance, labels))
    _write_run(run_dir, run)
    return {"wrote": str(target), "needed": True}


def _answer_criteria(run_dir: Path, run: dict, acceptance: dict, answer: str, answer_text: str | None) -> dict:
    pause = _open_pause(run)
    if pause is None or pause["reason"] != CRITERIA_REASON:
        raise Rejected(f"no open {CRITERIA_REASON} pause: run criteria without --answer first")
    if not answer_text or not answer_text.strip():
        raise Rejected("--answer-text required: the human's reply to criteria.md, verbatim (never the request text)")
    approved = None
    if answer == "approve":
        if pause["criteria_sha256"] != criteria_sha256(acceptance):
            raise Rejected(f"{ACCEPTANCE_FILE} changed since {CRITERIA_FILE} was shown: run criteria again, show it")
        approved = confirmed_text(read_text(run_dir / ACCEPTANCE_FILE))
    pause.update(resolved_at=utc_timestamp(), answer=answer, answer_text=answer_text)
    if answer == PLAN_ONLY:
        run["level"] = {**run["level"], "effective": "L0", "caps": [*run["level"]["caps"], PLAN_ONLY_CAP]}
    _checked_run(run)
    if approved is not None:
        write_text_atomic(run_dir / ACCEPTANCE_FILE, approved)
    return {"wrote": _write_run(run_dir, run), "answer": answer, "effective": run["level"]["effective"]}


def cmd_criteria(args: argparse.Namespace) -> dict:
    """Q2: nothing is tested on criteria the agent inferred until the human confirms the exact list."""
    run_dir = Path(args.run_dir)
    run = _read_run(run_dir)
    profile = _profile_data(args, run)
    if not created_since(run, CRITERIA_SINCE):
        return {"needed": False}
    acceptance = _schema_valid(run_dir, ACCEPTANCE_FILE, "qa-acceptance.schema.json")
    if args.answer:
        return _answer_criteria(run_dir, run, acceptance, args.answer, args.answer_text)
    repo = Path(args.repo).resolve()
    errors = basis_problems(acceptance, run_dir, repo)
    if errors:
        raise Rejected(*errors)
    return _ask_criteria(run_dir, run, acceptance, repo, Labels.for_tag(profile.get("language")))


_COMMANDS = {
    "next": cmd_next,
    "phase": cmd_phase,
    "register": cmd_register,
    "init-ledger": cmd_init_ledger,
    "diff-plan": cmd_diff_plan,
    "status-guard": cmd_status_guard,
    "handoff": cmd_handoff,
    "criteria": cmd_criteria,
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("run").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation run navigator + scaffolds", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def sub(name: str) -> argparse.ArgumentParser:
        child = commands.add_parser(name, allow_abbrev=False)
        child.add_argument("--run-dir", required=True, metavar="RUN_DIR")
        child.add_argument("--repo", default=".", help="project root")
        add_verbose(child)
        return child

    nxt = sub("next")
    nxt.add_argument("--profile", default=DEFAULT_PROFILE, metavar="PROFILE_MD")
    phase = sub("phase")
    phase.add_argument("--profile", default=DEFAULT_PROFILE, metavar="PROFILE_MD")
    phase.add_argument("--set", required=True, choices=PHASE_ORDER, metavar="Qn")
    phase.add_argument("--state", required=True, help="passed | running | failed | skipped (run.json schema)")
    phase.add_argument("--note")
    register = sub("register")
    register.add_argument("--kind", required=True, help="created_resources kind (run.json schema)")
    register.add_argument("--id", required=True)
    register.add_argument("--via", required=True, help="qa-env | agent (run.json schema)")
    register.add_argument("--repo-root", help="worktree only: repo it belongs to, relative to the project root")
    register.add_argument("--phase", choices=PHASE_ORDER, metavar="Qn")
    ledger = sub("init-ledger")
    ledger.add_argument("--url-name", default="app", help="env.json urls entry under test (default app)")
    ledger.add_argument("--browser-tool", metavar="ID", help="browser lane tool chosen by the probe, or none")
    ledger.add_argument("--tool-missing", action="append", default=[], metavar="CAP")
    diff = sub("diff-plan")
    diff.add_argument("--base", required=True, metavar="REF")
    diff.add_argument("--head", required=True, metavar="REF")
    diff.add_argument("--max-lines", type=int, default=MAX_LINES)
    guard = sub("status-guard")
    guard.add_argument("--profile", default=DEFAULT_PROFILE, metavar="PROFILE_MD")
    guard.add_argument("--dev-status", required=True, metavar="LABEL", help="dev issue Status label (read_issue)")
    guard.add_argument("--qa-status", metavar="LABEL", help="QA issue Status label (read_issue); not with mode none")
    handoff = sub("handoff")
    handoff.add_argument("--comments", metavar="FILE", help="list_issue_comments of the dev issue, JSON, in the run dir")
    criteria = sub("criteria")
    criteria.add_argument("--profile", default=DEFAULT_PROFILE, metavar="PROFILE_MD")
    criteria.add_argument("--answer", choices=("approve", "adjust", PLAN_ONLY, "stop"))
    criteria.add_argument("--answer-text", metavar="TEXT", help="the human's reply, verbatim")
    return parser.parse_args(argv)


_SUMMARY_KEYS = {
    "next": ("step",),
    "phase": ("phase", "set", "state", "env_cache"),
    "register": ("resource",),
    "init-ledger": ("scenarios", "criteria"),
    "diff-plan": ("argv_prefix", "max_lines", "review", "skipped"),
    "status-guard": ("proceed", "apply"),
    "handoff": _HANDOFF_SUMMARY,
    "criteria": ("needed", "answer", "effective"),
}


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    run_dir = Path(args.run_dir)
    output = Output("run", verbose=args.verbose, errors_dir=run_dir if run_dir.is_dir() else None)
    try:
        code, payload = EXIT_OK, {"command": args.command, "ok": True, "errors": [], **_COMMANDS[args.command](args)}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"command": args.command, "ok": False, "errors": exc.errors}
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False, "errors": exc.errors}
    except (YamlLiteError, SchemaLiteError) as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False, "errors": [str(exc)]}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False,
                                       "errors": [f"write failed: {exc.strerror or exc}"]}
    if payload["ok"]:
        output.wrote = [payload["wrote"]] if "wrote" in payload else []
        output.summary = {key: payload[key] for key in _SUMMARY_KEYS[args.command] if key in payload}
    output.emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
