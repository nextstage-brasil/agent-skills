#!/usr/bin/env python3
"""Run-dir facts the report states beyond the gated artifacts (references/report-rendering.md). Stdlib only.

Read once by qa_report.py, kept in ReportInputs.facts, so section builders stay pure:
  issue_lines   issue criteria line coverage (issue-lines.json + acceptance.yml), or None (no issue-lines.json)
  rounds        runner round manifests of Q6 (qa_runner.py), in round order
  fix_diffs     spec fix diff text by ledger path (raw/spec-fix/...); a missing file reads as empty
  assertions    assertion records by evidence path (qa_assertions.py); unusable ones are left out
Everything here was already checked by the ledger gate when it matters; this module only reads.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from qa_assertions import load as load_assertion
from qa_common import ASSERTION_KIND
from qa_plan_rules import issue_line_summary
from qa_rounds import MANIFEST_DIR

ISSUE_LINES_FILE = "issue-lines.json"


@dataclass(frozen=True)
class IssueLines:
    checklist: bool
    total: int
    covered: int
    excluded: int


@dataclass(frozen=True)
class ReportFacts:
    issue_lines: IssueLines | None = None
    rounds: tuple = ()
    fix_diffs: dict = field(default_factory=dict)
    assertions: dict = field(default_factory=dict)


def _json(path: Path) -> object:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _issue_lines(run_dir: Path, acceptance: dict) -> IssueLines | None:
    data = _json(run_dir / ISSUE_LINES_FILE)
    if not isinstance(data, dict) or not isinstance(data.get("lines"), list):
        return None
    summary = issue_line_summary(acceptance, data)
    return IssueLines(bool(data.get("checklist")), summary["total"], summary["covered"], summary["excluded"])


def _rounds(run_dir: Path) -> tuple:
    folder = run_dir / MANIFEST_DIR
    if not folder.is_dir():
        return ()
    found = [_json(path) for path in sorted(folder.glob("results-*.json"))]
    manifests = [item for item in found if isinstance(item, dict) and item.get("phase") == "Q6"]
    return tuple(sorted(manifests, key=lambda item: item.get("at", "")))


def _text(path: Path) -> str:
    try:
        return "" if path.is_symlink() else path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def load_facts(run_dir: Path, acceptance: dict, ledger: dict | None) -> ReportFacts:
    scenarios = (ledger or {}).get("scenarios", [])
    diffs = {attempt["fix_diff"]["path"]: _text(run_dir / attempt["fix_diff"]["path"])
             for scenario in scenarios for attempt in scenario["history"] if "fix_diff" in attempt}
    assertions = {}
    for scenario in scenarios:
        for entry in scenario["evidence"]:
            if entry["kind"] == ASSERTION_KIND:
                record = load_assertion(run_dir, entry["path"])
                if isinstance(record, dict):
                    assertions[entry["path"]] = record
    return ReportFacts(_issue_lines(run_dir, acceptance), _rounds(run_dir), diffs, assertions)
