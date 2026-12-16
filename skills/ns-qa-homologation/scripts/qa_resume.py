#!/usr/bin/env python3
"""Resume rule: may an existing run of the same dev issue continue? Stdlib only. Pure except `mark_superseded`.

Q1 pins the delivery under homologation in run.json `mr` ({ref, head_sha}, null = no MR). On resume the agent
reads the MR head again (read_merge_request) and asks `qa_gate.py --check-resume RUN_JSON --mr-head SHA|none`:
  resume      same delivery, run not done: continue at the phase after run.json `phase`
  superseded  the delivery changed (new head, MR appeared or disappeared): the old run is marked `superseded`
              (its resources stay registered for its own cleanup) and a new run starts at Q0
  done        Q10 passed: the run ended; a new homologation is a new run
Runs created before 0.9.0 record no `mr`: resume, and the agent compares intake.md by hand.
"""

from __future__ import annotations

from dataclasses import dataclass

from qa_common import created_since

RESUME_SINCE = "0.9.0"
NO_MR = "none"
END_PHASE = "Q10"
RESUME, SUPERSEDED, DONE = "resume", "superseded", "done"


@dataclass(frozen=True)
class ResumeDecision:
    action: str
    reason: str
    next_phase: str | None = None

    def as_dict(self) -> dict:
        return {"action": self.action, "reason": self.reason, "next_phase": self.next_phase}


PHASE_ORDER = ("Q0", "Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q7b", "Q8", "Q9", "Q10")


def phase_passed(run: dict, phase: str) -> bool:
    return any(item["phase"] == phase and item["state"] == "passed" for item in run["phases"])


def is_done(run: dict) -> bool:
    """End state of a run: Q10 cleanup passed (the cleanup.log line is written)."""
    return phase_passed(run, END_PHASE)


def _next_phase(run: dict) -> str:
    """Phase after the last passed gate (Q10 retried until it passes)."""
    if run["phase"] is None:
        return PHASE_ORDER[0]
    return PHASE_ORDER[min(PHASE_ORDER.index(run["phase"]) + 1, len(PHASE_ORDER) - 1)]


def _same_head(left: str, right: str) -> bool:
    return left.startswith(right) or right.startswith(left)


def decide(run: dict, mr_head: str) -> ResumeDecision:
    """Decision for a schema-valid run.json and the MR head read now (`none` = no MR found)."""
    if "superseded" in run:
        return ResumeDecision(SUPERSEDED, "run already superseded: start a new run at Q0")
    if is_done(run):
        return ResumeDecision(DONE, f"{END_PHASE} passed: the run ended; a new homologation is a new run at Q0")
    if "mr" not in run:
        if created_since(run, RESUME_SINCE) and phase_passed(run, "Q1"):
            return ResumeDecision(SUPERSEDED, "Q1 passed without run.json mr: the delivery is unknown; start a "
                                  "new run at Q0")
        return ResumeDecision(RESUME, "no MR pinned (run created before Q1 or before 0.9.0): resume; compare "
                              "intake.md with the current MR head by hand", _next_phase(run))
    pinned = run["mr"]
    if pinned is None:
        if mr_head == NO_MR:
            return ResumeDecision(RESUME, "still no MR: same delivery", _next_phase(run))
        return ResumeDecision(SUPERSEDED, "an MR appeared since Q1: the delivery changed; start a new run at Q0")
    if mr_head == NO_MR:
        return ResumeDecision(SUPERSEDED, f"MR {pinned['ref']} no longer found: start a new run at Q0")
    if not _same_head(pinned["head_sha"], mr_head):
        return ResumeDecision(SUPERSEDED, f"MR {pinned['ref']} head moved {pinned['head_sha'][:12]} -> "
                              f"{mr_head[:12]}: new delivery; start a new run at Q0 (never resume old evidence)")
    return ResumeDecision(RESUME, f"MR {pinned['ref']} head unchanged: same delivery", _next_phase(run))


def mark_superseded(run: dict, mr_head: str, at: str) -> None:
    """Record why the run stops (its registered resources stay for its own Q10 / leftover removal)."""
    run["superseded"] = {"at": at, "head_sha": None if mr_head == NO_MR else mr_head}


def run_problems(run: dict) -> list[str]:
    """run.json rules of the pinned delivery (runs created by 0.9.0+ once Q1 passed)."""
    problems = []
    if created_since(run, RESUME_SINCE) and phase_passed(run, "Q1") and "mr" not in run:
        problems.append("/mr: Q1 passed without the pinned delivery (mr {ref, head_sha}, or null when no MR) in "
                        "runs created by 0.9.0+")
    superseded, pinned = run.get("superseded"), run.get("mr")
    if superseded and pinned and superseded["head_sha"] and _same_head(superseded["head_sha"], pinned["head_sha"]):
        problems.append("/superseded: head_sha equals the pinned mr head (same delivery: resume instead)")
    return problems
