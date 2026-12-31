#!/usr/bin/env python3
"""Bind a `Code Review: Approved` verdict to the reviewed files.

files  list touched files (tracked changes + untracked)
write  validate the evidence table on stdin, store a receipt, print its line
hook   Claude Code Stop hook: block an Approved verdict without a valid receipt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

TABLE_COLUMNS = ["file", "checked against", "evidence", "result"]
EVIDENCE_REF = re.compile(r"^(?P<path>.+):(?P<line>\d+)(?:-\d+)?$")
DELETED = "deleted"
# Closure steps write handoffs and living specs here after the verdict.
CLOSURE_PREFIX = "docs/"


class ReceiptError(Exception):
    """Receipt cannot be written or no longer matches the reviewed files."""


@dataclass(frozen=True)
class Gate:
    """A verdict the final message may only claim next to a valid receipt."""

    name: str
    receipt_label: str
    verify: Callable[[Path, str, str], None]  # checkout root, receipt ID, final message
    advice: str

    def claims_approval(self, message: str) -> bool:
        line = (
            rf"^[\s>|*_`#-]*(?:{self.name} verdict[\s|*_`]*)?"
            rf"{self.name} Review:[\s*_`]*Approved[\s|*_`.]*$"
        )
        return re.search(line, message, re.MULTILINE) is not None

    def receipts(self, message: str) -> list[re.Match[str]]:
        line = rf"{self.receipt_label}:[\s|*_`]*(?P<id>[0-9a-f]{{12}})\b(?:\s*@\s*(?P<root>[^\n|`]+))?"
        return list(re.finditer(line, message))


def git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True)
    if result.returncode != 0:
        raise ReceiptError(result.stderr.decode("utf-8", "replace").strip() or "git failed")
    return result.stdout.decode("utf-8", "surrogateescape")


def repo_root(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel").strip())


def store_dir(root: Path) -> Path:
    common = Path(git(root, "rev-parse", "--git-common-dir").strip())
    return (common if common.is_absolute() else root / common) / "nextstage-review"


def resolve_base(root: Path, ref: str) -> str:
    return git(root, "merge-base", ref, "HEAD").strip()


def touched_files(root: Path, base: str) -> list[str]:
    changed = git(root, "diff", "--name-only", "--no-renames", "-z", base)
    untracked = git(root, "ls-files", "--others", "--exclude-standard", "-z")
    return sorted({name for name in (changed + untracked).split("\0") if name})


def digest(path: Path) -> str:
    if path.is_symlink():
        content = os.fsencode(os.readlink(path))
    elif path.is_file():
        content = path.read_bytes()
    elif path.is_dir():
        content = b"directory"
    else:
        return DELETED
    return hashlib.sha256(content).hexdigest()


def snapshot(root: Path, base: str) -> dict[str, str]:
    return {name: digest(root / name) for name in touched_files(root, base)}


def split_row(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def parse_table(text: str) -> dict[str, dict[str, str]]:
    rows: dict[str, dict[str, str]] = {}
    in_table = False
    for line in text.splitlines():
        if not line.strip().startswith("|"):
            in_table = False
            continue
        cells = split_row(line)
        if [cell.lower() for cell in cells] == TABLE_COLUMNS:
            in_table = True
        elif in_table and len(cells) == len(TABLE_COLUMNS) and not set("".join(cells)) <= set("-: "):
            row = dict(zip(TABLE_COLUMNS, cells))
            rows[row["file"].strip("`")] = row
    return rows


def text_lines(path: Path) -> list[str] | None:
    """Lines of a text file; None when no line can be cited (empty, binary, not a file)."""
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_text(encoding="utf-8").splitlines() or None
    except UnicodeDecodeError:
        return None


def evidence_errors(root: Path, name: str, evidence: str) -> list[str]:
    path = root / name
    if digest(path) == DELETED:
        return [] if evidence.lower().startswith(DELETED) else [f"{name}: evidence must start with `{DELETED}`"]
    lines = text_lines(path)
    if lines is None:
        return [] if evidence.lower().startswith("n/a") else [f"{name}: no citable line, evidence must start with `n/a`"]

    errors = []
    cites_file = False
    for ref in (part.strip().strip("`") for part in evidence.split(";")):
        match = EVIDENCE_REF.match(ref)
        if not match:
            errors.append(f"{name}: evidence `{ref}` is not path:line")
            continue
        cited = lines if match["path"] == name else text_lines(root / match["path"])
        if cited is None or not 1 <= int(match["line"]) <= len(cited):
            errors.append(f"{name}: evidence `{ref}` does not exist")
        cites_file = cites_file or match["path"] == name
    if not errors and not cites_file:
        errors.append(f"{name}: evidence must cite a line of the file itself")
    return errors


def table_errors(root: Path, files: dict[str, str], rows: dict[str, dict[str, str]]) -> list[str]:
    errors = [f"{name}: row for a file outside the diff" for name in sorted(set(rows) - set(files))]
    for name in files:
        row = rows.get(name)
        if row is None:
            errors.append(f"{name}: no row")
            continue
        if not row["checked against"]:
            errors.append(f"{name}: empty `Checked against`")
        if row["result"].strip("`").lower() != "ok":
            errors.append(f"{name}: result is not `ok`, verdict cannot be Approved")
        errors.extend(evidence_errors(root, name, row["evidence"]))
    return errors


def store_receipt(root: Path, content: dict) -> str:
    body = json.dumps(content, sort_keys=True)
    receipt_id = hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]
    store = store_dir(root)
    store.mkdir(parents=True, exist_ok=True)
    (store / f"{receipt_id}.json").write_text(body, encoding="utf-8")
    return receipt_id


def load_receipt(root: Path, receipt_id: str, key: str) -> dict:
    """Stored receipt; `key` tells code receipts from judge receipts."""
    path = store_dir(root) / f"{receipt_id}.json"
    receipt = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    if key not in receipt:
        raise ReceiptError(f"receipt {receipt_id} was never written")
    return receipt


def write_receipt(root: Path, base_ref: str, table: str) -> str:
    base = resolve_base(root, base_ref)
    files = snapshot(root, base)
    if not files:
        raise ReceiptError("no touched files; committed work needs --base <target branch>")
    errors = table_errors(root, files, parse_table(table))
    if errors:
        raise ReceiptError("\n".join(errors))
    return f"{CODE_GATE.receipt_label}: {store_receipt(root, {'base': base, 'files': files})} @ {root}"


def verify_receipt(root: Path, receipt_id: str) -> None:
    receipt = load_receipt(root, receipt_id, "files")
    reviewed = receipt["files"]
    current = snapshot(root, receipt["base"])
    stale = sorted(
        name
        for name in set(reviewed) | set(current)
        if not name.startswith(CLOSURE_PREFIX) and reviewed.get(name) != current.get(name)
    )
    if stale:
        raise ReceiptError(f"receipt {receipt_id} is stale, changed after review: {', '.join(stale[:10])}")


CODE_GATE = Gate(
    name="Code",
    receipt_label="Review receipt",
    verify=lambda root, receipt_id, _message: verify_receipt(root, receipt_id),
    advice="Read the ns-reviewer SKILL.md, review every touched file, and write the receipt",
)


def verdict_problem(gate: Gate, message: str, cwd: Path) -> str | None:
    if not gate.claims_approval(message):
        return None
    receipts = gate.receipts(message)
    if not receipts:
        return f"no `{gate.receipt_label}:` line"
    for match in receipts:
        try:
            gate.verify(repo_root(Path((match["root"] or str(cwd)).strip())), match["id"], message)
        except ReceiptError as error:
            return str(error)
    return None


def run_hook(gate: Gate) -> int:
    payload = json.load(sys.stdin)
    problem = verdict_problem(gate, payload.get("last_assistant_message") or "", Path(payload.get("cwd") or "."))
    if problem:
        reason = (
            f"`{gate.name} Review: Approved` is not backed by a review: {problem}. {gate.advice}; "
            "or resend the report without the Approved verdict, stating the review was not done."
        )
        print(json.dumps({"decision": "block", "reason": reason}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["files", "write", "hook"])
    parser.add_argument("--repo", default=".", help="path inside the reviewed checkout")
    parser.add_argument("--base", default="HEAD", help="ref the work started from (target branch when committed)")
    args = parser.parse_args(argv)
    if args.command == "hook":
        return run_hook(CODE_GATE)
    try:
        root = repo_root(Path(args.repo))
        if args.command == "files":
            print("\n".join(touched_files(root, resolve_base(root, args.base))))
        else:
            print(write_receipt(root, args.base, sys.stdin.read()))
    except ReceiptError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
