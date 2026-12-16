#!/usr/bin/env python3
"""report.md renderer + checker (references/report-rendering.md). Stdlib only. Pure: no I/O.

Every fact comes from a run artifact; the agent writes only the narrative slots (`<!-- slot:... -->`). The tree
puts failures first, keeps the numbered `## 1.` ... `## 8.` headings the publication guard reads, and collapses
detail in GitLab-safe <details> blocks (qa_markdown).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from qa_i18n import GuardWords, Labels
from qa_markdown import details_balance_problems, read_slots
from qa_report_facts import ReportFacts
from qa_report_sections import ReportView, render_sections
from qa_verdict_rules import VERDICTS

SLOT_MAX_CHARS = 300
CONCLUSION_SLOT = "conclusion"
CARD_NOTE_SLOT = "card-note"
_DIGIT = re.compile(r"[0-9]")
_FORBIDDEN_TEXT = ("<", "ns-qa:run=")


@dataclass(frozen=True)
class KeptResource:
    """One run resource Q10 did not remove (cleanup-plan.json `keep` entry or `delete_except` kept files)."""

    kind: str
    id: str
    detail: str


@dataclass(frozen=True)
class KeptResources:
    outcome: str
    items: tuple[KeptResource, ...]

    @classmethod
    def from_cleanup_plan(cls, plan: dict) -> "KeptResources":
        kept = [KeptResource(item["kind"], item["id"], item["reason"]) for item in plan.get("keep", [])]
        kept += [KeptResource(step["kind"], step["id"], ", ".join(step["keep_files"]))
                 for step in plan.get("steps", []) if step.get("action") == "delete_except"]
        return cls(plan["outcome"], tuple(kept))


@dataclass(frozen=True)
class ReportInputs:
    """Validated run artifacts. ledger/verdict/judgment are None at L0 (plan only)."""

    run: dict
    acceptance: dict
    plan: dict
    skill_version: str
    runner: str = "none"
    ledger: dict | None = None
    verdict: dict | None = None
    judgment: dict | None = None
    env: dict | None = None
    ancestry: dict | None = None
    kept: KeptResources | None = None
    facts: ReportFacts = field(default_factory=ReportFacts)

    @property
    def executed(self) -> bool:
        return self.run["level"]["effective"] != "L0" and self.ledger is not None


def slot_names(inputs: ReportInputs) -> list[str]:
    """Slots the rendered report holds: the §1 conclusion + one note per failure card."""
    view = ReportView(inputs, Labels("en"))
    return [CONCLUSION_SLOT, *(f"{CARD_NOTE_SLOT}:{scenario['id']}" for scenario in view.card_scenarios())]


def render(inputs: ReportInputs, labels: Labels, slots: dict[str, str] | None = None) -> str:
    """report.md text; `slots` = narrative already written (kept verbatim; unknown names dropped)."""
    return "\n".join(render_sections(ReportView(inputs, labels), slots or {})) + "\n"


def slot_problems(name: str, content: str, guard: GuardWords) -> list[str]:
    """Rules every slot obeys; the conclusion (in §1, scanned for result claims) also has no digit and no
    verdict label."""
    where = f"slot {name}"
    problems = []
    if len(content) > SLOT_MAX_CHARS:
        problems.append(f"{where}: {len(content)} characters (max {SLOT_MAX_CHARS})")
    if "\n" in content:
        problems.append(f"{where}: one line only")
    problems.extend(f"{where}: contains {text!r}" for text in _FORBIDDEN_TEXT if text in content)
    if content.lstrip().startswith("#"):
        problems.append(f"{where}: no heading")
    if name == CONCLUSION_SLOT:
        if _DIGIT.search(content):
            problems.append(f"{where}: no digits (counts and scores come from the script)")
        lowered = content.lower()
        problems.extend(f"{where}: names verdict label '{label}' (the summary block states the verdict)"
                        for label in guard.labels if re.search(rf"(?<!\w){re.escape(label.lower())}(?!\w)", lowered))
    return problems


def _first_difference(expected: str, actual: str) -> int:
    pairs = zip(expected.split("\n"), actual.split("\n"))
    return next((number for number, (left, right) in enumerate(pairs, start=1) if left != right),
                min(expected.count("\n"), actual.count("\n")) + 1)


def check(inputs: ReportInputs, labels: Labels, report: str) -> list[str]:
    """report.md equals its regeneration from the artifacts (slots aside), slots obey the rules, tags balance."""
    slots, duplicates = read_slots(report)
    errors = [f"slot {name} appears more than once" for name in duplicates]
    known = slot_names(inputs)
    errors.extend(f"slot {name} is not a slot of this report (known: {', '.join(known)})"
                  for name in slots if name not in known)
    guard = GuardWords.for_tag(labels.language, VERDICTS)
    for name, content in slots.items():
        errors.extend(slot_problems(name, content, guard))
    expected = render(inputs, labels, slots)
    if expected != report:
        errors.append(f"report.md line {_first_difference(expected, report)} differs from the rendering of the run "
                      "artifacts: edit only slot text, then re-run qa_report.py render")
    errors.extend(details_balance_problems(report, "report.md"))
    return errors
