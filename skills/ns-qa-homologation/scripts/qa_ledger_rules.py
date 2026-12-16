#!/usr/bin/env python3
"""qa-ledger.json consistency: schema + cross-checks without execution. Stdlib only.

The ledger is rejected (errors) when it is internally inconsistent. Conditions
that force verdict Blocked but are legal ledger states (no MR, commit mismatch,
unhealthy environment) are reported as ``blocked_reasons``, not errors.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Callable

from qa_assertions import load as load_assertion
from qa_cites import Proofs, decision_problems
from qa_confirm_rules import CONFIRM_CHECKS
from qa_common import (
    EXECUTED_STATUSES,
    JUNIT_KIND,
    InvalidInput,
    Rejected,
    canonical_sha256,
    evidence_file_problem,
    evidence_path_problem,
    find_duplicates,
    load_json,
    version_tuple,
)
from qa_junit_rules import DECLARED_SPECS_SINCE, RESULTS_DIR, JunitCase, ScenarioResult, TagScope, map_cases
from qa_junit_rules import declared_specs_problems, parse_reports, scenario_result
from qa_junit_sets import read_set, resolve_any
from qa_round_rules import ROUND_CHECKS
from qa_rounds import ROUNDS_SINCE
from qa_schema_lite import SchemaLite
from qa_triage_rules import PRODUCT_MIN_REPRODUCTIONS, STOP_RUN, Decision, TriageError, replay

_FAILURE_STATUSES = {"fail", "blocked", "flaky"}
_BROWSER_REQUIRED = ("navigate", "screenshot")
_BROWSER_FORBIDDEN_KINDS = {JUNIT_KIND, "runner_video"}
_CAPABILITY_KINDS = {"screenshot", "console", "network"}  # evidence kinds a browser capability produces
_NO_TOOL = "none"
_NEEDS_RUNS = {"FLAKY", "PRODUCT"}  # classes only a replayed history can assign
_PLAN_FIELDS = ("lane", "type", "covers", "specs")  # scenario fields the ledger must keep from plan.yml
_JUDGE_KEYS = ("judge_rounds", "adherence")  # Q7b records; never part of what the verdict judged
_CRITERION_FIELDS = ("text", "source", "criticality")  # ledger criteria copy acceptance.yml on these
# Reserved skeleton reason (execution-lanes.md): a scenario still carrying it never ran; Q6 is not closed.
PENDING_EXECUTION = "pending execution"  # skeleton not_run_reason (qa_scaffold.py); refused at the Q6 gate
# Rules added by a skill version apply to runs created by it or later (run.json skill_version).
_FAILURE_SINCE = "0.7.0"  # failed runs state what was observed
_FINDING_RULES_SINCE = "0.8.0"  # finding class enum, PRODUCT finding class, severity floor
_CITES_SINCE = "0.8.0"  # adherent decisions cite their proof
DELIVERY_DEFECT = "delivery_defect"
_PRE_EXISTING = "pre_existing"
_FINDING_CLASSES = (DELIVERY_DEFECT, _PRE_EXISTING, "environment", "test_data", "other")
_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2, "blocker": 3}
# Minimum severity of a confirmed delivery defect (fail + PRODUCT) by the highest criticality it covers.
_SEVERITY_FLOOR = {"critical": "blocker", "high": "high"}
_CRITICALITY_ORDER = ("critical", "high", "medium", "low")


def ledger_fingerprint(ledger: dict) -> str:
    """Hash of the execution facts (everything except the Q7b judge records)."""
    return canonical_sha256({key: value for key, value in ledger.items() if key not in _JUDGE_KEYS})


@dataclass(frozen=True)
class CommitMatch:
    """How the deployed commit relates to the MR commit: exact, ancestor (qa_commit_ancestry.py proof), or None
    (no MR / unproven: the run is Blocked). retouched_files = MR files changed again after the MR commit."""

    match: str | None = None
    commits_ahead: int | None = None
    retouched_files: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"match": self.match, "commits_ahead": self.commits_ahead,
                "retouched_files": list(self.retouched_files)}


@dataclass
class LedgerReport:
    errors: list[str] = field(default_factory=list)
    blocked_reasons: list[str] = field(default_factory=list)
    plan_checked: bool = False
    acceptance_checked: bool = False
    commit: CommitMatch = field(default_factory=CommitMatch)

    def as_dict(self) -> dict:
        return {
            "ok": not self.errors,
            "errors": self.errors,
            "blocked": bool(self.blocked_reasons),
            "blocked_reasons": self.blocked_reasons,
            "plan_checked": self.plan_checked,
            "acceptance_checked": self.acceptance_checked,
            "commit": self.commit.as_dict(),
        }


@dataclass(frozen=True)
class _LedgerContext:
    ledger: dict
    run_dir: Path
    plan: dict | None
    acceptance: dict | None = None
    run_version: str | None = None  # run.json skill_version (None = run created before 0.7.0)

    def since(self, version: str) -> bool:
        """Run created by skill `version` or later: that version's rules apply."""
        recorded = version_tuple(self.run_version)
        return recorded is not None and recorded >= version_tuple(version)

    @property
    def criteria_ids(self) -> list[str]:
        return [item["id"] for item in self.ledger["criteria"]]

    @property
    def scenarios(self) -> list[dict]:
        return self.ledger["scenarios"]

    @property
    def strict(self) -> bool:
        """Run created by 0.9.0+: runner rounds with manifests, strict triage replay."""
        return self.since(ROUNDS_SINCE)

    @cached_property
    def tag_scope(self) -> TagScope:
        return TagScope.for_run(self.ledger["issue"]["dev"], self.since)

    @cached_property
    def replays(self) -> dict[str, Decision | TriageError | None]:
        """Triage replay per scenario id: Decision, protocol error, or None (no run recorded)."""
        results: dict[str, Decision | TriageError | None] = {}
        for scenario in self.scenarios:
            if not scenario["history"]:
                results[scenario["id"]] = None
                continue
            try:
                results[scenario["id"]] = replay(scenario["history"], self.ledger["environment"]["resets"],
                                                 strict=self.strict)
            except TriageError as exc:
                results[scenario["id"]] = exc
        return results

    @cached_property
    def _junit_cases(self) -> dict[str, dict[str, list[JunitCase]] | str]:
        """Per JUnit round (file or folder) cited by a run, and per JUnit file cited as evidence: {scenario id: its
        test cases}, or why it cannot be read."""
        sources = {attempt["source"] for scenario in self.scenarios for attempt in scenario["history"]
                   if "source" in attempt}
        sources |= {entry["path"] for scenario in self.scenarios for entry in scenario["evidence"]
                    if entry["kind"] == JUNIT_KIND}
        cases: dict[str, dict[str, list[JunitCase]] | str] = {}
        for source in sorted(sources):
            try:
                raws = read_set(self.run_dir, resolve_any(self.run_dir, source, RESULTS_DIR))
                cases[source] = map_cases(parse_reports(raws, self.tag_scope), self.scenarios, self.tag_scope)[0]
            except (Rejected, InvalidInput) as exc:
                cases[source] = "; ".join(exc.errors)
        return cases

    def round_files(self, source: str) -> tuple[str, ...] | str:
        """Report files of a round source as they are on disk now, or why they cannot be listed."""
        try:
            return resolve_any(self.run_dir, source, RESULTS_DIR).files
        except (Rejected, InvalidInput) as exc:
            return "; ".join(exc.errors)

    def proofs(self) -> Proofs:
        return Proofs(cases_of=self.cases_of, tag=self.tag_scope.tag,
                      assertion_of=lambda ref: load_assertion(self.run_dir, ref))

    def cases_of(self, source: str) -> dict[str, list[JunitCase]] | str:
        return self._junit_cases.get(source, f"{source} not cited by the ledger")

    @cached_property
    def junit_results(self) -> dict[str, dict[str, ScenarioResult] | str]:
        """Per cited JUnit source: {scenario id: what that file says}, or why it cannot be read."""
        return {source: per if isinstance(per, str) else {key: scenario_result(cases) for key, cases in per.items()}
                for source, per in self._junit_cases.items()}


_Check = Callable[[_LedgerContext], list[str]]


def _unique_ids(ctx: _LedgerContext) -> list[str]:
    groups = {
        "criteria": ctx.criteria_ids,
        "scenarios": [item["id"] for item in ctx.scenarios],
        "findings": [item["id"] for item in ctx.ledger["findings"]],
    }
    return [f"/{name}: duplicate id {dup}" for name, ids in groups.items() for dup in find_duplicates(ids)]


def _known_covers(ctx: _LedgerContext) -> list[str]:
    known = set(ctx.criteria_ids)
    return [
        f"/scenarios/{scenario['id']}: covers unknown {ac}"
        for scenario in ctx.scenarios
        for ac in scenario["covers"]
        if ac not in known
    ]


def _every_criterion_covered(ctx: _LedgerContext) -> list[str]:
    covered = {ac for scenario in ctx.scenarios for ac in scenario["covers"]}
    return [f"/criteria/{ac}: not covered by any scenario" for ac in ctx.criteria_ids if ac not in covered]


def _evidence_layout(ctx: _LedgerContext) -> list[str]:
    return [
        f"/scenarios/{scenario['id']}/evidence: {problem}"
        for scenario in ctx.scenarios
        for entry in scenario["evidence"]
        for problem in [evidence_path_problem(entry["kind"], entry["path"], scenario["id"])]
        if problem
    ]


def _runner_lane_problems(scenario: dict, kinds: set[str]) -> list[str]:
    problems = []
    if "tool" in scenario:
        problems.append("lane runner records no browser tool")
    if scenario["status"] in EXECUTED_STATUSES and JUNIT_KIND not in kinds:
        problems.append(f"lane runner status {scenario['status']} needs junit evidence")
    return problems


def _browser_lane_problems(scenario: dict, kinds: set[str]) -> list[str]:
    tool = scenario["tool"]
    missing = set(tool["missing"])
    problems = [f"lane browser cannot cite {kind} evidence" for kind in sorted(kinds & _BROWSER_FORBIDDEN_KINDS)]
    problems.extend(
        f"{kind} evidence but tool {tool['name']} lacks {kind}" for kind in sorted(kinds & _CAPABILITY_KINDS & missing)
    )
    if scenario["status"] not in EXECUTED_STATUSES:
        return problems
    if tool["name"] == _NO_TOOL:
        problems.append(f"status {scenario['status']} without a browser tool (tool none: blocked or not_run only)")
    lacking = [capability for capability in _BROWSER_REQUIRED if capability in missing]
    if lacking:
        problems.append(f"tool {tool['name']} lacks required {', '.join(lacking)}: browser lane cannot run")
    if "screenshot" not in kinds:
        problems.append(f"lane browser status {scenario['status']} needs screenshot evidence")
    return problems


def _lane_evidence(ctx: _LedgerContext) -> list[str]:
    errors = []
    for scenario in ctx.scenarios:
        kinds = {entry["kind"] for entry in scenario["evidence"]}
        check = _runner_lane_problems if scenario["lane"] == "runner" else _browser_lane_problems
        errors.extend(f"/scenarios/{scenario['id']}: {problem}" for problem in check(scenario, kinds))
    return errors


def _replay_problems(scenario: dict, decision: Decision | TriageError | None) -> list[str]:
    status, triage = scenario["status"], scenario["triage"]
    if isinstance(decision, TriageError):
        return [f"history: {decision}"]
    if decision is None:
        if status not in ("not_run", "blocked"):
            return [f"status {status} without any run in history"]
        return [f"triage {triage} needs runs in history"] if triage in _NEEDS_RUNS else []
    if status == "not_run":
        return [f"status not_run but history has {len(scenario['history'])} run(s)"]
    if decision.terminal:
        if (status, triage) != (decision.status, decision.triage):
            replayed = f"{decision.status}/{decision.triage} ({decision.reason})"
            return [f"status/triage {status}/{triage} but triage replay gives {replayed}"]
        return []
    if status != "blocked":
        return [
            f"triage replay not terminal (next action {decision.action}): "
            f"only blocked (interrupted) allowed, got {status}"
        ]
    if triage != decision.triage:
        return [f"triage {triage} but triage replay gives {decision.triage}"]
    return []


def _source_problem(ctx: _LedgerContext, scenario: dict, attempt: dict, cited: set[str]) -> str | None:
    source = attempt.get("source")
    if source is None:
        return None
    if scenario["lane"] != "runner":
        return f"source {source}: browser lane runs cite no junit"
    if not source.endswith("/") and source not in cited:
        return f"source {source} is not a junit evidence of this scenario"
    files = ctx.round_files(source)
    if isinstance(files, str):
        return f"source {source} unreadable: {files}"
    uncited = [path for path in files if path not in cited]
    if uncited:
        return f"source {source}: {', '.join(uncited)} not a junit evidence of this scenario (a round is cited whole)"
    results = ctx.junit_results[source]
    if isinstance(results, str):
        return f"source {source} unreadable: {results}"
    observed = results.get(scenario["id"])
    if observed is None:
        return f"{source} has no testcase for {scenario['id']}"
    if observed.outcome != attempt["outcome"]:
        return f"outcome {attempt['outcome']} but {source} gives {observed.outcome} for {scenario['id']}"
    for key, expected in (("failure", observed.failure), ("spec", observed.spec)):
        if key in attempt and attempt[key] != expected:
            return f"{key} differs from {source} (re-merge with junit_to_ledger.py; never hand-edit it)"
    return None


def _failure_problem(ctx: _LedgerContext, attempt: dict) -> str | None:
    if attempt["outcome"] != "fail" and "failure" in attempt:
        return "failure on a passed run"
    if ctx.since(_FAILURE_SINCE) and attempt["outcome"] == "fail" and "failure" not in attempt:
        return "failed run without failure (what was observed: JUnit message or browser observation)"
    return None


def _junit_sources(ctx: _LedgerContext, scenario: dict) -> list[str]:
    """Every runner run is backed by its own JUnit file (one run per file), same outcome for this scenario."""
    cited = {entry["path"] for entry in scenario["evidence"] if entry["kind"] == JUNIT_KIND}
    sources = [attempt["source"] for attempt in scenario["history"] if "source" in attempt]
    problems = [f"history: source {source} backs more than one run (one run per JUnit file)"
                for source in find_duplicates(sources)]
    problems.extend(
        f"history run {index + 1}: {problem}"
        for index, attempt in enumerate(scenario["history"])
        for problem in (_source_problem(ctx, scenario, attempt, cited), _failure_problem(ctx, attempt))
        if problem
    )
    return problems


def _triage_replay(ctx: _LedgerContext) -> list[str]:
    errors = []
    for scenario in ctx.scenarios:
        where = f"/scenarios/{scenario['id']}"
        if scenario["attempts"] != len(scenario["history"]):
            errors.append(f"{where}: attempts {scenario['attempts']} != history length {len(scenario['history'])}")
        problems = _replay_problems(scenario, ctx.replays[scenario["id"]]) + _junit_sources(ctx, scenario)
        errors.extend(f"{where}: {problem}" for problem in problems)
    return errors


def _evidence_files(ctx: _LedgerContext) -> list[str]:
    errors = []
    for scenario in ctx.scenarios:
        for entry in scenario["evidence"]:
            problem = evidence_file_problem(ctx.run_dir, entry["path"], entry["sha256"])
            if problem:
                errors.append(f"/scenarios/{scenario['id']}/evidence: {problem}")
    return errors


def _triage_consistency(ctx: _LedgerContext) -> list[str]:
    errors = []
    for scenario in ctx.scenarios:
        where = f"/scenarios/{scenario['id']}"
        if scenario["status"] in _FAILURE_STATUSES and scenario["triage"] is None:
            errors.append(f"{where}: status {scenario['status']} requires a triage class")
        if (scenario["status"] == "flaky") != (scenario["triage"] == "FLAKY"):
            errors.append(f"{where}: status flaky and triage FLAKY must go together")
    return errors


def _pending_execution(ctx: _LedgerContext) -> list[str]:
    """The ledger skeleton is not an execution: the reserved reason means Q6 never reached the scenario."""
    return [
        f"/scenarios/{scenario['id']}: not_run_reason '{PENDING_EXECUTION}' is the untouched skeleton: run the "
        "scenario, or record why it was not run (blocked_reason / another not_run_reason)"
        for scenario in ctx.scenarios
        if scenario["status"] == "not_run" and scenario.get("not_run_reason", "").strip().lower() == PENDING_EXECUTION
    ]


def _replayed_reproductions(ctx: _LedgerContext, scenario_id: str) -> int | None:
    decision = ctx.replays[scenario_id]
    return decision.counters["reproductions"] if isinstance(decision, Decision) else None


def _findings_consistency(ctx: _LedgerContext) -> list[str]:
    scenario_ids = {item["id"] for item in ctx.scenarios}
    findings = ctx.ledger["findings"]
    errors = [
        f"/findings/{finding['id']}: references unknown scenario {finding['scenario']}"
        for finding in findings
        if finding["scenario"] not in scenario_ids
    ]
    for scenario in ctx.scenarios:
        if (scenario["status"], scenario["triage"]) != ("fail", "PRODUCT"):
            continue  # an interrupted PRODUCT suspicion (blocked) is not a confirmed defect
        linked = [finding for finding in findings if finding["scenario"] == scenario["id"]]
        if not linked:
            errors.append(f"/scenarios/{scenario['id']}: triage PRODUCT without a finding")
        errors.extend(
            f"/findings/{finding['id']}: PRODUCT finding reproduced {finding['reproduced']} "
            f"< {PRODUCT_MIN_REPRODUCTIONS}"
            for finding in linked
            if finding["reproduced"] < PRODUCT_MIN_REPRODUCTIONS
        )
        replayed = _replayed_reproductions(ctx, scenario["id"])
        errors.extend(
            f"/findings/{finding['id']}: reproduced {finding['reproduced']} > {replayed} "
            "healthy reproduction(s) in history"
            for finding in linked
            if replayed is not None and finding["reproduced"] > replayed
        )
    return errors


def _severity_floor(covers: list[str], criteria: dict[str, dict]) -> tuple[str, str] | None:
    """(minimum severity, AC that sets it) of a confirmed defect on a scenario covering `covers`; None = no floor."""
    ranked = sorted((ac for ac in covers if ac in criteria),
                    key=lambda ac: _CRITICALITY_ORDER.index(criteria[ac]["criticality"]))
    if not ranked or criteria[ranked[0]]["criticality"] not in _SEVERITY_FLOOR:
        return None
    return _SEVERITY_FLOOR[criteria[ranked[0]]["criticality"]], ranked[0]


def _confirmed_defect_problems(finding: dict, scenario: dict, criteria: dict[str, dict]) -> list[str]:
    """A finding on a fail/PRODUCT scenario is a delivery defect (or pre_existing with proof) at or above the floor
    its criteria set: the class name never decides between Not homologated and With reservations."""
    where = f"/findings/{finding['id']}"
    if finding["class"] == _PRE_EXISTING:
        return []
    if finding["class"] != DELIVERY_DEFECT:
        return [f"{where}: class {finding['class']} on {scenario['id']} (fail, PRODUCT): a confirmed product defect is "
                f"{DELIVERY_DEFECT}, or {_PRE_EXISTING} with proof that it predates the MR"]
    floor = _severity_floor(scenario["covers"], criteria)
    if floor and _SEVERITY_RANK[finding["severity"]] < _SEVERITY_RANK[floor[0]]:
        return [f"{where}: severity {finding['severity']} below {floor[0]}: a confirmed defect on "
                f"{criteria[floor[1]]['criticality']} {floor[1]} is at least {floor[0]}"]
    return []


def _finding_rules(ctx: _LedgerContext) -> list[str]:
    """Finding class from a closed list (failure-triage.md); confirmed defects classed and rated by rule."""
    if not ctx.since(_FINDING_RULES_SINCE):
        return []
    scenarios = {item["id"]: item for item in ctx.scenarios}
    criteria = {item["id"]: item for item in ctx.ledger["criteria"]}
    errors = []
    for finding in ctx.ledger["findings"]:
        where = f"/findings/{finding['id']}"
        if finding["class"] not in _FINDING_CLASSES:
            errors.append(f"{where}: class {finding['class']} not one of {', '.join(_FINDING_CLASSES)}")
        if finding["class"] == _PRE_EXISTING and not finding.get("proof"):
            errors.append(f"{where}: class {_PRE_EXISTING} needs proof (defect reproduced on the MR base commit, or "
                          "the issue that already reports it)")
        scenario = scenarios.get(finding["scenario"])
        if scenario is not None and (scenario["status"], scenario["triage"]) == ("fail", "PRODUCT"):
            errors.extend(_confirmed_defect_problems(finding, scenario, criteria))
    return errors


def _judge_rounds_sequence(ctx: _LedgerContext) -> list[str]:
    """Rounds numbered 1..n, chained scores; after a round without gain only a human-resumed round may follow."""
    rounds = ctx.ledger["judge_rounds"]
    errors = []
    for index, item in enumerate(rounds):
        where = f"/judge_rounds/{index}"
        if item["round"] != index + 1:
            errors.append(f"{where}: round must be {index + 1}")
        if index and item["score_before"] != rounds[index - 1]["score_after"]:
            errors.append(f"{where}: score_before must equal previous score_after")
        resumed = index + 1 < len(rounds) and rounds[index + 1].get("resume") is True
        if item["score_after"] <= item["score_before"] and index != len(rounds) - 1 and not resumed:
            errors.append(f"{where}: a round without score gain must end the cycle (next round needs resume: true)")
    return errors


def _adherence_consistency(ctx: _LedgerContext) -> list[str]:
    """One decision per (executed scenario, covered AC); the judge consumes them (homologation-judge.md)."""
    scenarios = {item["id"]: item for item in ctx.scenarios}
    decisions = ctx.ledger.get("adherence", [])
    pairs = [f"{item['scenario']}/{item['ac']}" for item in decisions]
    errors = [f"/adherence: duplicate decision {pair}" for pair in find_duplicates(pairs)]
    for index, item in enumerate(decisions):
        where = f"/adherence/{index}"
        scenario = scenarios.get(item["scenario"])
        if scenario is None:
            errors.append(f"{where}: unknown scenario {item['scenario']}")
            continue
        if item["ac"] not in scenario["covers"]:
            errors.append(f"{where}: {item['scenario']} does not cover {item['ac']}")
        if scenario["status"] not in EXECUTED_STATUSES:
            errors.append(f"{where}: {item['scenario']} is {scenario['status']}; only executed scenarios are judged")
        if ctx.since(_CITES_SINCE) or "cites" in item:
            errors.extend(f"{where}: {problem}" for problem in decision_problems(item, scenario, ctx.proofs()))
    return errors


def _mock_reason_consistency(ctx: _LedgerContext) -> list[str]:
    return [
        f"/scenarios/{scenario['id']}: mock_reason only with data_source other than real"
        for scenario in ctx.scenarios
        if "mock_reason" in scenario and scenario["data_source"] == "real"
    ]


def _plan_match(ctx: _LedgerContext) -> list[str]:
    """Ledger scenarios = plan.yml scenarios (ids, lane, type, covers, specs): no relabel to dodge a lane rule, no
    spec file declared after the plan to collect credit."""
    if ctx.plan is None:
        return []
    planned = {item["id"]: item for item in ctx.plan["scenarios"]}
    recorded = {item["id"]: item for item in ctx.scenarios}
    errors = [f"/scenarios: {key} in plan.yml but not in ledger" for key in planned if key not in recorded]
    errors.extend(f"/scenarios/{key}: not in plan.yml" for key in recorded if key not in planned)
    for key in planned.keys() & recorded.keys():
        errors.extend(
            f"/scenarios/{key}: {name} {recorded[key].get(name)} but plan.yml says {planned[key].get(name)}"
            for name in _PLAN_FIELDS
            if recorded[key].get(name) != planned[key].get(name)
        )
    return errors


def _acceptance_match(ctx: _LedgerContext) -> list[str]:
    """Ledger criteria = acceptance.yml criteria (id, text, source, criticality): a copy edit never moves the verdict."""
    if ctx.acceptance is None:
        return []
    expected = {item["id"]: item for item in ctx.acceptance["criteria"]}
    recorded = {item["id"]: item for item in ctx.ledger["criteria"]}
    errors = [f"/criteria: {key} in acceptance.yml but not in ledger" for key in expected if key not in recorded]
    errors.extend(f"/criteria/{key}: not in acceptance.yml" for key in recorded if key not in expected)
    for key in expected.keys() & recorded.keys():
        errors.extend(
            f"/criteria/{key}: {name} {recorded[key][name]!r} but acceptance.yml says {expected[key][name]!r} "
            "(copy criteria from acceptance.yml; change them there, at Q2)"
            for name in _CRITERION_FIELDS
            if recorded[key][name] != expected[key][name]
        )
    return errors


def _declared_specs(ctx: _LedgerContext) -> list[str]:
    """specs copied from plan.yml: credit comes from declared spec files only (runs created by 0.13.0+)."""
    required = ctx.since(DECLARED_SPECS_SINCE)
    return [f"/scenarios/{index}: {problem}" for index, scenario in enumerate(ctx.scenarios)
            for problem in declared_specs_problems(scenario, required)]


_CROSS_CHECKS: tuple[_Check, ...] = (
    _unique_ids,
    _acceptance_match,
    _plan_match,
    _declared_specs,
    _known_covers,
    _every_criterion_covered,
    _evidence_layout,
    _evidence_files,
    _lane_evidence,
    _triage_replay,
    _triage_consistency,
    _findings_consistency,
    _finding_rules,
    _pending_execution,
    _judge_rounds_sequence,
    _adherence_consistency,
    _mock_reason_consistency,
    *ROUND_CHECKS,
    *CONFIRM_CHECKS,
)


def _commits_match(left: str, right: str) -> bool:
    """Short and full SHAs match when one is a prefix of the other (schema enforces lowercase hex)."""
    return left.startswith(right) or right.startswith(left)


def _ancestry_proof(run_dir: Path, env_commit: str, mr_commit: str) -> CommitMatch | None:
    """RUN_DIR/commit-ancestry.json (qa_commit_ancestry.py) naming exactly these two commits, mr an ancestor of env."""
    try:
        proof = json.loads((run_dir / "commit-ancestry.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    valid = (isinstance(proof, dict) and proof.get("is_ancestor") is True
             and proof.get("verified_with") == "git merge-base --is-ancestor"
             and isinstance(proof.get("mr_commit"), str) and isinstance(proof.get("env_commit"), str)
             and _commits_match(proof["mr_commit"], mr_commit) and _commits_match(proof["env_commit"], env_commit))
    if not valid:
        return None
    ahead = proof.get("commits_ahead")
    retouched = proof.get("retouched_files")
    return CommitMatch(
        match="ancestor",
        commits_ahead=ahead if isinstance(ahead, int) and not isinstance(ahead, bool) else None,
        retouched_files=tuple(item for item in retouched if isinstance(item, str)) if isinstance(retouched, list) else (),
    )


def _commit_match(ctx: _LedgerContext) -> CommitMatch:
    merge_request, environment = ctx.ledger["mr"], ctx.ledger["environment"]
    if merge_request is None:
        return CommitMatch()
    if _commits_match(environment["commit"], merge_request["commit"]):
        return CommitMatch(match="exact", commits_ahead=0)
    return _ancestry_proof(ctx.run_dir, environment["commit"], merge_request["commit"]) or CommitMatch()


def _blocked_reasons(ctx: _LedgerContext, commit: CommitMatch) -> list[str]:
    ledger = ctx.ledger
    reasons = [
        f"{scenario_id}: ENV retries exhausted; run stopped"
        for scenario_id, decision in ctx.replays.items()
        if isinstance(decision, Decision) and decision.action == STOP_RUN
    ]
    environment = ledger["environment"]
    merge_request = ledger["mr"]
    if merge_request is None:
        reasons.append("mr is null: deployed commit cannot be verified")
    elif commit.match is None:
        reasons.append(
            f"environment.commit {environment['commit']} != mr.commit {merge_request['commit']}"
        )
    if environment["health"] != "ok":
        reasons.append(f"environment.health is {environment['health']}")
    return reasons


def load_valid_ledger(path: Path, schema: SchemaLite) -> dict:
    """Schema-valid ledger for the scripts that update it mid-run (cross-checks are the Q6 gate's job)."""
    try:
        ledger = load_json(path)
    except ValueError as exc:
        raise InvalidInput(f"ledger: {exc}") from exc
    errors = schema.validate(ledger)
    if errors:
        raise Rejected(*(f"ledger {error}" for error in errors))
    return ledger


def check_ledger(ledger: object, run_dir: Path, schema: SchemaLite, plan: dict | None = None,
                 acceptance: dict | None = None, run_version: str | None = None) -> LedgerReport:
    """Evidence/JUnit paths are relative to run_dir. plan / acceptance = schema-valid plan.yml / acceptance.yml of the
    run, when present. run_version = run.json skill_version: rules added by a version apply from it on."""
    report = LedgerReport(errors=schema.validate(ledger))
    if report.errors:
        return report
    ctx = _LedgerContext(ledger=ledger, run_dir=run_dir, plan=plan, acceptance=acceptance, run_version=run_version)
    report.plan_checked = plan is not None
    report.acceptance_checked = acceptance is not None
    for check in _CROSS_CHECKS:
        report.errors.extend(check(ctx))
    report.commit = _commit_match(ctx)
    report.blocked_reasons = _blocked_reasons(ctx, report.commit)
    return report
