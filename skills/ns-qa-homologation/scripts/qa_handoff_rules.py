#!/usr/bin/env python3
"""Dev handoff lookup for Q1 (references/intake.md -> Dev handoff). Stdlib only. Pure: no I/O.

The dev flow (ns-execution-gitlab-issue Phase 5) writes qa-handoff.md in its own checkout (gitignored) and posts the
same text as an internal issue comment whose first line is `<!-- ns-dev:handoff;commit=<sha> -->`. Q1 reads the
local file first, else the latest marked comment, and calls it fresh only when its commit is the pinned MR head.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

HANDOFF_FILE = "handoff.json"
HANDOFF_COPY = "dev-handoff.md"
HANDOFF_PATH = "docs/qa/handoff/{iid}/qa-handoff.md"
SOURCE_FILE, SOURCE_COMMENT, SOURCE_NONE = "file", "comment", "none"

_MARKER = re.compile(r"\A\s*<!-- ns-dev:handoff;commit=([0-9a-f]{7,40}) -->[ \t]*(?:\n|\Z)")
_HEADER_COMMIT = re.compile(r"\bcommit:\s*`?([0-9a-f]{7,40})\b")
_AC_LINE = re.compile(r"^\s*-\s+(AC-[0-9]+):", re.MULTILINE)


@dataclass(frozen=True)
class Handoff:
    """Where the dev handoff was found: source file / comment / none, its ref (path or note id), text, commit."""

    source: str
    ref: str | None = None
    text: str | None = None
    commit: str | None = None


NO_HANDOFF = Handoff(SOURCE_NONE)


def comment_list(data: object) -> list[dict]:
    """list_issue_comments output saved as JSON: a list of notes, or an object holding it under `comments`."""
    notes = data.get("comments") if isinstance(data, dict) else data
    if not isinstance(notes, list):
        raise ValueError("comments file: expected a JSON list of notes (or {\"comments\": [...]})")
    return [note for note in notes if isinstance(note, dict) and isinstance(note.get("body"), str)]


def _latest_marked(notes: list[dict]) -> dict | None:
    """Most recent note carrying the handoff marker as its first line (created_at order, else list order)."""
    marked = [(index, note) for index, note in enumerate(notes) if _MARKER.match(note["body"])]
    if not marked:
        return None
    return max(marked, key=lambda pair: (str(pair[1].get("created_at") or ""), pair[0]))[1]


def from_file(relative: str, text: str) -> Handoff:
    """Local qa-handoff.md: commit from its header (`commit: <sha>`)."""
    match = _HEADER_COMMIT.search(text)
    return Handoff(SOURCE_FILE, relative, text, match.group(1) if match else None)


def from_comments(notes: list[dict]) -> Handoff:
    """Latest marked dev issue comment: commit from its marker line; none when no comment carries the marker."""
    note = _latest_marked(notes)
    if note is None:
        return NO_HANDOFF
    ref = note.get("id", note.get("note_id"))
    return Handoff(SOURCE_COMMENT, None if ref is None else str(ref), note["body"], _MARKER.match(note["body"]).group(1))


def same_commit(handoff: str | None, head: str | None) -> bool | None:
    """Fresh = handoff commit is the pinned MR head (abbreviated SHAs compare by prefix); None = nothing to compare."""
    if not handoff or not head:
        return None
    return head.startswith(handoff) or handoff.startswith(head)


def handoff_record(run_id: str, handoff: Handoff, mr_head: str | None) -> dict:
    """handoff.json: where the dev handoff came from, its commit, freshness against the pinned MR head, AC ids."""
    return {
        "run_id": run_id,
        "source": handoff.source,
        "ref": handoff.ref,
        "commit": handoff.commit,
        "mr_head": mr_head,
        "fresh": same_commit(handoff.commit, mr_head),
        "ac_ids": _AC_LINE.findall(handoff.text) if handoff.text else [],
    }


def handoff_problems(record: object, run_id: str) -> list[str]:
    """Q1 exit gate: the lookup ran for this run (source none is a valid answer)."""
    if not isinstance(record, dict) or record.get("run_id") != run_id:
        return [f"{HANDOFF_FILE} missing or of another run: run qa_run.py handoff"]
    return []
