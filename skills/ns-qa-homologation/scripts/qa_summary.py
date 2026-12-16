#!/usr/bin/env python3
"""Plain-language summary block of verdict.json + qa-judgment.json. Stdlib only. Pure.

Single source of verdict, confidence and test completeness for the reader: first lines of the published
comment at L2+ (qa_publish_rules.comment_bodies), top of report.md §1 at L1 (qa_report_rules).
"""

from __future__ import annotations

from dataclasses import dataclass

from qa_i18n import Labels
from qa_markdown import code


@dataclass(frozen=True)
class Summary:
    """Facts of verdict.json + qa-judgment.json the summary block and the preview header state."""

    verdict: str
    confidence: int
    score: float
    min_score: float
    loop: str
    rounds: int

    @classmethod
    def from_results(cls, verdict: dict, judgment: dict) -> "Summary":
        return cls(verdict["verdict"], verdict["confidence"], judgment["score"], judgment["min_score"],
                   judgment["loop"]["state"], judgment["rounds"])

    def lines(self, labels: Labels) -> list[str]:
        lines = [
            labels.text("summary_verdict", label=labels.text(f"verdict_{self.verdict}"),
                        meaning=labels.text(f"meaning_{self.verdict}")),
            labels.text("summary_confidence", value=self.confidence),
            labels.text("summary_completeness", score=labels.number(self.score),
                        minimum=labels.number(self.min_score)),
            labels.text("summary_loop", state=labels.value("loop", self.loop), rounds=self.rounds),
        ]
        if self.score < self.min_score or self.loop == "ended_below_min":  # published on a human decision
            lines.append(labels.text("summary_below_min"))
        return lines


@dataclass(frozen=True)
class KeptCapture:
    """Screenshot not published (upload failed, or personal data not masked) with the criteria it shows."""

    path: str
    scenario: str
    covers: tuple[str, ...]

    def cell(self) -> str:
        return f"{code(self.path)} ({self.scenario}: {', '.join(self.covers)})"


@dataclass(frozen=True)
class SummaryExtras:
    """Publication facts appended to the summary block (L2+ only)."""

    folder: str
    automation: str | None = None  # L3: Q8 MR link or "none — <skip reason>"
    not_uploaded: tuple[KeptCapture, ...] = ()
    withheld: tuple[KeptCapture, ...] = ()


def summary_block(summary: Summary, labels: Labels, extras: SummaryExtras | None = None) -> list[str]:
    """Summary lines; blank-line separated so each renders as its own paragraph."""
    lines = summary.lines(labels)
    if extras is not None:
        folder = code(extras.folder)
        if extras.automation is not None:
            lines.append(labels.text("summary_e2e", value=extras.automation))
        if extras.not_uploaded:
            lines.append(labels.text("summary_partial", folder=folder,
                                     files=", ".join(item.cell() for item in extras.not_uploaded)))
        if extras.withheld:
            lines.append(labels.text("summary_withheld", count=len(extras.withheld), folder=folder,
                                     files=", ".join(item.cell() for item in extras.withheld)))
    block: list[str] = []
    for line in lines:
        block += [line, ""]
    return block[:-1]
