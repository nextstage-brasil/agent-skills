#!/usr/bin/env python3
"""Tracker status transitions of a homologation run. Stdlib only. Pure: no I/O.

Q1 status guard (references/status-cycle.md -> Q1 status guard): each applicable side (dev issue; QA issue unless
tracker.qa_issues.mode none) moves from one of its `*_from` states to `*_running`; any side elsewhere stops the run
before anything is written. `*_from` takes one status_source key or a list (dev flow ends in status_done; a rejected
QA issue is homologated again after a fix). Label names come only from tracker.status_source.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

SET, NO_OP, STOP, SKIPPED = "set", "no-op", "stop", "skipped"
STATUS_GUARD_FILE = "status-guard.json"


def _keys_of(value: object) -> tuple[str, ...]:
    """One status_source key or a list of them (profile `*_from`)."""
    if isinstance(value, str):
        return (value,)
    if isinstance(value, list):
        return tuple(item for item in value if isinstance(item, str))
    return ()


@dataclass(frozen=True)
class SideRule:
    """One issue's Q1 transition: from any of `sources` to `running` (profile keys, never labels)."""

    side: str
    sources: tuple[str, ...]
    running: str | None


@dataclass(frozen=True)
class StatusTransitions:
    dev: SideRule
    qa: SideRule | None  # None: tracker.qa_issues.mode none (no QA issue)

    @classmethod
    def from_tracker(cls, tracker: dict) -> "StatusTransitions":
        sync = tracker.get("status_sync") or {}
        dev = SideRule("dev", _keys_of(sync.get("dev_from")), sync.get("dev_running"))
        if tracker["qa_issues"]["mode"] == "none":
            return cls(dev, None)
        return cls(dev, SideRule("qa", _keys_of(sync.get("qa_from")), sync.get("qa_running")))

    def sides(self) -> tuple[SideRule, ...]:
        return (self.dev,) if self.qa is None else (self.dev, self.qa)


@dataclass(frozen=True)
class SideAction:
    side: str
    current: str
    action: str  # set | no-op | stop | skipped
    target_key: str | None
    target_label: str | None
    reason: str


def side_action(rule: SideRule, labels: dict[str, str], current: str, source: str) -> SideAction:
    """Q1 decision for one issue whose current status label is `current`."""
    name = f"tracker.status_sync.{rule.side}"
    if rule.running is None or rule.running not in labels:
        return SideAction(rule.side, current, SKIPPED, None, None,
                          f"{name}_running key absent from {source}: precondition skipped")
    running = labels[rule.running]
    known = {labels[key]: key for key in rule.sources if key in labels}
    if current == running:
        return SideAction(rule.side, current, NO_OP, rule.running, running, f"already {rule.running}")
    if not known:
        return SideAction(rule.side, current, SKIPPED, None, None,
                          f"no {name}_from key present in {source}: precondition skipped")
    if current in known:
        return SideAction(rule.side, current, SET, rule.running, running, f"{known[current]} -> {rule.running}")
    accepted = ", ".join(f"`{label}`" for label in known)
    return SideAction(rule.side, current, STOP, None, None,
                      f"current `{current}` is neither {name}_from ({accepted}) nor {name}_running (`{running}`)")


def q1_actions(transitions: StatusTransitions, labels: dict[str, str], current: dict[str, str],
               source: str) -> list[SideAction]:
    """Every applicable side, evaluated before any write (current = side -> label read with read_issue)."""
    return [side_action(rule, labels, current[rule.side], source) for rule in transitions.sides()]


def guard_record(run_id: str, level: str, actions: list[SideAction], at: str) -> dict:
    """status-guard.json: what Q1 read and decided. L0 records `set` as would-set; apply lists the writes (>= L1)."""
    proceed = all(action.action != STOP for action in actions)
    writes = [action for action in actions if action.action == SET] if proceed and level != "L0" else []
    return {
        "run_id": run_id,
        "level": level,
        "at": at,
        "proceed": proceed,
        "sides": [asdict(action) for action in actions],
        "apply": [{"side": action.side, "label": action.target_label} for action in writes],
    }


def guard_problems(record: object, run_id: str, level: str) -> list[str]:
    """Q1 exit gate: the guard ran for this run; at >= L1 every applicable side may proceed."""
    if not isinstance(record, dict) or record.get("run_id") != run_id:
        return [f"{STATUS_GUARD_FILE} missing or of another run: run qa_run.py status-guard"]
    if level != "L0" and record.get("proceed") is not True:
        return [f"{STATUS_GUARD_FILE}: status guard stopped the run at Q1 (a side outside *_from / *_running)"]
    return []
