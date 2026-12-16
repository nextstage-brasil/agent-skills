#!/usr/bin/env python3
"""Next step of a run (qa_run.py next): which phase, which card to read, which gate argv to run. Stdlib only.

Reads only run.json (+ qa-judgment.json loop state). After a compaction or a resume the agent asks this instead of
re-reading the whole skill: the card holds the steps, the gate argv has the run's paths filled in.
  phase     run the phase (card + gate + record)
  wait      a pause is open: ask its question again, wait (bridge mode: return the `bridge` line as is)
  report    effective L0 after Q4: render the plan report, the run ends (Q5-Q10 never run)
  done      Q10 passed: the run ended (new homologation = new run)
  new_run   run.json superseded: start a new run at Q0
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass
from pathlib import Path

from qa_artifacts import JUDGMENT_FILE, LEDGER_FILE, PREVIEW_FILE, RUN_FILE, read_json
from qa_common import Rejected
from qa_criteria_rules import CRITERIA_FILE
from qa_judge_rules import LOOP_BLOCKED
from qa_phase_gates import CONTINUES_WHEN_FAILED, ENDING_ANSWERS, LEVEL_PHASES
from qa_run_rules import CRITERIA_REASON, PREVIEW_REASON

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
CARDS = "references/phases"
_UNKNOWN = "<outcome>"

# Exit-gate argv per phase ({name} filled from the run; <name> stays for the agent). Steps live in the card.
_GATES = {
    "Q0": (("qa_gate.py", "--check-profile", "{profile}", "--repo", "{repo}"), ("qa_gate.py", "--check-run", "{run_json}")),
    "Q1": (("qa_issue_lines.py", "--run-dir", "{run_dir}", "--description", "issue-description.md"),),
    "Q2": (("qa_run.py", "criteria", "--run-dir", "{run_dir}", "--repo", "{repo}", "--profile", "{profile}"),),
    "Q3": (("qa_run.py", "diff-plan", "--run-dir", "{run_dir}", "--repo", "{repo}", "--base", "<MR base sha>",
            "--head", "{mr_head}"),),
    "Q4": (("qa_gate.py", "--check-plan", "{run_dir}"),),
    "Q5": (("qa_gate.py", "--check-env", "<qa-env output.json>", "--run-id", "{run_id}"),),
    "Q6": (("qa_run.py", "init-ledger", "--run-dir", "{run_dir}", "--repo", "{repo}"),
           ("qa_evidence.py", "index", "--run-dir", "{run_dir}", "--ledger", "{ledger}"),
           ("qa_gate.py", "--check-ledger", "{ledger}")),
    "Q7": (("qa_gate.py", "--verdict", "{ledger}", "--profile", "{profile}"),),
    "Q7b": (("qa_judge.py", "--run-dir", "{run_dir}", "--profile", "{profile}"),
            ("qa_report.py", "render", "--run-dir", "{run_dir}", "--profile", "{profile}"),
            ("qa_report.py", "check", "--run-dir", "{run_dir}", "--profile", "{profile}")),
    "Q8": (("qa_automation.py", "status", "--run-dir", "{run_dir}", "--profile", "{profile}"),),
    "Q9": (("qa_publish_plan.py", "preview", "--run-dir", "{run_dir}", "--profile", "{profile}", "--current-status",
            "<label>"),),
    "Q10": (("qa_gate.py", "--check-run", "{run_json}"),
            ("qa_cleanup_plan.py", "--run", "{run_json}", "--outcome", "{outcome}", "--profile", "{profile}")),
    "report": (("qa_report.py", "render", "--run-dir", "{run_dir}", "--profile", "{profile}"),
               ("qa_report.py", "check", "--run-dir", "{run_dir}", "--profile", "{profile}")),
}
_REPORT_CARD = "Q4"  # L0 end: the Q4 card's last section
# pause reason -> file the human must see verbatim (else run.json)
_SHOWN_FILE = {PREVIEW_REASON: PREVIEW_FILE, CRITERIA_REASON: CRITERIA_FILE}


def bridge_line(reason: str, run_dir: Path) -> str:
    """Bridge mode (qa-agent subagent): the final line handed to the parent session, which shows the file verbatim
    to the human and re-invokes the bridge with the human's literal reply."""
    return f"PAUSED: {reason} {run_dir / _SHOWN_FILE.get(reason, RUN_FILE)}"


@dataclass(frozen=True)
class RunPaths:
    run_dir: Path
    profile: Path
    repo: Path

    def values(self, run: dict | None, outcome: str | None) -> dict:
        pinned = (run or {}).get("mr")
        return {
            "run_dir": str(self.run_dir), "run_json": str(self.run_dir / RUN_FILE),
            "ledger": str(self.run_dir / LEDGER_FILE), "profile": str(self.profile), "repo": str(self.repo),
            "run_id": (run or {}).get("run_id", "<run_id>"),
            "mr_head": pinned["head_sha"] if pinned else "<MR head sha>",
            "outcome": outcome or _UNKNOWN,
        }


def _card_path(phase: str) -> Path:
    return SKILL / CARDS / f"{phase}.md"


def _gate_argv(step: str, values: dict) -> list[str]:
    commands = []
    for script, *args in _GATES[step]:
        argv = ["python3", str(SCRIPTS / script), *(arg.format(**values) for arg in args)]
        commands.append(shlex.join(argv))
    return commands


def gate_scripts() -> dict[str, set[str]]:
    """{script: first argument of each gate argv} (doc-code sync test)."""
    found: dict[str, set[str]] = {}
    for commands in _GATES.values():
        for script, first, *_ in commands:
            found.setdefault(script, set()).add(first)
    return found


def _loop_state(run_dir: Path, run: dict) -> str | None:
    path = run_dir / JUDGMENT_FILE
    judgment = read_json(path, JUDGMENT_FILE) if path.is_file() else None
    if not isinstance(judgment, dict) or judgment.get("run_id") != run["run_id"]:
        return None
    return (judgment.get("loop") or {}).get("state")


def _ending_outcome(run: dict, run_dir: Path) -> tuple[bool, str | None]:
    """(run must go to Q10 now, its outcome when the run.json facts decide it)."""
    if _loop_state(run_dir, run) == LOOP_BLOCKED:
        return True, "blocked"
    if any(pause["answer"] in ENDING_ANSWERS for pause in run["pauses"]):
        return True, "incomplete"
    outcome = (run.get("publication") or {}).get("outcome") or {}
    if outcome.get("state") == "offline":
        return True, "gate_failure"
    if outcome.get("state") in ("published", "partial") and outcome.get("evidence_upload") == "partial":
        return True, "upload_partial"
    if any(item["state"] == "failed" and item["phase"] not in CONTINUES_WHEN_FAILED for item in run["phases"]):
        return True, None
    return False, None


def _phase_after(run: dict) -> str | None:
    """Phase after the last gate passed, in the effective level's sequence (None: sequence ended)."""
    level = run["level"]["effective"]
    sequence = LEVEL_PHASES[level]
    if run["phase"] is None:
        return sequence[0]
    if run["phase"] not in sequence:
        raise Rejected(f"run.json phase {run['phase']} does not run at effective {level}")
    states = {item["phase"]: item["state"] for item in run["phases"]}
    index = sequence.index(run["phase"]) + 1
    while index < len(sequence) and sequence[index] in CONTINUES_WHEN_FAILED and states.get(sequence[index]) == "failed":
        index += 1  # recorded failure the run continues past (blocked environment)
    return sequence[index] if index < len(sequence) else None


@dataclass(frozen=True)
class Decision:
    """What comes next: `gate` = _GATES key of the argv to print; `card` = phase card name."""

    action: str
    phase: str | None = None
    card: str | None = None
    gate: str | None = None
    outcome: str | None = None
    note: str | None = None
    pause: str | None = None  # open pause reason (action wait)


def _phase(phase: str, outcome: str | None = None, note: str | None = None) -> Decision:
    return Decision("phase", phase, phase, phase, outcome, note)


def decide(run: dict | None, run_dir: Path) -> Decision:
    """Next step for a --check-run valid run.json (None = no run yet)."""
    if run is None:
        return _phase("Q0")
    if "superseded" in run:
        return Decision("new_run", note="run superseded: start a new run at Q0")
    if any(item["phase"] == "Q10" and item["state"] == "passed" for item in run["phases"]):
        return Decision("done", note="Q10 passed: the run ended")
    pause = next((item for item in run["pauses"] if item["resolved_at"] is None), None)
    if pause:
        return Decision("wait", pause["phase"], pause["phase"], pause=pause["reason"],
                        note=f"open {pause['reason']} pause: ask its question again, wait")
    ending, outcome = _ending_outcome(run, run_dir)
    if ending and run["level"]["effective"] != "L0":
        return _phase("Q10", outcome, None if outcome else "a phase failed: pick the outcome in the Q10 card")
    phase = _phase_after(run)
    if phase is None:
        return Decision("report", card=_REPORT_CARD, gate="report", note="effective L0: render the plan report; run ends")
    return _phase(phase, "success" if phase == "Q10" else None)


def next_step(run: dict | None, paths: RunPaths) -> dict:
    """decide() rendered for the agent: card path, gate argv with the run's paths filled, record argv."""
    decision = decide(run, paths.run_dir)
    values = paths.values(run, decision.outcome)
    step = {"action": decision.action, "phase": decision.phase}
    if decision.card:
        step["card"] = str(_card_path(decision.card))
    if decision.gate:
        step["gate"] = _gate_argv(decision.gate, values)
    if decision.action == "phase":
        step["record"] = shlex.join(["python3", str(SCRIPTS / "qa_run.py"), "phase", "--run-dir", values["run_dir"],
                                     "--profile", values["profile"], "--set", decision.phase, "--state", "passed"])
    if decision.phase == "Q10":
        step["outcome"] = decision.outcome
    if decision.pause:
        step["bridge"] = bridge_line(decision.pause, paths.run_dir)
    if decision.note:
        step["note"] = decision.note
    return step
