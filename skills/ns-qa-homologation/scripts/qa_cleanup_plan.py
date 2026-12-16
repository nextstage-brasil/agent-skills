#!/usr/bin/env python3
"""Q10 cleanup planner for ns-qa-homologation. Stdlib only. Executes nothing (saves the plan it prints).

Prints the ordered plan (what to delete, what to keep, why) for one run from its
run.json + the run outcome; the agent executes the plan step by step and stops
on the first failure (references/cleanup.md).

Usage:
  qa_cleanup_plan.py --run RUN_JSON --outcome OUTCOME [--profile PROFILE_MD]
  (--profile required for --outcome success: Q7b is recomputed from the run's ledger + plan.yml)

Exit codes (same contract as qa_gate.py; 1 never returned by design):
  0  plan printed (may be "run_q10": false or keep-only)
  2  rejected: run.json fails --check-run rules or contradicts the outcome
     (open pause vs outcome; "success" without every gate of the effective level passed,
     or with a partial evidence upload)
  3  invalid input: unreadable/unparseable file, invalid profile, bad usage

Each delete step carries "argv" (exec without a shell) and "command" (shlex-quoted).
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from dataclasses import dataclass, field
from functools import partial
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "cleanup_plan", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_automation_rules import AUTOMATION_LEVEL, AUTOMATION_PHASE, TERMINAL_STATES  # noqa: E402
from qa_common import InvalidInput, Rejected, load_json, write_json_atomic  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_artifacts import CLEANUP_PLAN_FILE  # noqa: E402
from qa_phase_gates import ENDING_ANSWERS, LEVEL_PHASES, automation_errors, judge_errors as judge_gate_errors  # noqa: E402
from qa_profile_rules import load_valid_profile  # noqa: E402
from qa_run_rules import AUTO_PROVIDER, check_run  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

KIND_ORDER = ("container", "volume", "database", "image", "worktree", "evidence_dir")
_CATEGORY = {
    "container": "containers",
    "volume": "volumes",
    "database": "volumes",
    "image": "images",
    "worktree": "worktrees",
    "evidence_dir": "evidence",
}
_ALL_CATEGORIES = ("containers", "volumes", "images", "worktrees", "evidence")
# L1 publishes nothing: the local report and everything it cites survive (trailing / = whole folder).
L1_KEPT_FILES = ("report.md", "qa-ledger.json", "verdict.json", "qa-judgment.json", "evidence/", "results/",
                 "runner/", "raw/spec-fix/")  # round manifests + spec fix diffs: the gate re-checks them
DEFAULT_LOG = "docs/qa/cleanup.log"
DEFAULT_SCRIPT = "<environment.script>"
AUTO_DRIVER = Path(__file__).resolve().parent / "qa_env_auto.py"  # provider auto: the generic qa-env driver
WORKTREE_PRECONDITIONS = ("no pending changes (never --force)", "branch pushed when it carries commits")

# Full success = every phase gate of the effective level passed (any verdict); L2+ also every capture uploaded.
_REQUIRED_PASSED = {level: tuple(phase for phase in phases if phase != "Q10")
                    for level, phases in LEVEL_PHASES.items() if level != "L0"}
# Q8 skipped is accepted only as the script-recorded no-op (--check-run ties skipped to automation.skip_reason).
_ACCEPTED_STATES = {AUTOMATION_PHASE: TERMINAL_STATES}
_UPLOADED = ("complete", "not_needed", "withheld")
_OPEN_STATES = ("failed", "running")

_KEEP_ALL_REASONS = {
    "upload_partial": "captures not uploaded: human attaches them from the evidence dir",
    "blocked": "verdict Blocked: kept for diagnosis",
    "gate_failure": "gate rejected / script error / MCP unavailable: kept for diagnosis",
    "incomplete": "run ended without full success (stop at a pause or 'do not publish'): kept until a human decides",
}
OUTCOMES = ("success", "paused", "leftover", *_KEEP_ALL_REASONS)
_PAUSED_REASON = "run paused: nothing is deleted while waiting"
_NO_REPO_ROOT_REASON = "agent worktree without repo_root: git -C target unknown; human removes (never --force)"


def _is_agent_worktree(resource: dict) -> bool:
    return resource["kind"] == "worktree" and resource["via"] == "agent"
_L0_REASON = "effective L0: Q10 never runs (run dir = plan + local report)"


@dataclass(frozen=True)
class CleanupPolicy:
    """Profile `cleanup` + `environment.script` values the plan depends on (profile already validated)."""

    on_full_success: tuple[str, ...] = _ALL_CATEGORIES
    keep_local_report_at_l1: bool = True
    log: str = DEFAULT_LOG
    env_script: str = DEFAULT_SCRIPT

    @classmethod
    def from_profile(cls, data: dict) -> "CleanupPolicy":
        cleanup = data["cleanup"]
        return cls(
            on_full_success=tuple(cleanup.get("on_full_success", _ALL_CATEGORIES)),
            keep_local_report_at_l1=cleanup.get("keep_local_report_at_L1", True),
            log=cleanup["log"],
            env_script=data["environment"].get("script", DEFAULT_SCRIPT),
        )


@dataclass
class CleanupPlan:
    run_id: str
    outcome: str
    level: str
    run_q10: bool
    steps: list[dict] = field(default_factory=list)
    keep: list[dict] = field(default_factory=list)
    log_path: str | None = None
    log_line: str | None = None

    def as_dict(self) -> dict:
        return {
            "ok": True,
            "errors": [],
            "run_id": self.run_id,
            "outcome": self.outcome,
            "level": self.level,
            "run_q10": self.run_q10,
            "steps": self.steps,
            "keep": self.keep,
            "log_path": self.log_path,
            "log_line": self.log_line,
        }


def _ordered(resources: list[dict]) -> list[dict]:
    return sorted(resources, key=lambda item: KIND_ORDER.index(item["kind"]))


def _keep(resource: dict, reason: str) -> dict:
    return {"kind": resource["kind"], "id": resource["id"], "via": resource["via"], "reason": reason}


class _StepFactory:
    """Turns one registered resource into a step. Commands are argv lists; `command` is the shell-quoted form."""

    def __init__(self, run_path: str, run_id: str, policy: CleanupPolicy, provider: str):
        self._run_path = run_path
        self._run_id = run_id
        self._policy = policy
        self._env_command = ["python3", str(AUTO_DRIVER)] if provider == AUTO_PROVIDER else [policy.env_script]

    def delete(self, resource: dict, keep_files: tuple[str, ...] = ()) -> dict:
        argv = self._argv(resource)
        step = {
            "kind": resource["kind"],
            "id": resource["id"],
            "via": resource["via"],
            "action": "delete_except" if keep_files else "delete",
            "argv": argv,
            "command": shlex.join(argv) if argv else None,
        }
        if keep_files:
            step["keep_files"] = list(keep_files)
        if resource["kind"] == "worktree":
            step["preconditions"] = list(WORKTREE_PRECONDITIONS)
        return step

    def _argv(self, resource: dict) -> list[str] | None:
        """None = agent file operation on the evidence dir (no command)."""
        if resource["via"] == "qa-env":
            return [
                *self._env_command, "down", "--run", self._run_id, "--manifest", self._run_path,
                "--resource", f"{resource['kind']}:{resource['id']}",
            ]
        if resource["kind"] == "worktree":
            return ["git", "-C", resource["repo_root"], "worktree", "remove", resource["id"]]
        return None


def _withheld(run: dict) -> tuple[str, ...]:
    """Screenshots Q9 withheld (personal data not masked): the only copy of that evidence, never deleted."""
    outcome = (run.get("publication") or {}).get("outcome") or {}
    return tuple(outcome.get("withheld", ()))


def _success_decision(resource: dict, level: str, policy: CleanupPolicy, factory: _StepFactory,
                      withheld: tuple[str, ...] = ()):
    """Return (step, None) to delete or (None, keep entry) to keep, for a fully successful run."""
    category = _CATEGORY[resource["kind"]]
    if category not in policy.on_full_success:
        return None, _keep(resource, f"cleanup.on_full_success excludes {category}")
    if resource["kind"] == "evidence_dir":
        kept = L1_KEPT_FILES if level == "L1" and policy.keep_local_report_at_l1 else ()
        kept_files = (*kept, *(path for path in withheld if not path.startswith(kept)))
        return factory.delete(resource, kept_files), None
    if _is_agent_worktree(resource) and "repo_root" not in resource:
        return None, _keep(resource, _NO_REPO_ROOT_REASON)
    return factory.delete(resource), None


def _leftover_decision(resource: dict, _level: str, _policy: CleanupPolicy, factory: _StepFactory):
    if resource["via"] == "qa-env":
        return factory.delete(resource), None
    return None, _keep(resource, "agent-owned: human reviews, then removes (worktree without --force)")


def _keep_all_decision(reason: str):
    return lambda resource, *_: (None, _keep(resource, reason))


def _decision_for(outcome: str, withheld: tuple[str, ...]):
    if outcome == "success":
        return partial(_success_decision, withheld=withheld)
    if outcome == "leftover":
        return _leftover_decision
    return _keep_all_decision(_KEEP_ALL_REASONS[outcome])


def _check_outcome_matches_run(outcome: str, paused: bool) -> None:
    if paused and outcome != "paused":
        raise Rejected(f"run.json has an open pause: outcome must be paused, got {outcome}")
    if outcome == "paused" and not paused:
        raise Rejected("outcome paused but run.json has no open pause")


def _completion_errors(run: dict, level: str, run_path: str, profile: Path) -> list[str]:
    """Reasons `success` is not proven by run.json (empty = every gate of the level passed)."""
    states = {item["phase"]: item["state"] for item in run["phases"]}
    errors = [
        f"/phases: {item['phase']} is {item['state']}: run not complete"
        for item in run["phases"]
        if item["state"] in _OPEN_STATES
    ]
    required = _REQUIRED_PASSED[level]
    errors.extend(
        f"/phases: {phase} not {' or '.join(_ACCEPTED_STATES.get(phase, ('passed',)))} (required for success at {level})"
        for phase in required
        if states.get(phase) not in _ACCEPTED_STATES.get(phase, ("passed",))
    )
    errors.extend(
        f"/pauses/{index}: answered {pause['answer']}: run ended incomplete"
        for index, pause in enumerate(run["pauses"])
        if pause["answer"] in ENDING_ANSWERS
    )
    final = required[-1]
    if run["phase"] != final:
        errors.append(f"/phase: {run['phase']} is not the final gate {final} for {level}")
    judge_errors = judge_gate_errors(run, Path(run_path).parent, profile)
    errors.extend(judge_errors)
    if level == AUTOMATION_LEVEL and not judge_errors:
        errors.extend(automation_errors(run, Path(run_path).parent, profile))
    outcome = (run.get("publication") or {}).get("outcome")
    if outcome is not None and outcome["evidence_upload"] not in _UPLOADED:
        errors.append(f"/publication/outcome: evidence_upload {outcome['evidence_upload']}: "
                      "captures not uploaded (outcome upload_partial)")
    return errors


def _keep_everything(plan: CleanupPlan, resources: list[dict], reason: str) -> CleanupPlan:
    plan.run_q10 = False
    plan.keep = [_keep(item, reason) for item in _ordered(resources)]
    return plan


def build_plan(run: dict, outcome: str, policy: CleanupPolicy, run_path: str, profile: Path | None) -> CleanupPlan:
    """profile = QA profile path (required for outcome success: Q7b recomputation + pin)."""
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"run.json {error}" for error in report.errors))
    _check_outcome_matches_run(outcome, report.open_pause is not None)
    level = run["level"]["effective"]
    plan = CleanupPlan(run_id=run["run_id"], outcome=outcome, level=level, run_q10=True)
    if outcome == "paused":
        return _keep_everything(plan, run["created_resources"], _PAUSED_REASON)
    if level == "L0":
        return _keep_everything(plan, run["created_resources"], _L0_REASON)
    if outcome == "success":
        if profile is None:
            raise InvalidInput("usage: --outcome success needs --profile <qa-profile.md> (Q7b is recomputed)")
        errors = _completion_errors(run, level, run_path, profile)
        if errors:
            raise Rejected(*(f"outcome success not proven by run.json {error}" for error in errors))
    decide = _decision_for(outcome, _withheld(run))
    factory = _StepFactory(run_path, run["run_id"], policy, run["environment"]["provider"])
    for resource in _ordered(run["created_resources"]):
        step, kept = decide(resource, level, policy, factory)
        if step:
            plan.steps.append({"order": len(plan.steps) + 1, **step})
        else:
            plan.keep.append(kept)
    plan.log_path = policy.log
    plan.log_line = (
        f"{{utc_timestamp}} run={run['run_id']} outcome={outcome} level={level} "
        f"planned={len(plan.steps)} kept={len(plan.keep)} result={{result}}"
    )
    return plan


def _load_policy(profile: str | None) -> CleanupPolicy:
    """Profile is validated with the Q0 gate rules; any error is invalid input (exit 3)."""
    if profile is None:
        return CleanupPolicy()
    data = load_valid_profile(Path(profile), Path.cwd(), load_schema(TEMPLATES / "qa-profile.schema.json"))
    return CleanupPolicy.from_profile(data)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("cleanup_plan").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation Q10 cleanup plan (prints + saves the plan; executes nothing)")
    parser.add_argument("--run", required=True, metavar="RUN_JSON")
    parser.add_argument("--outcome", required=True, choices=OUTCOMES)
    parser.add_argument("--profile", metavar="PROFILE_MD", help="QA profile for cleanup.* and environment.script")
    add_verbose(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    run_dir = Path(args.run).parent
    output = Output("cleanup_plan", verbose=args.verbose, errors_dir=run_dir)
    try:
        try:
            run = load_json(Path(args.run))
        except ValueError as exc:
            raise InvalidInput(f"run: {exc}") from exc
        profile = Path(args.profile) if args.profile else None
        plan = build_plan(run, args.outcome, _load_policy(args.profile), args.run, profile)
        write_json_atomic(run_dir / CLEANUP_PLAN_FILE, plan.as_dict())  # qa_report.py render --cleanup-plan (L1)
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"ok": False, "errors": exc.errors}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]}
    else:
        code, payload = EXIT_OK, plan.as_dict()
        output.wrote = [str(run_dir / CLEANUP_PLAN_FILE)]
    output.emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
