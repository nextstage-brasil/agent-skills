#!/usr/bin/env python3
"""Q9 publication plan (references/publication.md). Stdlib only. Pure: no I/O.

One preview.md holds everything the human approves (comment text with the
idempotency marker, attachments, status, target); the publish payload is parsed
back from that same file, so what is published equals what was approved.
"""

from __future__ import annotations

import hashlib
import html
import re
import unicodedata
from dataclasses import dataclass, field

from qa_i18n import GuardWords, Labels
from qa_markdown import OpenDetails, details_balance_problems, details_depths
from qa_secrets import find_secrets
from qa_summary import KeptCapture, Summary, SummaryExtras, summary_block

MARKER_PREFIX = "ns-qa:run="
_TILDE_RUN = re.compile(r"~+")
_COMMENT_HEADING = re.compile(r"^## Comment ([0-9]+)/([0-9]+)$")
_ATTACHMENT_ROW = re.compile(
    r"^\| ([0-9]+) \| ([0-9]+) \| `([^`]+)` \| (S-[0-9]+) \| ([^|]+) \| `([0-9a-f]{64})` \|$"
)
_TARGET_ROW = re.compile(r"^\| Target issue \| `([^`]+)` \(`(dev|qa)`\) \|$")
_STATUS_ROW = re.compile(r"^\| Status \| (?:`([^`]+)` → `([^`]+)`|none — (.+)) \|$")
_CURRENT_ROW = re.compile(r"^\| Current status \| (?:`([^`]+)`|not read) \|$")
_NOT_UPLOADED_ROW = re.compile(r"^\| Not uploaded \| (none|`[^|]+`) \|$")
_VISIBILITY_ROW = re.compile(r"^\| Visibility \| `(internal|public)` \|$")
_DEV_ISSUE_ROW = re.compile(r"^\| Dev issue \| `([^`]+)` \|$")
_DEV_CURRENT_ROW = re.compile(r"^\| Dev current status \| (?:`([^`]+)`|not read) \|$")
_DEV_STATUS_ROW = re.compile(r"^\| Dev status \| (?:`([^`]+)` → `([^`]+)`|none — (.+)) \|$")
# Any score / percentage claim (leftmost match; value irrelevant: §1/§8 must state none).
_SCORE_CLAIM = re.compile(r"[0-9]+(?:[.,][0-9]+)?\s*/\s*10(?![0-9])")
_PERCENT_CLAIM = re.compile(r"[0-9]+(?:[.,][0-9]+)?\s*(?:%|percent\b|por cento\b|por ciento\b|pour cent\b)")
_VERDICT_LINE = re.compile(r"\b(?:verdict|veredito|veredicto|verdetto)\s*[:—–-]")
# Numbered report section heading (qa_report.py "## 1. ..."): ATX = optional indent, 1-6 '#', number
# (leading zeros allowed), '.' or ')'; setext = numbered text line underlined by '===' or '---'.
_ATX_HEADING = re.compile(r"^ {0,3}#{1,6}[ \t]*([0-9]+)[ \t]*[.)]", re.MULTILINE)
# Spans where a heading-looking line is not a heading: fenced code blocks and HTML comments.
_OPAQUE_SPAN = re.compile(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?(?:^ {0,3}\1[ \t]*$|\Z)|<!--.*?(?:-->|\Z)",
                          re.MULTILINE | re.DOTALL)
# Report title (qa_report.py `# {title} — {dev issue ref}`): first H1 line; carries the issue's own text.
_TITLE = re.compile(r"^ {0,3}#[ \t][^\n]*$", re.MULTILINE)
_SETEXT_HEADING = re.compile(r"^ {0,3}([0-9]+)[ \t]*[.)][^\n]*\n {0,3}(?:=+|-+)[ \t]*$", re.MULTILINE)
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
# Sections never scanned for result claims (criteria text, ratios); everything else is, at L2+.
FREE_SECTIONS = range(2, 8)
REQUIRED_SECTIONS = (1, 8)
_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
_EMPHASIS = re.compile(r"[*_`~]")
STATUS_RESULT_KEYS = {"homologated": "homologated", "not_homologated": "homologation_rejected"}


class PreviewFormatError(ValueError):
    """preview.md does not have the structure this module renders."""


def marker(run_id: str, kind: str, part: int) -> str:
    """Part 1 = the spec marker; parts >= 2 carry ';part=<n>' so each comment is idempotent on its own."""
    suffix = "" if part == 1 else f";part={part}"
    return f"<!-- {MARKER_PREFIX}{run_id};kind={kind}{suffix} -->"


@dataclass(frozen=True)
class Target:
    issue: str
    kind: str

    @property
    def project(self) -> str:
        return self.issue.rsplit("#", 1)[0]


@dataclass(frozen=True)
class StatusChange:
    key: str | None
    label: str | None
    reason: str


@dataclass(frozen=True)
class Capture:
    """Publishable screenshot (PII masked) of one scenario."""

    path: str
    scenario: str
    covers: tuple[str, ...]
    sha256: str


@dataclass(frozen=True)
class Attachment:
    """Capture assigned to comment part `part` (batches of max_per_comment)."""

    path: str
    scenario: str
    covers: tuple[str, ...]
    sha256: str
    part: int


@dataclass
class PublicationPlan:
    run_id: str
    target: Target
    status: StatusChange
    evidence_folder: str
    summary: Summary
    visibility: str = "internal"
    pii_masking: str = "not declared"
    attachments: list[Attachment] = field(default_factory=list)
    withheld: list[Capture] = field(default_factory=list)  # screenshots with personal data not masked
    not_uploaded: list[Capture] = field(default_factory=list)
    automation: str | None = None  # L3 only: Q8 MR link or "none — <skip reason>"
    current_status: str | None = None  # QA issue status label read before the preview (read_issue)
    dev: "DevStatus | None" = None  # dev issue result status (runs created by 0.12.0+); None = no dev rows
    bodies: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class DevStatus:
    """Dev issue rows of the preview: tracker.dev_result for the verdict, shown current -> new."""

    issue: str
    change: StatusChange
    current: str | None = None  # dev issue status label read before the preview (read_issue)


def target_of(issue: dict) -> Target:
    return Target(issue["qa"], "qa") if issue["qa"] else Target(issue["dev"], "dev")


@dataclass(frozen=True)
class _ResultSide:
    """Profile section mapping the verdict to an issue's result status, and where that issue stays without one."""

    section: str
    stays: str
    unset: str


_QA_RESULT = _ResultSide("status_result", "QA issue stays in qa_running", "status step skipped")
_DEV_RESULT = _ResultSide("dev_result", "dev issue stays in dev_running", "dev issue stays in dev_running")


def _result_status(side: _ResultSide, verdict: str, result_keys: dict, labels: dict, source: str,
                   held: str | None) -> StatusChange:
    """Result status only for Homologated / Not homologated; names from status_source. held = why the judge result
    withholds the status (below the bar without publish_with_status)."""
    if held:
        return StatusChange(None, None, held)
    profile_key = STATUS_RESULT_KEYS.get(verdict)
    if profile_key is None:
        return StatusChange(None, None, f"verdict {verdict}: {side.stays}")
    key = result_keys.get(profile_key)
    if key is None:
        return StatusChange(None, None, f"tracker.{side.section}.{profile_key} not set: {side.unset}")
    if key not in labels:
        return StatusChange(None, None, f"key {key} absent from {source}: status step skipped")
    return StatusChange(key, labels[key], f"verdict {verdict}")


def status_change(target: Target, verdict: str, status_result: dict, labels: dict, source: str,
                  held: str | None = None) -> StatusChange:
    """QA issue result status (tracker.status_result); none when there is no QA issue."""
    if target.kind != "qa":
        return StatusChange(None, None, "no QA issue: development issue status unchanged")
    return _result_status(_QA_RESULT, verdict, status_result, labels, source, held)


def dev_status_change(verdict: str, dev_result: dict, labels: dict, source: str,
                      held: str | None = None) -> StatusChange:
    """Dev issue result status (tracker.dev_result, optional, any qa_issues.mode): same mapping and hold as the QA
    issue; key unset -> dev issue stays in dev_running."""
    return _result_status(_DEV_RESULT, verdict, dev_result, labels, source, held)


def captures_of(ledger: dict) -> tuple[list[Capture], list[Capture]]:
    """(PII-masked screenshots, withheld screenshots) in ledger order; unmasked ones are never published."""
    publishable, withheld = [], []
    for scenario in ledger["scenarios"]:
        for entry in scenario["evidence"]:
            if entry["kind"] != "screenshot":
                continue
            capture = Capture(entry["path"], scenario["id"], tuple(scenario["covers"]), entry["sha256"])
            (publishable if entry["pii_scrubbed"] is True else withheld).append(capture)
    return publishable, withheld


def batch_attachments(captures: list[Capture], not_uploaded: list[str], max_per_comment: int):
    """(attachments to post, consecutively batched per comment part; captures kept local after a failed upload)."""
    kept = [item for item in captures if item.path in not_uploaded]
    posted = [item for item in captures if item.path not in not_uploaded]
    batched = [Attachment(item.path, item.scenario, item.covers, item.sha256, index // max_per_comment + 1)
               for index, item in enumerate(posted)]
    return batched, kept


def _kept(captures: list[Capture]) -> tuple[KeptCapture, ...]:
    return tuple(KeptCapture(item.path, item.scenario, item.covers) for item in captures)


def intro_lines(plan: "PublicationPlan", labels: Labels) -> list[str]:
    """Summary block of comment part 1 (qa_summary) with the publication facts of this plan."""
    extras = SummaryExtras(folder=plan.evidence_folder, automation=plan.automation,
                           not_uploaded=_kept(plan.not_uploaded), withheld=_kept(plan.withheld))
    return summary_block(plan.summary, labels, extras)


MAX_COMMENT_CHARS = 9500  # GitLab MCP add_issue_comment rejects bodies above 10000 characters; margin for the part header
_HEADING_CUT = re.compile(r"^#{1,6} ")
_CUT_HEADING, _CUT_BLANK, _CUT_LINE = 0, 1, 2  # cut preference: depth-0 heading, depth-0 blank line, any line


def _pieces(text: str, limit: int) -> list[str]:
    """Lines (newline kept); a line longer than limit // 2 is cut into pieces (never happens for tag lines)."""
    step = max(1, limit // 2)
    return [line[start:start + step] for line in text.splitlines(keepends=True)
            for start in range(0, len(line), step)]


def _closing(stack: tuple[OpenDetails, ...]) -> str:
    return "\n</details>\n" * len(stack)


def _opening(stack: tuple[OpenDetails, ...], continued: str) -> str:
    return "".join(f"{item.tag}\n<summary>{item.summary} {continued}</summary>\n\n" for item in stack)


def _cut_rank(pieces: list[str], before: list[tuple[OpenDetails, ...]], cut: int) -> int | None:
    """Preference of cutting before piece `cut` (lower = better); None = never (between <details> and <summary>)."""
    if before[cut]:
        return _CUT_LINE if before[cut][-1].summary else None
    if _HEADING_CUT.match(pieces[cut]):
        return _CUT_HEADING
    return _CUT_BLANK if not pieces[cut - 1].strip() else _CUT_LINE


def _best_cut(candidates: list[tuple[int, int, int]], limit: int) -> int:
    """candidates = (end, rank, chunk size). Best rank, then furthest, among cuts filling at least half the limit
    (a better cut never leaves a near-empty part); none that full -> the furthest cut."""
    full = [item for item in candidates if item[2] >= limit // 2]
    if not full:
        return candidates[-1][0]
    return min(full, key=lambda item: (item[1], -item[0]))[0]


def split_comment_text(text: str, limit: int = MAX_COMMENT_CHARS, continued: str = "(continued)") -> list[str]:
    """Chunks of at most `limit` characters, each balanced on its own: cut at a heading outside <details> first,
    then at a blank line outside <details>, then at any line (_best_cut); a cut inside open <details> closes them
    at the end of the chunk and reopens them (same summary + `continued`) at the start of the next one."""
    if len(text) <= limit:
        return [text]
    pieces = _pieces(text, limit)
    after = details_depths([piece.rstrip("\n") for piece in pieces])
    before = [(), *after]  # open <details> stack before each piece (+ after the last one)
    chunks, start = [], 0
    while start < len(pieces):
        head = _opening(before[start], continued)
        size, candidates = len(head), []
        for end in range(start + 1, len(pieces) + 1):
            size += len(pieces[end - 1])
            total = size + len(_closing(before[end]))
            if total > limit and end > start + 1:
                break
            rank = _CUT_HEADING if end == len(pieces) else _cut_rank(pieces, before, end)
            if rank is not None:
                candidates.append((end, rank, total))
        cut = _best_cut(candidates, limit) if candidates else start + 1
        chunks.append(head + "".join(pieces[start:cut]) + _closing(before[cut]))
        start = cut
    return chunks


def comment_bodies(run_id: str, kind: str, report: str, parts: int, intro: list[str],
                   continued: str = "(continued)") -> list[str]:
    """Part 1 = marker + summary + report start; a report longer than the MCP limit continues in parts 2..n
    (split_comment_text), each with its own marker and `run · n/total`. `parts` = minimum count (attachment
    batches)."""
    summary = "\n".join(intro)
    chunks = split_comment_text(f"{summary}\n\n{report.rstrip()}\n", continued=continued)
    total = max(parts, len(chunks))
    bodies = [f"{marker(run_id, kind, 1)}\n\n{chunks[0].rstrip()}\n"]
    for part in range(2, total + 1):
        text = chunks[part - 1].rstrip() if part <= len(chunks) else ""
        tail = f"\n\n{text}" if text else ""
        bodies.append(f"{marker(run_id, kind, part)}\n\n`{run_id}` · {part}/{total}{tail}\n")
    return bodies


def _fence(body: str) -> str:
    longest = max((len(run) for run in _TILDE_RUN.findall(body)), default=0)
    return "~" * max(4, longest + 1)


def _status_cell(status: StatusChange) -> str:
    return f"`{status.key}` → `{status.label}`" if status.key else f"none — {status.reason}"


def _dev_rows(dev: DevStatus | None) -> list[str]:
    if dev is None:
        return []
    return [f"| Dev issue | `{dev.issue}` |",
            f"| Dev current status | {f'`{dev.current}`' if dev.current else 'not read'} |",
            f"| Dev status | {_status_cell(dev.change)} |"]


def render_preview(plan: PublicationPlan) -> str:
    parts = len(plan.bodies)
    lines = [
        f"# Publication preview — `{plan.run_id}`",
        "",
        "Answer: `approve` (publish exactly this) · `adjust` (say what to change; new preview) · "
        "`do_not_publish` (nothing posted; run ends incomplete; everything kept).",
        "",
        "| Item | Value |",
        "| ---- | ----- |",
        f"| Target project | `{plan.target.project}` |",
        f"| Target issue | `{plan.target.issue}` (`{plan.target.kind}`) |",
        f"| Visibility | `{plan.visibility}` |",
        f"| Current status | {f'`{plan.current_status}`' if plan.current_status else 'not read'} |",
        f"| Status | {_status_cell(plan.status)} |",
        *_dev_rows(plan.dev),
        f"| Verdict | `{plan.summary.verdict}` |",
        f"| Confidence | {plan.summary.confidence}% |",
        f"| Homologation score | {plan.summary.score:g}/10 (minimum {plan.summary.min_score:g}; loop "
        f"`{plan.summary.loop}`; rounds {plan.summary.rounds}) |",
        f"| Not uploaded | {', '.join(f'`{item.path}`' for item in plan.not_uploaded) or 'none'} |",
        f"| PII masking | {plan.pii_masking} |",
        *([f"| E2E merge request | {plan.automation} |"] if plan.automation is not None else []),
        f"| Comments | {parts} |",
        f"| Local evidence folder | `{plan.evidence_folder}` |",
        "",
        "## Attachments",
        "",
        "| # | Comment | File | Scenario | AC | sha256 |",
        "| - | ------- | ---- | -------- | -- | ------ |",
    ]
    lines.extend(
        f"| {index} | {item.part} | `{item.path}` | {item.scenario} | {', '.join(item.covers)} | `{item.sha256}` |"
        for index, item in enumerate(plan.attachments, start=1)
    )
    withheld = ", ".join(f"`{item.path}`" for item in plan.withheld) or "none"
    lines += ["", f"Withheld (personal data not masked; kept locally, cleanup keeps them): {withheld}", ""]
    for part, body in enumerate(plan.bodies, start=1):
        fence = _fence(body)
        lines += [f"## Comment {part}/{parts}", "", f"{fence}markdown", body.rstrip("\n"), fence, ""]
    return "\n".join(lines)


def _one(pattern: re.Pattern, lines: list[str], label: str) -> re.Match:
    matches = [match for match in map(pattern.match, lines) if match]
    if len(matches) != 1:
        raise PreviewFormatError(f"preview.md: expected one {label} row, found {len(matches)}")
    return matches[0]


def _comments(lines: list[str]) -> list[str]:
    bodies, index = [], 0
    while index < len(lines):
        heading = _COMMENT_HEADING.match(lines[index])
        if not heading:
            index += 1
            continue
        if int(heading.group(1)) != len(bodies) + 1 or index + 2 >= len(lines):
            raise PreviewFormatError(f"preview.md: comment heading out of order at line {index + 1}")
        opening = lines[index + 2]
        fence = opening[: len(opening) - len("markdown")]
        if not opening.endswith("markdown") or not fence or set(fence) != {"~"}:
            raise PreviewFormatError(f"preview.md: comment {heading.group(1)} has no opening fence")
        try:
            end = lines.index(fence, index + 3)
        except ValueError as exc:
            raise PreviewFormatError(f"preview.md: comment {heading.group(1)} fence never closed") from exc
        bodies.append("\n".join(lines[index + 3:end]) + "\n")
        index = end + 1
    if not bodies:
        raise PreviewFormatError("preview.md: no comment section")
    return bodies


def _optional(pattern: re.Pattern, lines: list[str], label: str) -> re.Match | None:
    matches = [match for match in map(pattern.match, lines) if match]
    if len(matches) > 1:
        raise PreviewFormatError(f"preview.md: expected at most one {label} row, found {len(matches)}")
    return matches[0] if matches else None


def _parse_dev(header: list[str]) -> dict:
    """Dev issue rows (runs created by 0.12.0+): all three or none."""
    rows = (_optional(_DEV_ISSUE_ROW, header, "dev issue"), _optional(_DEV_CURRENT_ROW, header, "dev current status"),
            _optional(_DEV_STATUS_ROW, header, "dev status"))
    if not any(rows):
        return {"dev_status": None, "dev_status_reason": None, "dev_current_status": None}
    if not all(rows):
        raise PreviewFormatError("preview.md: dev issue rows incomplete (Dev issue, Dev current status, Dev status)")
    issue, current, status = rows
    return {
        "dev_status": ({"issue": issue.group(1), "key": status.group(1), "label": status.group(2)}
                       if status.group(1) else None),
        "dev_status_reason": status.group(3),
        "dev_current_status": current.group(1),
    }


def parse_preview(text: str) -> dict:
    """Publish payload fields read back from preview.md (the approved file)."""
    lines = text.split("\n")
    bodies = _comments(lines)
    header = lines[: next(index for index, line in enumerate(lines) if _COMMENT_HEADING.match(line))]
    target = _one(_TARGET_ROW, header, "target issue")
    visibility = _one(_VISIBILITY_ROW, header, "visibility").group(1)
    status = _one(_STATUS_ROW, header, "status")
    current = [match for match in map(_CURRENT_ROW.match, header) if match]
    not_uploaded = _one(_NOT_UPLOADED_ROW, header, "not uploaded").group(1)
    attachments = [
        {"path": row.group(3), "scenario": row.group(4), "covers": row.group(5).split(", "),
         "sha256": row.group(6), "comment": int(row.group(2))}
        for row in map(_ATTACHMENT_ROW.match, header) if row
    ]
    issue, kind = target.group(1), target.group(2)
    return {
        "target": {"project": issue.rsplit("#", 1)[0], "issue": issue, "kind": kind},
        "internal": visibility == "internal",
        "status": {"key": status.group(1), "label": status.group(2)} if status.group(1) else None,
        "status_reason": status.group(3),
        "current_status": current[0].group(1) if current else None,
        **_parse_dev(header),
        "not_uploaded": [] if not_uploaded == "none" else [item.strip("`") for item in not_uploaded.split(", ")],
        "comments": [
            {
                "part": part,
                "marker": body.split("\n", 1)[0],
                "body": body,
                "attachments": [item for item in attachments if item["comment"] == part],
            }
            for part, body in enumerate(bodies, start=1)
        ],
    }


def normalize_claims(text: str) -> str:
    """Text as claims are read: HTML entities decoded, NFKC (fullwidth forms), invisible characters,
    markdown emphasis and link targets removed (NBSP is \\s). Case kept: callers decide case sensitivity."""
    text = unicodedata.normalize("NFKC", html.unescape(text))
    return _LINK.sub(r"\1", _EMPHASIS.sub("", _INVISIBLE.sub("", text)))


_LETTER = r"[^\W\d_]"


def _label_pattern(label: str, status_words: tuple[str, ...]) -> re.Pattern:
    """Whole-phrase match (any script's letters are word characters); case-insensitive unless the label is also a
    scenario status word (en `Blocked`, pt-BR `Bloqueado`)."""
    flags = 0 if label.lower() in status_words else re.IGNORECASE
    phrase = r"\s+".join(re.escape(word) for word in label.split())
    return re.compile(rf"(?<!{_LETTER}){phrase}(?!{_LETTER})", flags)


def _opaque_spans(report: str) -> list[tuple[int, int]]:
    return [match.span() for match in _OPAQUE_SPAN.finditer(report)]


def _inside(offset: int, spans: list[tuple[int, int]]) -> bool:
    return any(start <= offset < end for start, end in spans)


def section_headings(report: str) -> list[tuple[int, int]]:
    """(offset, section number) of every numbered heading, ATX or setext, in document order; lines inside
    fenced code or HTML comments are not headings (they cannot open or close a §2-§7 span)."""
    opaque = _opaque_spans(report)
    found = [(match.start(), int(match.group(1))) for pattern in (_ATX_HEADING, _SETEXT_HEADING)
             for match in pattern.finditer(report) if not _inside(match.start(), opaque)]
    return sorted(found)


def _without_title(report: str, headings: list[tuple[int, int]]) -> str:
    """Blank the template title line (first H1 before any numbered heading): issue text, not a result claim.
    Same length, so heading offsets stay valid."""
    first_heading = headings[0][0] if headings else len(report)
    opaque = _opaque_spans(report)
    title = next((match for match in _TITLE.finditer(report) if not _inside(match.start(), opaque)), None)
    if title is None or title.start() >= first_heading:
        return report
    return report[:title.start()] + " " * (title.end() - title.start()) + report[title.end():]


def claim_text(report: str) -> tuple[str, list[int]]:
    """Report without the title line and the §2-§7 spans between the first §1 and the first §8 (rest of
    title area, §1, §8, §9+, footer and any out-of-order §2-§7 stay) + required sections missing."""
    headings = section_headings(report)
    report = _without_title(report, headings)
    opening = next((offset for offset, number in headings if number == 1), 0)
    closing = next((offset for offset, number in headings if number == 8), len(report))
    kept, cursor = [], 0
    for index, (offset, number) in enumerate(headings):
        if number not in FREE_SECTIONS or not opening < offset < closing:
            continue  # §2-§7 are free only in template order: after the first §1, before the first §8
        end = headings[index + 1][0] if index + 1 < len(headings) else len(report)
        kept.append(report[cursor:offset])
        cursor = end
    kept.append(report[cursor:])
    numbers = {number for _offset, number in headings}
    return "".join(kept), [number for number in REQUIRED_SECTIONS if number not in numbers]


def report_conflicts(report: str, guard: GuardWords) -> list[str]:
    """Result claims in report.md outside §2-§7 at L2+ (publication.md): the script summary block is the
    single source of verdict, confidence and score, so ANY score (`x/10`), percentage (`x%`, `x percent`,
    ...), verdict label (`en` + profile language, templates/qa-report-i18n.json) or verdict line there is
    refused, whatever its value. §2-§7 are not scanned (criteria text, ratios). A missing §1 or §8 heading is
    refused (the report keeps the 8 numbered sections). Safety net behind qa_report.py check."""
    scanned, missing = claim_text(report)
    errors = [f"report.md has no section {number} heading ('## {number}. ...'): the template keeps 8 numbered "
              "sections; everything outside §2-§7 is checked for result claims" for number in missing]
    text = normalize_claims(scanned)
    where = "report.md (outside §2-§7)"
    errors.extend(f"{where} states a score ({match.group(0).strip()}): the summary block is the single source"
                  for match in _SCORE_CLAIM.finditer(text))
    errors.extend(f"{where} states a percentage ({match.group(0).strip()}): the summary block is the single source"
                  for match in _PERCENT_CLAIM.finditer(text.lower()))
    errors.extend(f"{where} restates the verdict ('{match.group(0).strip()}'): the summary block is the single source"
                  for match in _VERDICT_LINE.finditer(text.lower()))
    errors.extend(f"{where} names verdict label '{label}': the summary block is the single source"
                  for label in guard.labels if _label_pattern(label, guard.status_words).search(text))
    return errors


def secret_problems(bodies: list[str], values: tuple[str, ...]) -> list[str]:
    """Secrets in the comment bodies (qa_secrets): comment + line + kind, never the secret itself."""
    return [f"comment {part} line {hit.line}: {hit.kind} found: remove it from report.md (slots) or the artifact "
            "it comes from, then regenerate the preview"
            for part, body in enumerate(bodies, start=1) for hit in find_secrets(body, values)]


def balance_problems(bodies: list[str]) -> list[str]:
    """Each comment part renders on its own: its <details> tags must balance."""
    return [problem for part, body in enumerate(bodies, start=1)
            for problem in details_balance_problems(body, f"comment {part}")]


def body_sha256(body: str) -> str:
    """Identity of one published comment part (its exact text)."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def published_part_problems(bodies: list[str], published: list[dict]) -> list[str]:
    """Parts already on the issue (record --state partial) keep their text: no comment differs from what was
    approved and posted."""
    problems = []
    for item in published:
        part = item["part"]
        if part > len(bodies):
            problems.append(f"comment part {part} already published, but the preview now has {len(bodies)} part(s)")
        elif body_sha256(bodies[part - 1]) != item["sha256"]:
            problems.append(f"comment part {part} already published with other text: keep its text (put the change "
                            "in an unpublished part, or post a correction comment after this run), then regenerate")
    return problems


_RUN_ID_PARTS = re.compile(r"^([0-9]+)-([0-9]{8}T[0-9]{4})Z\Z")


def _newer_runs(own: str, seen: list[str]) -> list[str]:
    """Run ids from issue comment markers that are later runs of the same development issue."""
    mine = _RUN_ID_PARTS.match(own)
    newer = []
    for run_id in seen:
        other = _RUN_ID_PARTS.match(run_id)
        if mine and other and other.group(1) == mine.group(1) and other.group(2) > mine.group(2):
            newer.append(run_id)
    return newer


def status_guard(current: str, running_label: str | None, own_run: str, seen_runs: list[str],
                 running: str = "qa_running") -> str | None:
    """Why the result status must not overwrite the issue's current status (None = set it): mirrors the Q1 guard,
    only the side's *_running status (`running` names it) is overwritten, never a status a person or a later run
    set."""
    if running_label is None:
        return f"tracker.status_sync.{running} label unknown (key absent from status_source): status not set"
    if current != running_label:
        return f"current status `{current}` is not {running} `{running_label}` (changed since Q1): status not set"
    later = _newer_runs(own_run, seen_runs)
    if later:
        return f"newer homologation run(s) on the issue ({', '.join(later)}): status not set"
    return None
