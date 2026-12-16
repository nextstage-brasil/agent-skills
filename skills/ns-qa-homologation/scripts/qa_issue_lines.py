#!/usr/bin/env python3
"""Q1 acceptance lines of the development issue for ns-qa-homologation. Stdlib only.

The issue, not the dev handoff, is the first source of acceptance criteria (references/acceptance-criteria.md).
This script extracts the issue description's criteria lines (every checkbox item, and every list item under a
criteria / checklist heading) into RUN_DIR/issue-lines.json: id L-<n>, text, sha256. `qa_gate.py --check-plan`
re-derives them from the saved description and requires each line to map to >= 1 AC (`issue_lines`) or to an
explicit `excluded_lines` entry of acceptance.yml. No line found = free-text issue: no completeness check
(intake.md notes it).

Usage: qa_issue_lines.py --run-dir RUN_DIR --description FILE
       FILE = the issue description as read_issue returned it, saved inside RUN_DIR (e.g. issue-description.md)

Exit codes (1 never returned by design):
  0  issue-lines.json written
  2  refused: description outside the run dir or through a symlink
  3  invalid input: unreadable file, bad usage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "issue_lines", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_common import InvalidInput, Rejected, run_dir_file, sha256_file, write_json_atomic  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402

EXIT_REJECTED = 2
EXIT_INVALID = 3
ISSUE_LINES_FILE = "issue-lines.json"
ISSUE_LINES_SINCE = "0.8.0"  # runs created by this version or later need issue-lines.json at --check-plan
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_ATX = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.*?)[ \t#]*$")
_BOLD_HEADING = re.compile(r"^ {0,3}(?:\*\*|__)(.+?)(?:\*\*|__)[ \t]*:?[ \t]*$")
_BOLD_LEVEL = 7  # a bold-only line acts as a heading below every ATX level
_CHECKBOX = re.compile(r"^[ \t]*(?:[-*+]|[0-9]{1,3}[.)])[ \t]+\[[ xX]\][ \t]+(.+?)[ \t]*$")
_ITEM = re.compile(r"^[ \t]*(?:[-*+]|[0-9]{1,3}[.)])[ \t]+(.+?)[ \t]*$")
_CRITERIA_HEADING = re.compile(
    r"\b(?:acceptance|aceite|aceita[çc][ãa]o|crit[ée]rios?|criteria|criterion|checklist|definition of done)\b",
    re.IGNORECASE,
)


def _text(value: str) -> str:
    return " ".join(value.split())


class _Sections:
    """Tracks whether the current line sits under a criteria heading (until a heading of the same or higher level)."""

    def __init__(self) -> None:
        self.level: int | None = None

    def heading(self, level: int, title: str) -> None:
        if self.level is not None and level <= self.level:
            self.level = None
        if self.level is None and _CRITERIA_HEADING.search(title):
            self.level = level

    @property
    def active(self) -> bool:
        return self.level is not None


def extract_lines(description: str) -> list[str]:
    """Criteria lines of an issue description, in order, whitespace collapsed, duplicates dropped."""
    found: list[str] = []
    sections, fence = _Sections(), None
    for raw in description.splitlines():
        opening = _FENCE.match(raw)
        if opening:
            fence = None if fence and opening.group(1)[0] == fence else (fence or opening.group(1)[0])
            continue
        if fence:
            continue
        atx, bold = _ATX.match(raw), _BOLD_HEADING.match(raw)
        if atx:
            sections.heading(len(atx.group(1)), atx.group(2))
            continue
        if bold:
            sections.heading(_BOLD_LEVEL, bold.group(1))
            continue
        item = _CHECKBOX.match(raw) or (_ITEM.match(raw) if sections.active else None)
        text = _text(item.group(1)) if item else ""
        if text and text not in found:
            found.append(text)
    return found


def _text_sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _issue_lines_record(description: str, relative: str, description_sha256: str) -> dict:
    """issue-lines.json content (templates/qa-issue-lines.schema.json)."""
    lines = extract_lines(description)
    return {
        "issue_lines_version": 1,
        "description": relative,
        "description_sha256": description_sha256,
        "checklist": bool(lines),
        "lines": [{"id": f"L-{index}", "text": text, "sha256": _text_sha256(text)}
                  for index, text in enumerate(lines, start=1)],
    }


def _description_path(run_dir: Path, relative: str) -> Path:
    return run_dir_file(run_dir, relative, "description")


def _read(path: Path, label: str) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InvalidInput(f"{label}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise InvalidInput(f"{label}: not UTF-8: {exc}") from exc


def rederive(run_dir: Path, recorded: dict) -> list[str]:
    """issue-lines.json must equal a fresh extraction of its saved description (no line dropped by hand)."""
    try:
        path = _description_path(run_dir, recorded["description"])
        relative = recorded["description"]
        expected = _issue_lines_record(_read(path, relative), relative, sha256_file(path))
    except (Rejected, InvalidInput) as exc:
        return [f"{ISSUE_LINES_FILE}: {error}" for error in exc.errors]
    if expected != recorded:
        return [f"{ISSUE_LINES_FILE} differs from the extraction of {recorded['description']}: re-run "
                "qa_issue_lines.py (never edit it by hand)"]
    return []


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("issue_lines").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="ns-qa-homologation Q1 issue acceptance lines")
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--description", required=True, help="issue description file, relative to the run dir")
    add_verbose(parser)
    args = parser.parse_args(argv)
    output = Output("issue_lines", verbose=args.verbose, errors_dir=args.run_dir)
    try:
        path = _description_path(args.run_dir, args.description)
        result = _issue_lines_record(_read(path, args.description), args.description, sha256_file(path))
        target = args.run_dir / ISSUE_LINES_FILE
        write_json_atomic(target, result)
    except InvalidInput as exc:
        output.emit({"ok": False, "errors": exc.errors})
        return EXIT_INVALID
    except Rejected as exc:
        output.emit({"ok": False, "errors": exc.errors})
        return EXIT_REJECTED
    except OSError as exc:
        output.emit({"ok": False, "errors": [f"write failed: {exc.strerror or exc}"]})
        return EXIT_INVALID
    output.wrote = [str(target)]
    output.summary = {"checklist": result["checklist"], "lines": len(result["lines"])}
    output.emit({"ok": True, "errors": [], **result})
    return 0


if __name__ == "__main__":
    sys.exit(main())
