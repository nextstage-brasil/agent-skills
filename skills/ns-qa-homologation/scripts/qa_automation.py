#!/usr/bin/env python3
"""Q8 automation guard for ns-qa-homologation (effective L3). Stdlib only. Executes nothing.

Selects the scenarios to automate (or records the justified no-op skip), derives the E2E branch,
binds stability runs and review rounds to the exact spec set, and emits the git argv the agent runs
(never push to base/protected, never force, never merge). The MR title/description is built and
validated before create_merge_request; the MR is recorded in run.json (references/automation-handoff.md).

Usage (every subcommand: --run-dir RUN_DIR --profile PROFILE_MD [--repo .]):
  plan [--title TEXT]          select scenarios / record skip; branch name + fetch/switch argv
  specs --spec PATH...         declare the spec set (relative to the E2E worktree); hashes it
  record-run --junit automation/<round>/ | automation/<name>.xml
                               one explicit runner round (retries 0) on the declared spec set; runs created by
                               0.9.0+: the round folder of a qa_runner.py command --phase Q8 manifest
  record-review --verdict V --score S
                               V = Approved | Rejected | Blocked; lint runs in-process; max 3 rounds
  commit --subject TEXT        stable + approved spec set -> add/commit argv (message: prefix + subject)
  record-commit --sha SHA      -> push argv
  record-push                  branch pushed -> MR title + description (RUN_DIR/automation/mr.md)
  record-mr --iid N --url URL --mr-description FILE
                               MR created from that description (or found by source branch); FILE = description
                               read back from GitLab: this run's marker, never another run's
  status                       read-only state + next step

Exit codes (1 never returned by design):
  0  done
  2  refused: level not L3, gate order (Q7b not passed, Q8 already terminal, publication started),
     no worktree, branch base/protected/invalid, spec changed, run not mapped or recorded twice,
     unstable, review not approved / rounds exhausted, bad sha / url, mr.md edited; runs created by 0.9.0+:
     worktree changes other than the declared specs, deleted file, round without its Q8 manifest
  3  invalid input: unreadable/unparseable file, invalid profile, bad usage, lint input
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "automation", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from lint_e2e_antipatterns import CONFIG_NAME, LintInputError, lint_files, load_config  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_artifacts import (  # noqa: E402
    JUDGMENT_FILE,
    LEDGER_FILE,
    RUN_FILE,
    TEMPLATES,
    checked_ledger,
    read_json,
    read_text,
    require_profile_pin,
)
from qa_automation_rules import (  # noqa: E402
    AUTOMATION_LEVEL,
    MAX_REVIEW_ROUNDS,
    REPORT_DIR,
    REVIEW_VERDICTS,
    AutomationError,
    GitCommands,
    approving_review,
    author_identity,
    commit_message,
    mr_marker_problem,
    mr_text,
    mr_url_problem,
    phase_state,
    repo_path_problem,
    review_problem,
    run_outcomes,
    select_scenarios,
    sha_problem,
    specs_sha256,
    stability,
    subject_problem,
)
from qa_common import (  # noqa: E402
    InvalidInput,
    Rejected,
    canonical_sha256,
    created_since,
    sha256_file,
    utc_timestamp,
    write_json_atomic,
    write_text_atomic,
)
from qa_junit_rules import TagScope, map_cases, parse_reports, scenario_outcome  # noqa: E402
from qa_junit_sets import (  # noqa: E402
    check_listed,
    copies,
    fingerprints,
    read_set,
    resolve_set,
    set_fingerprint,
    source_from_args,
)
from qa_policy import AutomationPolicy, load_automation_policy  # noqa: E402
from qa_run_rules import check_run  # noqa: E402
from qa_rounds import ROUNDS_SINCE, load_manifest, manifest_relative  # noqa: E402
from qa_worktree import E2EWorktree, changed_paths  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
MR_FILE = "mr.md"
_AUTHOR_ENV = ("AGENT_GIT_AUTHOR_NAME", "AGENT_GIT_AUTHOR_EMAIL")


def _empty_automation(scenarios=(), excluded=(), skip_reason=None, branch=None) -> dict:
    return {"scenarios": list(scenarios), "excluded": list(excluded), "skip_reason": skip_reason, "branch": branch,
            "specs": [], "runs": [], "reviews": [], "subject": None, "commit_specs_sha256": None, "commit": None,
            "pushed": False, "mr": None}


@dataclass
class _Context:
    run_dir: Path
    repo: Path
    run: dict
    policy: AutomationPolicy

    def save(self) -> None:
        """run.json written only when it still passes --check-run."""
        report = check_run(self.run, load_schema(TEMPLATES / "qa-run.schema.json"))
        if report.errors:
            raise Rejected(*(f"{RUN_FILE} would break: {error}" for error in report.errors))
        write_json_atomic(self.run_dir / RUN_FILE, self.run)

    def automation(self) -> dict:
        automation = self.run.get("automation")
        if automation is None:
            raise Rejected("Q8 not planned: run plan first")
        if automation["skip_reason"] is not None:
            raise Rejected(f"Q8 is a no-op ({automation['skip_reason']}): mark Q8 skipped, nothing to do")
        return automation

    def open_automation(self) -> dict:
        """Planned, not committed: specs, runs and reviews may still change."""
        automation = self.automation()
        if automation["commit"] is not None:
            raise Rejected(f"commit {automation['commit']} recorded: spec set, runs and reviews are final")
        return automation

    @property
    def e2e(self) -> E2EWorktree:
        return E2EWorktree.of_run(self.repo, self.policy.e2e_root, self.run)

    def checkout(self) -> Path:
        return self.e2e.checkout()

    def e2e_subdir(self) -> str:
        return self.e2e.e2e_subdir()

    def worktree(self) -> str:
        return self.e2e.path()

    @property
    def strict(self) -> bool:
        """Run created by 0.9.0+: runner rounds with manifests, worktree = declared specs."""
        return created_since(self.run, ROUNDS_SINCE)

    def tag_scope(self) -> TagScope:
        return TagScope.for_run(self.run["issue"]["dev"], lambda version: created_since(self.run, version))

    def check_tree(self, automation: dict) -> None:
        """0.9.0+: the worktree changes exactly the declared spec files (added or modified, never deleted):
        Q8 commits the specs and nothing else."""
        if not self.strict:
            return
        changed = changed_paths(self.worktree())
        declared = {item["path"] for item in automation["specs"]}
        deleted = sorted(path for path, status in changed.items() if "D" in status)
        extra = sorted(set(changed) - declared - set(deleted))
        missing = sorted(declared - set(changed))
        problems = [f"worktree deletes {path}: Q8 adds or changes spec files only (restore it)" for path in deleted]
        problems += [f"worktree changes {path}, not a declared spec: revert it, or declare it with specs"
                     for path in extra]
        problems += [f"declared spec {path} has no change in the worktree: Q8 commits new or changed specs only"
                     for path in missing]
        if problems:
            raise Rejected(*problems)

    def git(self, automation: dict) -> GitCommands:
        return GitCommands(self.worktree(), self.policy.git, automation["branch"])

    def hashed_specs(self, paths: list[str]) -> list[dict]:
        base = Path(self.worktree())
        specs = []
        for path in paths:
            problem = repo_path_problem(path)
            if problem:
                raise Rejected(problem)
            subdir = self.e2e_subdir()
            if subdir and not path.startswith(f"{subdir}/"):
                raise Rejected(f"spec {path}: must be inside {subdir}/ (in-repo E2E folder)")
            target = base
            for part in PurePosixPath(path).parts:
                target = target / part
                if target.is_symlink():
                    raise Rejected(f"spec {path}: symlink refused")
            if not target.is_file():
                raise Rejected(f"spec {path}: not a file in the E2E worktree")
            try:
                digest = hashlib.sha256(target.read_bytes()).hexdigest()
            except OSError as exc:
                raise InvalidInput(f"spec {path}: {exc.strerror or exc}") from exc
            specs.append({"path": path, "sha256": digest})
        return specs

    def current_specs(self, automation: dict) -> str:
        """Declared spec set, re-hashed from disk; any change = new set (declare again, stability restarts)."""
        if not automation["specs"]:
            raise Rejected("no spec declared: run specs first")
        on_disk = self.hashed_specs([item["path"] for item in automation["specs"]])
        changed = [now["path"] for now, then in zip(on_disk, automation["specs"]) if now["sha256"] != then["sha256"]]
        if changed:
            raise Rejected(f"spec changed since declared: {', '.join(changed)}: run specs again (stability restarts)")
        return specs_sha256(automation["specs"])

    def plan_scenarios(self) -> dict:
        """plan.yml + ledger, plan unchanged since the Q7b judgment (plan_sha256): automate/existing pinned."""
        checked = checked_ledger(self.run_dir / LEDGER_FILE, self.run_dir)
        if checked.report.errors:
            raise Rejected(*(f"ledger rejected: {error}" for error in checked.report.errors))
        if checked.plan is None:
            raise Rejected("plan.yml required: automate flags live there")
        judgment = read_json(self.run_dir / JUDGMENT_FILE, JUDGMENT_FILE)
        if not isinstance(judgment, dict) or judgment.get("plan_sha256") != canonical_sha256(checked.plan):
            raise Rejected(f"plan.yml changed since the Q7b judgment ({JUDGMENT_FILE} plan_sha256): re-run qa_judge.py")
        return {"plan": checked.plan, "ledger": checked.ledger}


def load_context(run_dir: Path, profile: Path, repo: Path, mutating: bool) -> _Context:
    policy = load_automation_policy(profile, repo)
    run = read_json(run_dir / RUN_FILE, RUN_FILE)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    require_profile_pin(run, profile)
    level = run["level"]["effective"]
    if level != AUTOMATION_LEVEL:
        raise Rejected(f"effective {level}: Q8 automation runs at {AUTOMATION_LEVEL} only")
    if mutating:
        state = phase_state(run, "Q8")
        if state in ("passed", "skipped"):
            raise Rejected(f"Q8 already {state}: nothing to change")
        if "publication" in run:
            raise Rejected("publication started: Q8 runs before Q9")
        if report.open_pause is not None:
            raise Rejected(f"open {report.open_pause['reason']} pause: answer it first")
    branch = (run.get("automation") or {}).get("branch")
    if branch is not None:
        policy.git.checked_branch(branch)  # run.json edited to a base/protected branch -> refused
    return _Context(run_dir=run_dir, repo=repo, run=run, policy=policy)


def command_plan(ctx: _Context, args: argparse.Namespace) -> dict:
    if "automation" in ctx.run:
        raise Rejected("Q8 already planned: use status")
    if phase_state(ctx.run, "Q7b") != "passed":
        raise Rejected("Q7b not passed: Q8 runs after the judge")
    inputs = ctx.plan_scenarios()
    selection = select_scenarios(inputs["plan"], inputs["ledger"], ctx.policy.runner == "none")
    if selection.skip_reason:
        ctx.run["automation"] = _empty_automation(excluded=selection.excluded, skip_reason=selection.skip_reason)
        ctx.save()
        return {"skip": True, "reason": selection.skip_reason, "excluded": list(selection.excluded),
                "next": "set run.json Q8 skipped (note = reason), then Q9"}
    ctx.worktree()
    iid = ctx.run["issue"]["dev"].rsplit("#", 1)[1]
    branch = ctx.policy.git.derive_branch(iid, ctx.run["run_id"], args.title)
    automation = _empty_automation(selection.scenarios, selection.excluded, None, branch)
    argv = ctx.git(automation).branch()
    ctx.run["automation"] = automation
    ctx.save()
    return {"skip": False, "scenarios": list(selection.scenarios), "excluded": list(selection.excluded),
            "branch": branch, "authoring": ctx.policy.authoring, "argv": argv}


def command_specs(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.open_automation()
    if len(set(args.spec)) != len(args.spec):
        raise Rejected("spec listed twice")
    automation["specs"] = ctx.hashed_specs(args.spec)
    ctx.check_tree(automation)
    automation.update(subject=None, commit_specs_sha256=None)  # any printed commit argv no longer applies
    ctx.save()
    return {"specs": automation["specs"], "specs_sha256": specs_sha256(automation["specs"])}


def _scenario_dicts(ctx: _Context, automation: dict) -> list[dict]:
    plan = ctx.plan_scenarios()["plan"]
    return [item for item in plan["scenarios"] if item["id"] in automation["scenarios"]]


def _recorded_prints(runs: list[dict]) -> dict[str, str]:
    """Content identity of every report already recorded: one-file runs and the files of round folders."""
    prints = {run["source"]: run["sha256"] for run in runs if not run["source"].endswith("/")}
    prints.update({item["path"]: item["sha256"] for run in runs for item in run.get("files", [])})
    return prints


def _check_round(ctx: _Context, automation: dict, source: str) -> None:
    """0.9.0+: the round was built by qa_runner.py command --phase Q8 on the declared spec set, against the run
    environment."""
    manifest = load_manifest(ctx.run_dir, source) if source.endswith("/") else None
    if manifest is None or manifest["phase"] != "Q8":
        raise Rejected(f"{source}: no Q8 round manifest {manifest_relative(source) if source.endswith('/') else ''}"
                       ": build the command with qa_runner.py command --phase Q8, run it, then record its round "
                       "folder")
    subdir = ctx.e2e_subdir()
    ran = {f"{subdir}/{item['path']}" if subdir else item["path"]: item["sha256"] for item in manifest["specs"]}
    declared = {item["path"]: item["sha256"] for item in automation["specs"]}
    if ran != declared:
        raise Rejected(f"{source}: the round ran {', '.join(sorted(ran))}, not the declared spec set "
                       f"({', '.join(sorted(declared))}) at its current content")
    ledger = read_json(ctx.run_dir / LEDGER_FILE, LEDGER_FILE)
    url = (ledger.get("environment") or {}).get("url") if isinstance(ledger, dict) else None
    if manifest["base_url"] != url:
        raise Rejected(f"{source}: the runner targeted {manifest['base_url']}, but the run environment is {url}")


def command_record_run(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.open_automation()
    current = ctx.current_specs(automation)
    ctx.check_tree(automation)
    source, listed = source_from_args(args.junit, REPORT_DIR)
    report_set = resolve_set(ctx.run_dir, source, REPORT_DIR)
    check_listed(report_set, listed)
    raws = read_set(ctx.run_dir, report_set)
    prints = fingerprints(raws)
    digest = set_fingerprint(prints) if report_set.is_folder else prints[source]
    earlier = _recorded_prints(automation["runs"])
    if any(run["source"] == source or run["sha256"] == digest for run in automation["runs"]):
        raise Rejected(f"{source}: report already recorded (same path or same content: a second green run is a new "
                       "runner execution)")
    problems = copies(prints, earlier)
    if problems:
        raise Rejected(*problems)
    if ctx.strict:
        _check_round(ctx, automation, source)
    scope = ctx.tag_scope()
    cases = parse_reports(raws, scope)
    per_scenario, unmapped = map_cases(cases, _scenario_dicts(ctx, automation), scope)
    if not per_scenario:
        raise Rejected(f"{source}: no test case maps to an automated scenario ({scope.credit_rule()})",
                       *(f"{item['testcase']}: {item['reason']}" for item in unmapped))
    outcomes = run_outcomes(per_scenario, tuple(automation["scenarios"]), scenario_outcome)
    failed = [case.label for case in cases if case.outcome == "fail"]
    skipped = [case.label for case in cases if case.outcome == "skipped"]
    green = {item["outcome"] for item in outcomes} == {"pass"} and not failed and not skipped
    entry = {"source": source, "sha256": digest, "specs_sha256": current, "green": green, "outcomes": outcomes,
             "at": utc_timestamp()}
    if report_set.is_folder:
        entry["files"] = [{"path": path, "sha256": prints[path]} for path in report_set.files]
    automation["runs"].append(entry)
    ctx.save()
    return {"green": green, "outcomes": outcomes, "failed_cases": failed, "skipped_cases": skipped, "unmapped": unmapped,
            "stability": stability(automation["runs"], current, ctx.policy.stability_runs)}


def command_record_review(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.open_automation()
    if len(automation["reviews"]) >= MAX_REVIEW_ROUNDS:
        raise Rejected(f"max {MAX_REVIEW_ROUNDS} review rounds reached: stall, ask the human")
    current = ctx.current_specs(automation)
    root = Path(ctx.worktree())
    config_sha256 = _lint_config_sha256(ctx.checkout(), root / ctx.e2e_subdir())
    try:
        lint = lint_files(root, [item["path"] for item in automation["specs"]], load_config(ctx.checkout(), None),
                          ctx.policy.forbid_spec_intercepts)
    except LintInputError as exc:
        raise InvalidInput(f"lint: {exc}") from exc
    problem = review_problem(args.verdict, args.score, len(lint["findings"]))
    if problem:
        raise Rejected(problem, *(f"lint {item['location']} {item['rule']}" for item in lint["findings"]))
    round_number = len(automation["reviews"]) + 1
    automation["reviews"].append({"round": round_number, "reviewer": ctx.policy.reviewer, "verdict": args.verdict,
                                  "score": args.score, "lint_findings": len(lint["findings"]),
                                  "lint_rules": lint["rules"], "lint_config_sha256": config_sha256,
                                  "specs_sha256": current, "at": utc_timestamp()})
    ctx.save()
    exhausted = args.verdict != "Approved" and round_number == MAX_REVIEW_ROUNDS
    return {"round": round_number, "approved": args.verdict == "Approved", "lint": lint["findings"],
            "stall": args.verdict == "Blocked" or exhausted}


def _lint_config_sha256(checkout: Path, worktree: Path) -> str | None:
    """Lint config = the E2E repo checkout's own file (agent never edits it). A worktree copy that differs
    (e.g. written during Q8 to disable rules) is refused."""
    def digest(path: Path) -> str | None:
        if path.is_symlink():
            raise Rejected(f"{path}: symlink refused")
        return sha256_file(path) if path.is_file() else None

    try:
        source, local = digest(checkout / CONFIG_NAME), digest(worktree / CONFIG_NAME)
    except OSError as exc:
        raise InvalidInput(f"lint config: {exc.strerror or exc}") from exc
    if local is not None and local != source:
        raise Rejected(f"worktree {CONFIG_NAME} differs from the E2E repo checkout: lint config is the repo's own")
    return source


def _ready_to_commit(ctx: _Context, automation: dict) -> str:
    current = ctx.current_specs(automation)
    stable = stability(automation["runs"], current, ctx.policy.stability_runs)
    if not stable["stable"]:
        raise Rejected(f"spec set not stable: {stable['window']} run(s) on it, {stable['required']} green required, "
                       f"red: {', '.join(stable['red']) or 'none'}")
    if approving_review(automation["reviews"], current) is None:
        raise Rejected("last review is not Approved (score 10, lint clean) on the current spec set")
    return current


def command_commit(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.open_automation()
    problem = subject_problem(args.subject)
    if problem:
        raise Rejected(problem)
    current = _ready_to_commit(ctx, automation)
    ctx.check_tree(automation)
    author = author_identity(*(os.environ.get(name) for name in _AUTHOR_ENV))
    message = commit_message(ctx.policy.git.commit_prefix, args.subject, ctx.run["issue"]["dev"])
    argv = ctx.git(automation).commit([item["path"] for item in automation["specs"]], message, author)
    automation.update(subject=args.subject, commit_specs_sha256=current)
    ctx.save()
    return {"message": message, "argv": argv, "next": "run argv, then record-commit --sha $(git rev-parse HEAD)"}


def command_record_commit(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.open_automation()
    if automation["subject"] is None:
        raise Rejected("no commit planned: run commit first")
    problem = sha_problem(args.sha)
    if problem:
        raise Rejected(problem)
    if _ready_to_commit(ctx, automation) != automation["commit_specs_sha256"]:
        raise Rejected("spec set changed after commit argv was printed: run commit again")
    argv = ctx.git(automation).push()
    automation["commit"] = args.sha
    ctx.save()
    return {"commit": args.sha, "argv": argv}


def _mr(ctx: _Context, automation: dict) -> tuple[str, str]:
    current = specs_sha256(automation["specs"])
    window = stability(automation["runs"], current, ctx.policy.stability_runs)["window"]
    return mr_text(ctx.run, ctx.plan_scenarios()["plan"], ctx.policy.git.commit_prefix, ctx.policy.reviewer, window)


def command_record_push(ctx: _Context, _args: argparse.Namespace) -> dict:
    automation = ctx.automation()
    if automation["commit"] is None:
        raise Rejected("no commit recorded: run commit + record-commit first")
    if automation["mr"] is not None:
        raise Rejected("MR already recorded")
    title, description = _mr(ctx, automation)
    target = ctx.run_dir / REPORT_DIR
    target.mkdir(exist_ok=True)
    write_text_atomic(target / MR_FILE, description)
    automation["pushed"] = True
    ctx.save()
    return {"title": title, "description_file": str(target / MR_FILE),
            "description_sha256": hashlib.sha256(description.encode("utf-8")).hexdigest(),
            "source_branch": automation["branch"], "target_branch": ctx.policy.git.base_branch,
            "next": "list_merge_requests by source_branch (marker found -> record-mr with it), else "
                    "create_merge_request with exactly this title + description; never merge"}


def command_record_mr(ctx: _Context, args: argparse.Namespace) -> dict:
    automation = ctx.automation()
    if not automation["pushed"]:
        raise Rejected("branch not pushed: run record-push first")
    if automation["mr"] is not None:
        raise Rejected("MR already recorded")
    _title, description = _mr(ctx, automation)
    saved = read_text(ctx.run_dir / REPORT_DIR / MR_FILE)
    if saved != description:
        raise Rejected(f"{REPORT_DIR}/{MR_FILE} stale or edited: the MR description must equal the validated one")
    problem = mr_url_problem(args.url, args.iid) or mr_marker_problem(read_text(Path(args.mr_description)),
                                                                      ctx.run["run_id"])
    if problem:
        raise Rejected(problem)
    automation["mr"] = {"iid": args.iid, "url": args.url}
    ctx.save()
    return {"mr": automation["mr"], "next": "set run.json Q8 passed, then Q9 (preview carries the MR link)"}


def _next_step(automation: dict | None, stable: dict | None) -> str:
    if automation is None:
        return "plan"
    if automation["skip_reason"]:
        return "mark Q8 skipped"
    current = specs_sha256(automation["specs"])
    steps = (
        ("specs", not automation["specs"]),
        ("record-run until stable", not (stable and stable["stable"])),
        ("record-review", approving_review(automation["reviews"], current) is None),
        ("commit", automation["subject"] is None),
        ("run commit argv, record-commit", automation["commit"] is None),
        ("run push argv, record-push", not automation["pushed"]),
        ("record-mr", automation["mr"] is None),
    )
    return next((step for step, pending in steps if pending), "mark Q8 passed")


def command_status(ctx: _Context, _args: argparse.Namespace) -> dict:
    automation = ctx.run.get("automation")
    stable = None
    if automation and automation["specs"]:
        stable = stability(automation["runs"], specs_sha256(automation["specs"]), ctx.policy.stability_runs)
    return {"q8": phase_state(ctx.run, "Q8"), "automation": automation, "stability": stable,
            "next": _next_step(automation, stable)}


_COMMANDS = {
    "plan": command_plan,
    "specs": command_specs,
    "record-run": command_record_run,
    "record-review": command_record_review,
    "commit": command_commit,
    "record-commit": command_record_commit,
    "record-push": command_record_push,
    "record-mr": command_record_mr,
    "status": command_status,
}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("automation").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _score(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 10:
        raise ValueError(value)
    return number


def _iid(value: str) -> int:
    if not value.isdigit() or not 1 <= int(value) <= 999_999_999:
        raise ValueError(value)
    return int(value)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation Q8 automation guard (executes nothing)", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    for name in _COMMANDS:
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument("--run-dir", required=True, metavar="RUN_DIR")
        sub.add_argument("--profile", required=True, metavar="PROFILE_MD")
        sub.add_argument("--repo", default=".", help="project root (worktree repo_root is relative to it)")
        add_verbose(sub)
    sub_for = commands.choices
    sub_for["plan"].add_argument("--title", help="dev issue title (branch_pattern {slug})")
    sub_for["specs"].add_argument("--spec", action="append", required=True, metavar="PATH")
    sub_for["record-run"].add_argument("--junit", required=True, action="append", metavar="automation/ROUND/",
                                       help="round folder or one report file; repeat for the files of one round")
    sub_for["record-review"].add_argument("--verdict", required=True, choices=REVIEW_VERDICTS)
    sub_for["record-review"].add_argument("--score", required=True, type=_score, metavar="0-10")
    sub_for["commit"].add_argument("--subject", required=True)
    sub_for["record-commit"].add_argument("--sha", required=True)
    sub_for["record-mr"].add_argument("--iid", required=True, type=_iid)
    sub_for["record-mr"].add_argument("--url", required=True)
    sub_for["record-mr"].add_argument("--mr-description", required=True, metavar="FILE",
                                      help="MR description as read back from GitLab (must carry this run's marker)")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    try:
        ctx = load_context(Path(args.run_dir), Path(args.profile), Path(args.repo), args.command != "status")
        result = _COMMANDS[args.command](ctx, args)
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except AutomationError as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": [str(exc)]}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]}
    else:
        code, payload = EXIT_OK, {"ok": True, "errors": [], **result}
    output = Output("automation", verbose=args.verbose, errors_dir=Path(args.run_dir))
    output.emit({"command": args.command, **payload})
    return code


if __name__ == "__main__":
    sys.exit(main())
