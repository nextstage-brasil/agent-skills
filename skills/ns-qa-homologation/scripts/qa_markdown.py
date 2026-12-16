#!/usr/bin/env python3
"""GitLab-safe Markdown building blocks for the rendered report: escaping, tables, <details>, narrative slots.
Stdlib only. Pure.

GitLab renders Markdown inside <details> only with a blank line after </summary> and before </details>, and
treats 4-space indentation as code: blocks are emitted flush left, separated by blank lines. Free text from
artifacts is HTML-escaped, so it can never open or close a tag.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

_WHITESPACE = re.compile(r"\s+")
_BACKTICKS = re.compile(r"`+")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_DETAILS_TAG = re.compile(r"<details(?:\s[^<>]*)?>|</details\s*>", re.IGNORECASE)  # opening or closing tag
_SUMMARY = re.compile(r"<summary>(.*?)</summary>", re.IGNORECASE | re.DOTALL)
_SLOT = re.compile(r"<!-- slot:([a-z][a-z0-9-]*(?::S-[0-9]{1,6})?) -->\n(.*?)<!-- /slot:\1 -->", re.DOTALL)


def text(value: object) -> str:
    """Free text on one line, HTML-escaped (`<`, `>`, `&`): safe in a paragraph, list item or <summary>."""
    return html.escape(_WHITESPACE.sub(" ", str(value)).strip(), quote=False)


def cell(value: object) -> str:
    """Free text for a table cell: one line, escaped, `|` escaped; empty -> em dash."""
    escaped = text(value).replace("|", "\\|")
    return escaped or "—"


def code(value: object) -> str:
    """Inline code span that survives backticks in the value (fence longer than any backtick run inside)."""
    raw = _WHITESPACE.sub(" ", str(value)).strip()
    longest = max((len(run) for run in _BACKTICKS.findall(raw)), default=0)
    fence = "`" * (longest + 1)
    pad = " " if raw.startswith("`") or raw.endswith("`") else ""
    return f"{fence}{pad}{raw}{pad}{fence}".replace("|", "\\|")


def table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """Rows are already-escaped cells."""
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("-" * max(1, len(item)) for item in headers) + " |"]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return lines


def details(summary: str, body: list[str], is_open: bool = False) -> list[str]:
    """One collapsible block; `summary` is already-escaped inline HTML. Blank lines around the body (GitLab)."""
    return ["<details open>" if is_open else "<details>", f"<summary>{summary}</summary>", "", *body, "",
            "</details>"]


def blocks(*parts: list[str]) -> list[str]:
    """Join non-empty line groups with one blank line between them."""
    lines: list[str] = []
    for part in parts:
        if not part:
            continue
        if lines:
            lines.append("")
        lines.extend(part)
    return lines


def _code_lines(lines: list[str]) -> list[bool]:
    """True for lines inside (or opening/closing) a fenced code block."""
    flags, fence = [], None
    for line in lines:
        match = _FENCE.match(line)
        if fence is None and match:
            fence = match.group(1)[0] * len(match.group(1))
            flags.append(True)
        elif fence is not None:
            flags.append(True)
            if line.strip().startswith(fence):
                fence = None
        else:
            flags.append(False)
    return flags


@dataclass(frozen=True)
class OpenDetails:
    """A <details> still open at some point of a text: its opening tag line and its <summary> inner HTML."""

    tag: str
    summary: str


def details_depths(lines: list[str]) -> list[tuple[OpenDetails, ...]]:
    """Stack of open <details> after each line (fenced code ignored). A close without an open leaves the stack
    empty (details_balance_problems reports it)."""
    stacks: list[tuple[OpenDetails, ...]] = []
    stack: list[OpenDetails] = []
    for line, in_code in zip(lines, _code_lines(lines)):
        if not in_code:
            for match in _DETAILS_TAG.finditer(line):
                if match.group(0).lower().startswith("</"):
                    if stack:
                        stack.pop()
                else:
                    stack.append(OpenDetails(match.group(0), ""))
            summary = _SUMMARY.search(line)
            if summary and stack and not stack[-1].summary:
                stack[-1] = OpenDetails(stack[-1].tag, summary.group(1))
        stacks.append(tuple(stack))
    return stacks


def details_balance_problems(value: str, label: str) -> list[str]:
    """<details> tags outside fenced code must nest and close: never a close before its open, none left open."""
    depth, problems = 0, []
    lines = value.split("\n")
    for number, (line, in_code) in enumerate(zip(lines, _code_lines(lines)), start=1):
        if in_code:
            continue
        for match in _DETAILS_TAG.finditer(line):
            depth += -1 if match.group(0).lower().startswith("</") else 1
            if depth < 0:
                problems.append(f"{label} line {number}: </details> without an open <details>")
                depth = 0
    if depth:
        problems.append(f"{label}: {depth} <details> left open")
    return problems


# --- narrative slots -------------------------------------------------------------------------------------------


def slot(name: str, content: str = "") -> list[str]:
    """Marked span the agent may fill (HTML comments: invisible once rendered). Empty slot = the two markers."""
    body = [content] if content else []
    return [f"<!-- slot:{name} -->", *body, f"<!-- /slot:{name} -->"]


def read_slots(report: str) -> tuple[dict[str, str], list[str]]:
    """{slot name: content} found in a report + duplicate names."""
    found: dict[str, str] = {}
    duplicates: list[str] = []
    for match in _SLOT.finditer(report):
        name, content = match.group(1), match.group(2)
        if name in found:
            duplicates.append(name)
        found[name] = content[:-1] if content.endswith("\n") else content
    return found, duplicates
