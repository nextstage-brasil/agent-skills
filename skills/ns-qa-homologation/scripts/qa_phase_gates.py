#!/usr/bin/env python3
"""Exit gate of every phase, re-run before run.json records it passed (qa_run.py phase). Stdlib only.

Each gate reads only the run's own artifacts and reuses the rule modules of the gate scripts: a phase is recorded
`passed` only when its gate holds again now, never on the agent's word. Gates that depend on a tracker or MCP
answer (Q0 MCP reachable, Q1 status guard) check the artifact that records the answer.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from qa_artifacts import (
    ACCEPTANCE_FILE,
    CLEANUP_PLAN_FILE,
    ENV_FILE,
    JUDGMENT_FILE,
    LEDGER_FILE,
    PLAN_FILE,
    TEMPLATES,
    VERDICT_FILE,
    checked_ledger,
    checked_plan,
    evidence_folder,
    issue_lines_errors,
    read_json,
    read_text,
    read_yaml,
    require_profile_pin,
)
from qa_automation_rules import selection_problems
from qa_common import InvalidInput, created_since
from qa_criteria_rules import CRITERIA_SINCE, criteria_problems
from qa_env_cache import load as load_env_cache
from qa_env_cache import matches_pin
from qa_handoff_rules import HANDOFF_FILE, handoff_problems
from qa_judge_rules import LOOP_BLOCKED, LOOP_ENDED, LOOP_PASSED, AdherenceMissing, judge
from qa_policy import load_policy
from qa_run_rules import AUTO_PROVIDER, ENV_CACHE_SINCE, RELEASE_ANSWERS
from qa_schema_lite import load_schema
from qa_status_rules import STATUS_GUARD_FILE, guard_problems
from qa_verdict_rules import evaluate

INTAKE_FILE = "intake.md"
Q1_RECORDS_SINCE = "0.12.0"  # runs created by this version or later record status-guard.json + handoff.json at Q1
IMPACT_FILE = "impact.md"
_BASE = ("Q0", "Q1", "Q2", "Q3", "Q4")
_EXECUTION = ("Q5", "Q6", "Q7", "Q7b")
# Phases each effective level runs, in order (Q10 last). L0 plans only: no Q10 (nothing created to remove).
LEVEL_PHASES = {
    "L0": _BASE,
    "L1": (*_BASE, *_EXECUTION, "Q10"),
    "L2": (*_BASE, *_EXECUTION, "Q9", "Q10"),
    "L3": (*_BASE, *_EXECUTION, "Q8", "Q9", "Q10"),
}
ENDING_ANSWERS = ("stop", "do_not_publish")  # pause answers that end a run incomplete
SKIPPABLE = ("Q8",)  # Q8 skipped = the no-op qa_automation.py plan recorded
# Q5 failed (env never healthy, commit not proven) does not end the run: Q6 records every scenario blocked, Q7
# computes verdict Blocked, Q7b ends loop blocked, Q10 keeps everything (references/environment.md -> Gate).
CONTINUES_WHEN_FAILED = ("Q5",)


@dataclass(frozen=True)
class GateInput:
    run_dir: Path
    run: dict
    profile: Path
    repo: Path


def _non_empty(run_dir: Path, name: str) -> list[str]:
    path = run_dir / name
    if not path.is_file() or not read_text(path).strip():
        return [f"{name} missing or empty"]
    return []


def _q0(gate: GateInput) -> list[str]:
    errors = [] if evidence_folder(gate.run) else ["run.json registers no evidence_dir (the run dir, via agent)"]
    if "skill_version" not in gate.run:
        errors.append("run.json has no skill_version (copy it from the --check-profile output)")
    return errors


def _recorded(run_dir: Path, name: str) -> object:
    path = run_dir / name
    return read_json(path, name) if path.is_file() else None


def _q1(gate: GateInput) -> list[str]:
    errors = _non_empty(gate.run_dir, INTAKE_FILE) + issue_lines_errors(gate.run_dir)
    if created_since(gate.run, Q1_RECORDS_SINCE):
        run_id, level = gate.run["run_id"], gate.run["level"]["effective"]
        errors += guard_problems(_recorded(gate.run_dir, STATUS_GUARD_FILE), run_id, level)
        errors += handoff_problems(_recorded(gate.run_dir, HANDOFF_FILE), run_id)
    return errors


def _q2(gate: GateInput) -> list[str]:
    data = read_yaml(gate.run_dir / ACCEPTANCE_FILE)
    errors = [f"{ACCEPTANCE_FILE} {error}" for error in load_schema(TEMPLATES / "qa-acceptance.schema.json").validate(data)]
    return errors or criteria_problems(gate.run, data, gate.run_dir, gate.repo.resolve())


def _q3(gate: GateInput) -> list[str]:
    return _non_empty(gate.run_dir, IMPACT_FILE)


def _q4(gate: GateInput) -> list[str]:
    return checked_plan(gate.run_dir).errors or _criteria_still_hold(gate)


def _q5(gate: GateInput) -> list[str]:
    env = read_json(gate.run_dir / ENV_FILE, ENV_FILE)
    if not isinstance(env, dict):
        return [f"{ENV_FILE} must be a JSON object"]
    errors = [] if env.get("health") == "ok" else [f"{ENV_FILE} health {env.get('health')!r} is not ok"]
    if env.get("commit_verified") is not True:
        errors.append(f"{ENV_FILE} commit_verified is not true (MR commit = deployed commit, or ancestry proven)")
    return errors + _env_cache_errors(gate, env)


def _env_cache_errors(gate: GateInput, env: dict) -> list[str]:
    """provider auto: the cache that started the env is the pinned recipe; env.json mirrors the rediscovery count."""
    run = gate.run
    if run["environment"]["provider"] != AUTO_PROVIDER or not created_since(run, ENV_CACHE_SINCE):
        return []
    try:
        cache = load_env_cache(gate.repo.resolve())
    except InvalidInput as exc:
        return exc.errors
    if not matches_pin(cache, run):
        return ["environment cache changed since Q0 (recipe != run.json env_cache_sha256): start a new run"]
    expected = 1 if "rediscover" in run["environment"] else 0
    recorded = (env.get("attempts") or {}).get("rediscover", 0)
    if recorded != expected:
        return [f"{ENV_FILE} attempts.rediscover {recorded!r} != {expected} (run.json environment.rediscover)"]
    return []


def _q6(gate: GateInput) -> list[str]:
    errors = [f"ledger: {error}" for error in checked_ledger(gate.run_dir / LEDGER_FILE, gate.run_dir).report.errors]
    return errors or _criteria_still_hold(gate)


def _criteria_still_hold(gate: GateInput) -> list[str]:
    """Criteria edited after the human confirmed them never reach a verdict."""
    return _q2(gate) if created_since(gate.run, CRITERIA_SINCE) else []


def _q7(gate: GateInput) -> list[str]:
    checked = checked_ledger(gate.run_dir / LEDGER_FILE, gate.run_dir)
    if checked.report.errors:
        return [f"ledger: {error}" for error in checked.report.errors]
    policy = load_policy(gate.profile, gate.repo.resolve())
    expected = evaluate(checked.ledger, checked.report.blocked_reasons, policy, checked.report.commit)
    if read_json(gate.run_dir / VERDICT_FILE, VERDICT_FILE) != expected:
        return [f"{VERDICT_FILE} stale or edited: re-run qa_gate.py --verdict"]
    return _criteria_still_hold(gate)


def _recomputed_judgment(run_dir: Path, profile: Path) -> tuple[dict | None, list[str]]:
    """qa_judge rules on the run's own ledger + plan.yml + pinned profile (same as qa_publish_plan)."""
    checked = checked_ledger(run_dir / LEDGER_FILE, run_dir)
    if checked.report.errors:
        return None, [f"/{LEDGER_FILE} rejected: {error}" for error in checked.report.errors]
    if checked.plan is None:
        return None, [f"/{PLAN_FILE}: required to recompute the judgment"]
    try:
        policy = load_policy(profile, Path.cwd())
        return judge(checked.ledger, checked.plan, checked.report.blocked_reasons, policy), []
    except AdherenceMissing as exc:
        return None, [f"/{LEDGER_FILE}: adherence decision missing for {pair}" for pair in exc.pairs]


def judge_errors(run: dict, run_dir: Path, profile: Path) -> list[str]:
    """Q7b proven only by qa-judgment.json of this run, equal to its recomputation, in state passed, or ended below
    min_score with the human answer publish_anyway / publish_with_status (below_min_score pause; L1 has no such
    answer: keep all). Loop blocked = verdict Blocked: outcome blocked, never success."""
    path = run_dir / JUDGMENT_FILE
    if not path.is_file():
        return [f"/{JUDGMENT_FILE}: missing beside run.json: Q7b not proven"]
    judgment = read_json(path, JUDGMENT_FILE)
    errors = load_schema(TEMPLATES / "qa-judgment.schema.json").validate(judgment)
    if errors:
        return [f"/{JUDGMENT_FILE}{error}" for error in errors]
    if judgment["run_id"] != run["run_id"]:
        return [f"/{JUDGMENT_FILE}: belongs to run {judgment['run_id']}, not {run['run_id']}"]
    require_profile_pin(run, profile)
    expected, errors = _recomputed_judgment(run_dir, profile)
    if errors:
        return errors
    if expected != judgment:
        return [f"/{JUDGMENT_FILE}: stale or edited (differs from recomputation): re-run qa_judge.py"]
    state = judgment["loop"]["state"]
    answers = [pause["answer"] for pause in run["pauses"] if pause["reason"] == "below_min_score"]
    if state == LOOP_PASSED or (state == LOOP_ENDED and answers and answers[-1] in RELEASE_ANSWERS):
        return []
    if state == LOOP_BLOCKED:
        return [f"/{JUDGMENT_FILE}: loop blocked (verdict Blocked, nothing a round can fix): use outcome blocked"]
    return [f"/{JUDGMENT_FILE}: loop {state} without the human answer publish_anyway / publish_with_status: "
            "Q7b not passed"]


def automation_errors(run: dict, run_dir: Path, profile: Path) -> list[str]:
    """L3: Q8 selection / no-op skip equals its recomputation (plan.yml pinned by the judgment + ledger)."""
    checked = checked_ledger(run_dir / LEDGER_FILE, run_dir)
    runner_none = load_policy(profile, Path.cwd()).runner_none
    return selection_problems(run.get("automation"), checked.plan, checked.ledger, runner_none)


def _q7b(gate: GateInput) -> list[str]:
    return judge_errors(gate.run, gate.run_dir, gate.profile)


def _q8(gate: GateInput) -> list[str]:
    return automation_errors(gate.run, gate.run_dir, gate.profile)


def _q9(_gate: GateInput) -> list[str]:
    return []  # --check-run: Q9 passed needs publication outcome published


def _q10(gate: GateInput) -> list[str]:
    path = gate.run_dir / CLEANUP_PLAN_FILE
    if not path.is_file():
        return [f"{CLEANUP_PLAN_FILE} missing: run qa_cleanup_plan.py, execute its steps, append the log line"]
    plan = read_json(path, CLEANUP_PLAN_FILE)
    if not isinstance(plan, dict) or plan.get("run_id") != gate.run["run_id"]:
        return [f"{CLEANUP_PLAN_FILE} does not belong to run {gate.run['run_id']}"]
    if plan.get("outcome") == "paused":
        return [f"{CLEANUP_PLAN_FILE} outcome paused: Q10 waits for the answer"]
    return []


_GATES: dict[str, Callable[[GateInput], list[str]]] = {
    "Q0": _q0, "Q1": _q1, "Q2": _q2, "Q3": _q3, "Q4": _q4, "Q5": _q5, "Q6": _q6, "Q7": _q7, "Q7b": _q7b,
    "Q8": _q8, "Q9": _q9, "Q10": _q10,
}


def gate_errors(phase: str, gate: GateInput) -> list[str]:
    """Why `phase` cannot be recorded passed now (empty = its exit gate holds)."""
    return _GATES[phase](gate)


def level_problem(phase: str, level: str) -> str | None:
    if phase in LEVEL_PHASES[level]:
        return None
    return f"{phase} does not run at effective {level} (runs: {', '.join(LEVEL_PHASES[level])})"


def order_problems(run: dict, phase: str) -> list[str]:
    """Earlier phases of the level must be passed (Q8: or skipped; Q5: or failed). Q10 runs after any ending."""
    if phase == "Q10":
        return []
    sequence = LEVEL_PHASES[run["level"]["effective"]]
    states = {item["phase"]: item["state"] for item in run["phases"]}
    return [
        f"{earlier} is {states.get(earlier, 'not recorded')}: record it passed first"
        for earlier in sequence[:sequence.index(phase)]
        if states.get(earlier) not in _settled_states(earlier)
    ]


def _settled_states(phase: str) -> tuple[str, ...]:
    if phase in SKIPPABLE:
        return ("passed", "skipped")
    return ("passed", "failed") if phase in CONTINUES_WHEN_FAILED else ("passed",)

