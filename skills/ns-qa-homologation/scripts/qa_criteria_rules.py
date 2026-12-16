#!/usr/bin/env python3
"""Q2 criteria basis + human confirmation (references/acceptance-criteria.md -> Criteria confirmation). Stdlib only.

A homologation tests the delivery against what was asked. When nobody wrote that down, the agent can only infer it,
and a criterion inferred from the delivered code agrees with the code by construction. So, in runs created by
CRITERIA_SINCE or later:
  - a `source: issue` criterion proves its origin: issue_lines, or a verbatim source_quote of the issue description, a
    human comment or a project document (never source code, never the run's own notes);
  - effective >= L1 runs nothing on inferred criteria until the human approves the exact list (criteria.md). The
    approval is bound to the list by hash: a later change of a criterion asks again.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from qa_common import InvalidInput, Rejected, canonical_sha256, created_since, load_json, run_dir_file
from qa_handoff_rules import comment_list, from_comments
from qa_i18n import Labels
from qa_markdown import blocks, cell, table, text
from qa_run_rules import CRITERIA_REASON
from qa_yaml_lite import YamlLiteError, parse

CRITERIA_SINCE = "0.14.0"
CRITERIA_FILE = "criteria.md"  # what the human answers, shown verbatim
DESCRIPTION_FILE = "issue-description.md"
COMMENTS_FILE = "issue-comments.json"
CONFIRMED = "confirmed"
DERIVED = "derived"
MIN_QUOTE_CHARS = 12
DOCUMENT_SUFFIXES = (".md", ".mdx", ".txt", ".rst", ".adoc", ".feature")
PLAN_ONLY_CAP = "acceptance criteria not confirmed by the human: plan only"
_QA_OUTPUT = ("docs", "qa")  # QA run output: never a source of what was asked
_QA_MARKER = "ns-qa:run="
_RISKY = ("critical", "high")
_DERIVED_VALUE = re.compile(r"(?m)^(\s*(?:-\s+)?source:\s*)([\"']?)derived\2(?=\s*(?:#.*)?$)")
_DERIVED_INLINE = re.compile(r"([{,]\s*source:\s*)([\"']?)derived\2(?=\s*[,}])")


def criteria_sha256(acceptance: dict) -> str:
    """Hash of what the human approves: each criterion's id, text and criticality (the source changes on approval)."""
    return canonical_sha256([{key: item[key] for key in ("id", "text", "criticality")}
                             for item in acceptance["criteria"]])


def _normalized(value: str) -> str:
    return " ".join(value.split()).casefold()


def _human_comments(path: Path) -> str:
    """Bodies of the saved dev issue comments, without QA reports and dev handoffs (they repeat the delivery)."""
    try:
        notes = comment_list(load_json(path))
    except ValueError as exc:
        raise InvalidInput(f"{COMMENTS_FILE}: {exc}") from exc
    return "\n".join(note["body"] for note in notes
                     if _QA_MARKER not in note["body"] and from_comments([note]).text is None)


def _document(run_dir: Path, repo: Path, relative: str) -> str:
    parts = tuple(part.casefold() for part in PurePosixPath(relative).parts)
    if parts[:2] == _QA_OUTPUT or run_dir.resolve() in (repo / relative).resolve().parents:
        raise Rejected(f"{relative} is QA run output, not a source of what was asked")
    if PurePosixPath(relative).suffix.lower() not in DOCUMENT_SUFFIXES:
        raise Rejected(f"{relative} is not a document ({', '.join(DOCUMENT_SUFFIXES)}): code shows what was built, "
                       "never what was asked")
    try:
        return run_dir_file(repo, relative, "document").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise InvalidInput(f"{relative}: unreadable: {exc}") from exc


def _source_text(run_dir: Path, repo: Path, name: str) -> str:
    if name == COMMENTS_FILE:
        return _human_comments(run_dir_file(run_dir, name, "source_quote file"))
    if name == DESCRIPTION_FILE:
        return run_dir_file(run_dir, name, "source_quote file").read_text(encoding="utf-8")
    return _document(run_dir, repo, name)


def _quote_problem(quote: dict, run_dir: Path, repo: Path) -> str | None:
    wanted = _normalized(quote["text"])
    if len(wanted) < MIN_QUOTE_CHARS:
        return f"source_quote text needs >= {MIN_QUOTE_CHARS} characters"
    try:
        found = wanted in _normalized(_source_text(run_dir, repo, quote["file"]))
    except (Rejected, InvalidInput) as exc:
        return f"source_quote {exc}"
    return None if found else f"source_quote not found in {quote['file']} (copy it verbatim)"


def basis_problems(acceptance: dict, run_dir: Path, repo: Path) -> list[str]:
    """source issue = issue_lines or a quote found in its file; derived / confirmed never claim either."""
    errors = []
    for item in acceptance["criteria"]:
        where = f"acceptance.criteria.{item['id']}"
        quote = item.get("source_quote")
        if item["source"] != "issue":
            if quote or item.get("issue_lines"):
                errors.append(f"{where}: source {item['source']} cites issue_lines / source_quote: a criterion somebody "
                              "wrote is source issue")
            continue
        if quote:
            problem = _quote_problem(quote, run_dir, repo)
            if problem:
                errors.append(f"{where}: {problem}")
        elif not item.get("issue_lines"):
            errors.append(f"{where}: source issue needs issue_lines or source_quote {{file, text}}; nobody wrote it -> "
                          "source derived + assumption")
    return errors


def searched_problems(acceptance: dict, run_dir: Path, repo: Path) -> list[str]:
    """documents_searched: the project documents looked at before inferring, each one a real document."""
    if "documents_searched" not in acceptance:
        return ["acceptance.yml documents_searched missing: list the project documents looked at before inferring "
                "criteria ([] = none exist)"]
    errors = []
    for name in acceptance["documents_searched"]:
        try:
            _document(run_dir, repo, name)
        except (Rejected, InvalidInput) as exc:
            errors.append(f"acceptance.yml documents_searched: {exc}")
    return errors


def _written_down(item: dict) -> bool:
    """Criteria somebody wrote as such: an issue criteria line, a human comment or a project document. A quote of the
    free-text description names the subject, not the expected result."""
    quote = item.get("source_quote")
    return bool(item.get("issue_lines")) or (quote is not None and quote["file"] != DESCRIPTION_FILE)


def confirmation_reasons(acceptance: dict) -> list[str]:
    """Why the human must confirm the criteria (label keys; empty = no confirmation needed)."""
    criteria = acceptance["criteria"]
    reasons = []  # an earlier approval of an edited list is void: confirmed counts as inferred here
    if not any(_written_down(item) for item in criteria):
        reasons.append("criteria_why_undocumented")
    if any(item["source"] != "issue" and item["criticality"] in _RISKY for item in criteria):
        reasons.append("criteria_why_derived")
    return reasons


def _approved(run: dict, acceptance: dict) -> bool:
    answered = [pause for pause in run["pauses"] if pause["reason"] == CRITERIA_REASON and pause["answer"] is not None]
    return bool(answered) and answered[-1]["answer"] == "approve" \
        and answered[-1]["criteria_sha256"] == criteria_sha256(acceptance)


def confirmation_pending(run: dict, acceptance: dict) -> bool:
    """The human must answer before this run goes on (L0 only plans: nothing runs on the criteria)."""
    if run["level"]["effective"] == "L0" or _approved(run, acceptance):
        return False
    return bool(confirmation_reasons(acceptance))


def criteria_problems(run: dict, acceptance: dict, run_dir: Path, repo: Path) -> list[str]:
    """Part of the Q2, Q4, Q6 and Q7 gates (runs created by CRITERIA_SINCE or later)."""
    if not created_since(run, CRITERIA_SINCE):
        return []
    errors = basis_problems(acceptance, run_dir, repo)
    if confirmation_pending(run, acceptance):
        errors.append("criteria need the human's confirmation: run qa_run.py criteria, show criteria.md, wait")
    elif any(item["source"] == CONFIRMED for item in acceptance["criteria"]) and not _approved(run, acceptance):
        errors.append("source confirmed holds only for the list the human approved (qa_run.py criteria --answer approve): "
                      "set it back to derived, run qa_run.py criteria")
    return errors


def confirmed_text(raw: str) -> str:
    """acceptance.yml with every `source: derived` turned into `source: confirmed`, nothing else changed."""
    changed = _DERIVED_INLINE.sub(r"\1confirmed", _DERIVED_VALUE.sub(r"\1confirmed", raw))
    try:
        expected, actual = parse(raw).data, parse(changed).data
    except YamlLiteError as exc:
        raise InvalidInput(f"acceptance.yml: {exc}") from exc
    for item in expected["criteria"]:
        if item["source"] == DERIVED:
            item["source"] = CONFIRMED
    if actual != expected:
        raise Rejected("acceptance.yml: cannot mark the derived criteria confirmed: write `source: derived` on its own "
                       "line")
    return changed


def _asked_source(item: dict) -> str:
    """An item confirmed in an earlier, since edited list is asked again as inferred."""
    return "issue" if item["source"] == "issue" else DERIVED


def _basis_cell(item: dict, labels: Labels) -> str:
    if item.get("source_quote"):
        return cell(f"{item['source_quote']['file']}: {item['source_quote']['text']}")
    if item.get("issue_lines"):
        return cell(", ".join(item["issue_lines"]))
    return cell(f"{labels.text('assumption')}: {item.get('assumption', '—')}")


def render_criteria(acceptance: dict, labels: Labels) -> str:
    """criteria.md: the whole list, where each criterion comes from, what was searched, the possible answers."""
    reasons = confirmation_reasons(acceptance)
    searched = acceptance.get("documents_searched") or []
    rows = [[item["id"], cell(item["text"]), cell(labels.value("criticality", item["criticality"])),
             cell(labels.value("source", _asked_source(item))), _basis_cell(item, labels)] for item in acceptance["criteria"]]
    headers = [labels.text(key) for key in ("col_ac", "col_criterion", "col_criticality", "col_source",
                                            "criteria_col_basis")]
    return "\n".join(blocks(
        [f"# {labels.text('criteria_title', issue=acceptance['issue'])}"],
        [f"- {labels.text(key)}" for key in reasons],
        table(headers, rows),
        [f"{labels.text('criteria_searched')}: " + (", ".join(text(name) for name in searched) or "—")],
        [f"## {labels.text('criteria_question')}"],
        [f"- `{answer}`: {labels.text(f'criteria_answer_{answer}')}" for answer in
         ("approve", "adjust", "plan_only", "stop")],
    )) + "\n"
