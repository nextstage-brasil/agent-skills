#!/usr/bin/env python3
"""run.json manifest checks: schema + run-owned resource rules. Stdlib only.

Q10 and 'qa-env down' delete only what run.json lists, so a manifest that could
name a resource the run did not create is rejected before any cleanup.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from qa_automation_rules import run_automation_problems
from qa_common import created_since, embeds_run_id, find_duplicates
from qa_resume import run_problems as resume_problems
from qa_schema_lite import SchemaLite

PUBLISH_ANYWAY = "publish_anyway"  # below_min_score: publish the comment, no result status
PUBLISH_WITH_STATUS = "publish_with_status"  # below_min_score: publish the comment and the result status
RELEASE_ANSWERS = (PUBLISH_ANYWAY, PUBLISH_WITH_STATUS)  # below_min_score answers that let Q7b pass (L2+ only)

_LEVELS = ("L0", "L1", "L2", "L3")
PREVIEW_REASON = "preview_approval"  # Q9 pause: the human answers the exact preview.md
CRITERIA_REASON = "criteria_approval"  # Q2 pause: the human answers the exact criteria.md
PLAN_ONLY = "plan_only"  # criteria_approval: criteria not confirmed, the run goes on as L0
_ANSWERS_BY_REASON = {
    "checkpoint": frozenset({"continue", "stop"}),
    "stall": frozenset({"continue", "stop"}),
    "below_min_score": frozenset({"continue", "stop", *RELEASE_ANSWERS}),
    PREVIEW_REASON: frozenset({"approve", "adjust", "do_not_publish"}),
    CRITERIA_REASON: frozenset({"approve", "adjust", PLAN_ONLY, "stop"}),
}
_PUBLISHING_LEVELS = ("L2", "L3")
_OFFLINE = "offline"
_WITHHELD = "withheld"
_NO_UPLOAD = "none"
RUN_OWNED_PROVIDERS = ("script", "auto")  # providers whose qa-env (own script or qa_env_auto.py) creates resources
AUTO_PROVIDER = "auto"
ENV_CACHE_SINCE = "0.11.0"  # provider auto runs pin env_cache_sha256 from this version
ANSWER_TEXT_SINCE = "0.12.0"  # resolved pauses carry the human's reply verbatim from this version
_KINDS_BY_VIA = {
    "agent": frozenset({"worktree", "evidence_dir"}),
    "qa-env": frozenset({"container", "volume", "database", "image", "worktree"}),
}


@dataclass
class RunReport:
    errors: list[str] = field(default_factory=list)
    open_pause: dict | None = None

    def as_dict(self) -> dict:
        return {
            "ok": not self.errors,
            "errors": self.errors,
            "paused": self.open_pause is not None,
            "open_pause": self.open_pause,
        }


_Check = Callable[[dict], list[str]]


def _resource_label(item: dict) -> str:
    return f"/created_resources/{item['kind']}:{item['id']}"


def _unique_resources(run: dict) -> list[str]:
    pairs = [f"{item['kind']}:{item['id']}" for item in run["created_resources"]]
    return [f"/created_resources: duplicate resource {pair}" for pair in find_duplicates(pairs)]


def _run_owned_ids(run: dict) -> list[str]:
    return [
        f"{_resource_label(item)}: id does not embed run_id {run['run_id']} (not run-owned)"
        for item in run["created_resources"]
        if not embeds_run_id(item["id"], run["run_id"])
    ]


def _via_matches_kind(run: dict) -> list[str]:
    errors = []
    for item in run["created_resources"]:
        if item["kind"] not in _KINDS_BY_VIA[item["via"]]:
            errors.append(f"{_resource_label(item)}: kind {item['kind']} cannot be created via {item['via']}")
        if item["via"] == "qa-env" and run["environment"]["provider"] not in RUN_OWNED_PROVIDERS:
            errors.append(
                f"{_resource_label(item)}: provider {run['environment']['provider']} has no qa-env script; "
                "external environments are never run-owned"
            )
    return errors


def _env_cache_pin(run: dict) -> list[str]:
    """provider auto pins the environment cache recipe at Q0 (like profile_sha256); other providers have none."""
    auto = run["environment"]["provider"] == AUTO_PROVIDER
    errors = []
    if auto and "env_cache_sha256" not in run and created_since(run, ENV_CACHE_SINCE):
        errors.append("/env_cache_sha256: required for provider auto (copy it from the --check-profile output)")
    if not auto and "env_cache_sha256" in run:
        errors.append("/env_cache_sha256: only provider auto pins an environment cache")
    if not auto and "rediscover" in run["environment"]:
        errors.append("/environment/rediscover: only provider auto rediscovers its environment recipe")
    return errors


def _level_order(run: dict) -> list[str]:
    level = run["level"]
    if _LEVELS.index(level["effective"]) > _LEVELS.index(level["declared"]):
        return [f"/level: effective {level['effective']} above declared {level['declared']}"]
    return []


def _phase_consistency(run: dict) -> list[str]:
    phases = run["phases"]
    errors = [f"/phases: duplicate phase {dup}" for dup in find_duplicates([item["phase"] for item in phases])]
    states = {item["phase"]: item["state"] for item in phases}
    if run["phase"] is not None and states.get(run["phase"]) != "passed":
        errors.append(f"/phase: {run['phase']} must have state passed in /phases")
    return errors


def _pause_consistency(run: dict) -> list[str]:
    errors = []
    for index, pause in enumerate(run["pauses"]):
        if (pause["resolved_at"] is None) != (pause["answer"] is None):
            errors.append(f"/pauses/{index}: resolved_at and answer must be set together")
        if pause["answer"] is not None and pause["answer"] not in _ANSWERS_BY_REASON[pause["reason"]]:
            errors.append(f"/pauses/{index}: answer {pause['answer']} not valid for reason {pause['reason']}")
    if created_since(run, ANSWER_TEXT_SINCE):
        errors.extend(f"/pauses/{index}: resolved pause needs answer_text (the human's reply, verbatim; never "
                      "inferred from the request)"
                      for index, pause in enumerate(run["pauses"])
                      if pause["answer"] is not None and "answer_text" not in pause)
    open_count = sum(1 for pause in run["pauses"] if pause["resolved_at"] is None)
    if open_count > 1:
        errors.append(f"/pauses: {open_count} open pauses; at most one wait at a time")
    return errors


def _criteria_pauses(run: dict) -> list[str]:
    """criteria_approval pauses name the list they asked about; after plan_only the run stays L0."""
    errors = []
    for index, pause in enumerate(run["pauses"]):
        asks_criteria = pause["reason"] == CRITERIA_REASON
        if asks_criteria != ("criteria_sha256" in pause):
            errors.append(f"/pauses/{index}: criteria_sha256 goes with reason {CRITERIA_REASON} (qa_run.py criteria)")
        if asks_criteria and pause["phase"] != "Q2":
            errors.append(f"/pauses/{index}: {CRITERIA_REASON} is a Q2 pause")
        if pause["answer"] == PLAN_ONLY and run["level"]["effective"] != "L0":
            errors.append(f"/pauses/{index}: answer {PLAN_ONLY} needs effective L0")
    return errors


def _checkpoint_sequence(run: dict) -> list[str]:
    checkpoints = run["checkpoints"]
    errors = [
        f"/checkpoints/{index}: window must be {index + 1}"
        for index, item in enumerate(checkpoints)
        if item["window"] != index + 1
    ]
    errors.extend(
        f"/checkpoints/{index}: only the last checkpoint may be pending"
        for index, item in enumerate(checkpoints[:-1])
        if item["decision"] == "pending"
    )
    return errors


def _checkpoint_pauses(run: dict) -> list[str]:
    """Checkpoint k is answered by the k-th checkpoint pause: pending = open, decision = answer."""
    pauses = [pause for pause in run["pauses"] if pause["reason"] == "checkpoint"]
    checkpoints = run["checkpoints"]
    if len(pauses) != len(checkpoints):
        return [f"/checkpoints: {len(checkpoints)} checkpoint(s) but {len(pauses)} checkpoint pause(s)"]
    errors = []
    for index, (checkpoint, pause) in enumerate(zip(checkpoints, pauses)):
        expected = "pending" if pause["answer"] is None else pause["answer"]
        if checkpoint["decision"] != expected:
            errors.append(f"/checkpoints/{index}: decision {checkpoint['decision']} but its pause answer is {expected}")
    return errors


def _repo_root_kind(run: dict) -> list[str]:
    return [
        f"{_resource_label(item)}: repo_root only on worktree resources"
        for item in run["created_resources"]
        if "repo_root" in item and item["kind"] != "worktree"
    ]


def _release_answer_level(run: dict) -> list[str]:
    """below_min_score pause at L1: only resumes (continue) or ends (stop); nothing to publish."""
    if run["level"]["effective"] in _PUBLISHING_LEVELS:
        return []
    return [
        f"/pauses/{index}: answer {pause['answer']} needs effective L2+ (L1: continue or stop)"
        for index, pause in enumerate(run["pauses"])
        if pause["answer"] in RELEASE_ANSWERS
    ]


def _publication(run: dict) -> dict:
    return run.get("publication") or {"approvals": [], "outcome": None}


def _approval_pauses(run: dict) -> list[str]:
    """k-th approval = k-th answered preview_approval pause (same answer)."""
    answers = [pause["answer"] for pause in run["pauses"]
               if pause["reason"] == PREVIEW_REASON and pause["answer"] is not None]
    approvals = _publication(run)["approvals"]
    if len(approvals) != len(answers):
        return [f"/publication/approvals: {len(approvals)} approval(s) but {len(answers)} answered "
                "preview_approval pause(s)"]
    return [
        f"/publication/approvals/{index}: answer {approval['answer']} but its pause answer is {answer}"
        for index, (approval, answer) in enumerate(zip(approvals, answers))
        if approval["answer"] != answer
    ]


def _outcome_problems(publication: dict) -> list[str]:
    outcome = publication["outcome"]
    if outcome is None:
        return []
    approvals = publication["approvals"]
    errors = []
    if not approvals or approvals[-1]["answer"] != "approve":
        errors.append("/publication/outcome: needs the last approval to be approve")
    if (outcome["state"] == _OFFLINE) != (outcome["evidence_upload"] == _NO_UPLOAD):
        errors.append(f"/publication/outcome: state {outcome['state']} with evidence_upload "
                      f"{outcome['evidence_upload']} (offline <-> none)")
    if (outcome["evidence_upload"] == _WITHHELD) != bool(outcome.get("withheld")):
        errors.append(f"/publication/outcome: evidence_upload {outcome['evidence_upload']} with "
                      f"{len(outcome.get('withheld', []))} withheld file(s) (withheld <-> non-empty withheld list)")
    return errors


def _publication_consistency(run: dict) -> list[str]:
    """Publication only at effective L2+, after an approval; Q9 passes only when published."""
    publication = _publication(run)
    errors = []
    if "publication" in run and run["level"]["effective"] not in _PUBLISHING_LEVELS:
        errors.append(f"/publication: effective {run['level']['effective']} never publishes (local report only)")
    errors.extend(_outcome_problems(publication))
    q9_passed = any(item["phase"] == "Q9" and item["state"] == "passed" for item in run["phases"])
    outcome = publication["outcome"]
    if q9_passed and (outcome is None or outcome["state"] != "published"):
        errors.append("/phases: Q9 passed needs publication outcome published")
    parts = [item["part"] for item in publication.get("published_parts", [])]
    errors.extend(f"/publication/published_parts: duplicate part {part}" for part in find_duplicates(parts))
    return errors


_CHECKS: tuple[_Check, ...] = (
    _unique_resources,
    _run_owned_ids,
    _via_matches_kind,
    _env_cache_pin,
    _level_order,
    _phase_consistency,
    _pause_consistency,
    _criteria_pauses,
    _checkpoint_sequence,
    _checkpoint_pauses,
    _repo_root_kind,
    _release_answer_level,
    _approval_pauses,
    _publication_consistency,
    run_automation_problems,
    resume_problems,
)


def check_run(run: object, schema: SchemaLite) -> RunReport:
    report = RunReport(errors=schema.validate(run))
    if report.errors:
        return report
    for check in _CHECKS:
        report.errors.extend(check(run))
    report.open_pause = next((pause for pause in run["pauses"] if pause["resolved_at"] is None), None)
    return report
