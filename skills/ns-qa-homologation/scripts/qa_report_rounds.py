#!/usr/bin/env python3
"""Report pieces about execution proof (qa_report_sections). Stdlib only. Pure.

Issue scope (§1: issue criteria line coverage, free-text issue note), commit proof rows (§7 environment), runner
rounds table (§7), and per failure card: what was observed (assertion record or runner failure), browser
cross-check, spec fix diffs, rerun filter (tag, or none when the spec is reused through listed cases).
"""

from __future__ import annotations

import re

from qa_common import created_since
from qa_junit_rules import TagScope, declared_spec
from qa_markdown import cell, code, details, table, text
from qa_secrets import redact

MAX_DIFF_LINES = 60


def issue_scope_lines(view) -> list[str]:
    """§1: how much of the issue's own criteria list the run covers, or that the issue had none."""
    lines = view.inputs.facts.issue_lines
    if lines is None:
        return []
    if not lines.checklist:
        return [f"- {view.labels.text('issue_free_text')}"]
    return [f"- {view.labels.text('issue_lines_coverage', covered=lines.covered, total=lines.total, excluded=lines.excluded)}"]


def commit_rows(view) -> list[tuple[str, str]]:
    """§7 environment: verdict.json commit relation (+ the E2E commit the runner rounds ran on)."""
    labels = view.labels
    commit = (view.inputs.verdict or {}).get("commit")
    rows = []
    if commit is not None:
        match = commit["match"] or "none"
        rows.append(("row_commit_match", cell(labels.text(f"commit_match_{match}", ahead=commit["commits_ahead"]))))
        rows.append(("row_retouched", ", ".join(code(path) for path in commit["retouched_files"])))
    e2e = (view.inputs.ledger or {}).get("e2e_commit")
    if e2e:
        rows.append(("row_e2e_commit", code(e2e)))
    return rows


def _round_check(labels, manifest: dict) -> str:
    missing = [item["path"] for item in manifest["specs"] if item["assertions"] == "missing"]
    reused = sum(1 for item in manifest["specs"] if item["reused"])
    specs = labels.text("round_specs", new=len(manifest["specs"]) - reused, reused=reused)
    assertions = (labels.text("round_assertions_missing", specs=", ".join(missing)) if missing
                  else labels.text("round_assertions_ok"))
    return f"{cell(specs)} · {cell(assertions)}"


def rounds_block(view) -> list[str]:
    """§7: one row per runner round: where it pointed, what ran, reused specs and the assertion check."""
    manifests = view.inputs.facts.rounds
    if not manifests:
        return []
    labels = view.labels
    rows = [[code(item["results"]), code(item["base_url"]), ", ".join(code(spec["path"]) for spec in item["specs"]),
             _round_check(labels, item)] for item in manifests]
    headers = [labels.text(key) for key in ("col_round", "col_target", "col_specs", "col_spec_check")]
    return details(text(labels.text("tech_rounds", count=len(manifests))), table(headers, rows))


def _unmet(view, scenario: dict) -> list[dict]:
    records = view.inputs.facts.assertions
    return [records[entry["path"]] for entry in scenario["evidence"]
            if entry["path"] in records and records[entry["path"]]["match"] is False]


def got_value(view, scenario: dict) -> str:
    """Failure card "Got": the unmet browser assertion (observed + where it was read), else the runner failure."""
    unmet = _unmet(view, scenario)
    if scenario["lane"] == "browser" and unmet:
        record = unmet[-1]
        return f"{code(record['observed'])} ({cell(record['source'])})"
    failures = [item["failure"] for item in scenario["history"] if item["outcome"] == "fail" and item.get("failure")]
    return code(failures[-1]) if failures else ""


def cross_check_value(view, scenario: dict) -> str:
    """Failure card: browser cross-check of a runner-confirmed defect ("" = none recorded)."""
    value = scenario["history"][-1].get("cross_check") if scenario["history"] else None
    if value is None:
        return ""
    unmet = _unmet(view, scenario)
    seen = f" — {code(unmet[-1]['observed'])}" if value == "confirmed" and unmet else ""
    return f"{cell(view.label('cross_check', value))}{seen}"


def _fence(body: list[str]) -> list[str]:
    longest = max((len(run) for line in body for run in re.findall(r"`+", line)), default=0)
    fence = "`" * max(3, longest + 1)
    return [f"{fence}diff", *body, fence]


def fix_diff_blocks(view, scenario: dict) -> list[str]:
    """Failure card: each spec fix as a collapsed diff (truncated, secrets and e-mails redacted)."""
    labels = view.labels
    parts: list[str] = []
    for number, attempt in enumerate(scenario["history"], start=1):
        diff = attempt.get("fix_diff")
        if diff is None:
            continue
        lines = [redact(line) for line in view.inputs.facts.fix_diffs.get(diff["path"], "").splitlines()]
        body = lines[:MAX_DIFF_LINES]
        if len(lines) > MAX_DIFF_LINES:
            body.append(labels.text("diff_truncated", count=len(lines) - MAX_DIFF_LINES, path=diff["path"]))
        summary = labels.text("spec_fix_diff", run=number, added=diff["added"], removed=diff["removed"])
        parts += [""] if parts else []
        parts += details(text(summary), _fence(body))
    return parts


def rerun_tag(view, scenario: dict, spec: str) -> str | None:
    """Tag the rerun command of `spec` filters on: @<iid>:S-n in runs created by 0.9.0-0.12.x, else @S-n; None (whole
    spec file) when the scenario's declared entry for that spec lists cases (titles keep another issue's tags)."""
    run = view.inputs.run
    scope = TagScope.for_run(run["issue"]["dev"], lambda version: created_since(run, version))
    entry = declared_spec(scenario, spec) if scope.declared else None
    return None if entry is not None and entry.get("cases") else scope.tag(scenario["id"])
