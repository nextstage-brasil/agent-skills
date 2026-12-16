#!/usr/bin/env python3
"""Assertion records: what a browser-lane check verified, as evidence (`kind: assertion`). Stdlib only.

One small JSON file per check, stored by `qa_evidence.py add --kind assertion` as evidence/S-<n>-<seq>-<slug>.json
(hashed like every capture):
  {step, expect, observed, source, excerpt, match}
  step / expect / observed  one line each, <= 300 chars (observed = failure card "Got")
  source                    a11y_snapshot | page_text | network | console (the tool capability it was read from)
  excerpt                   <= 500 chars of what was read (secrets and e-mails redacted on add)
  match                     true = observed meets expect
Runs created by 0.9.0+ (--check-ledger): a browser-lane pass needs >= 1 record with match true, a fail >= 1 with
match false; a record read through a capability the tool lacks is refused. Records also back the cross-check of a
confirmed defect (references/failure-triage.md) and adherence cites of kind `assertion`.
"""

from __future__ import annotations

import json
from pathlib import Path

from qa_common import ASSERTION_KIND
from qa_secrets import redact

SOURCES = ("a11y_snapshot", "page_text", "network", "console")
# Tool capability each source needs (browser-tools.md): page text is read from the navigated page.
SOURCE_CAPABILITY = {"a11y_snapshot": "a11y_snapshot", "page_text": "navigate", "network": "network",
                     "console": "console"}
TEXT_FIELDS = ("step", "expect", "observed")
MAX_TEXT = 300
MAX_EXCERPT = 500
FIELDS = (*TEXT_FIELDS, "source", "excerpt", "match")


def record_problems(record: object) -> list[str]:
    """Why a record breaks the shape (empty = valid)."""
    if not isinstance(record, dict):
        return ["assertion record must be a JSON object"]
    problems = [f"unknown key {key}" for key in sorted(set(record) - set(FIELDS))]
    problems += [f"missing {key}" for key in FIELDS if key not in record]
    for key in TEXT_FIELDS:
        value = record.get(key)
        if key in record and (not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT
                              or "\n" in value):
            problems.append(f"{key} must be one line of 1-{MAX_TEXT} characters")
    if "source" in record and record["source"] not in SOURCES:
        problems.append(f"source must be one of {', '.join(SOURCES)}")
    excerpt = record.get("excerpt")
    if "excerpt" in record and (not isinstance(excerpt, str) or len(excerpt) > MAX_EXCERPT):
        problems.append(f"excerpt must be text of at most {MAX_EXCERPT} characters")
    if "match" in record and not isinstance(record["match"], bool):
        problems.append("match must be true or false")
    return problems


def normalized(record: dict) -> dict:
    """Stored form: secrets and e-mails redacted in every text, fixed key order."""
    return {key: redact(record[key]) if isinstance(record[key], str) else record[key] for key in FIELDS}


def stored_bytes(record: dict) -> bytes:
    return (json.dumps(normalized(record), indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def load(run_dir: Path, relative: str) -> dict | str:
    """Record at a run-dir path, or why it cannot be used (hash and layout are checked elsewhere)."""
    try:
        record = json.loads((run_dir / relative).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        return f"{relative} unreadable: {exc}"
    problems = record_problems(record)
    return f"{relative}: {'; '.join(problems)}" if problems else record


def scenario_records(run_dir: Path, scenario: dict) -> tuple[list[tuple[str, dict]], list[str]]:
    """(path, record) of the scenario's assertion evidence + one problem per unusable record."""
    records, problems = [], []
    for entry in scenario["evidence"]:
        if entry["kind"] != ASSERTION_KIND:
            continue
        loaded = load(run_dir, entry["path"])
        if isinstance(loaded, str):
            problems.append(loaded)
        else:
            records.append((entry["path"], loaded))
    return records, problems


def capability_problems(scenario: dict, records: list[tuple[str, dict]]) -> list[str]:
    """A record read through a capability the browser tool lacks did not happen."""
    missing = set((scenario.get("tool") or {}).get("missing", []))
    return [f"assertion {path} read from {record['source']} but tool {scenario['tool']['name']} lacks "
            f"{SOURCE_CAPABILITY[record['source']]}"
            for path, record in records if SOURCE_CAPABILITY[record["source"]] in missing]


def outcome_problems(scenario: dict, records: list[tuple[str, dict]]) -> list[str]:
    """Browser lane: a pass shows a met expectation, a fail shows the unmet one (screenshots show screens)."""
    status = scenario["status"]
    wanted = {"pass": True, "fail": False}.get(status)
    if wanted is None or any(record["match"] is wanted for _path, record in records):
        return []
    which = "match true (what was checked and met)" if wanted else "match false (what was expected and not seen)"
    return [f"browser lane status {status} needs an assertion record with {which}: qa_evidence.py add --kind "
            "assertion"]


def unmet(records: list[tuple[str, dict]]) -> list[dict]:
    """Records whose expectation was not met (failure card "Got", cross-check proof)."""
    return [record for _path, record in records if record["match"] is False]
