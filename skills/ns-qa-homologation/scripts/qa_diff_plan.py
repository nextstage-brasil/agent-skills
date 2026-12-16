#!/usr/bin/env python3
"""Q3 diff budget (qa_run.py diff-plan): which MR files to read, with which argv, how many lines. Stdlib only.

Local git first: `git diff --numstat <base>...<head>` lists the changed files; lockfiles, generated output, tests and
binaries are skipped by path; every other file gets the same read-only argv prefix + its path, read at most
MAX_LINES lines (references/impact-mapping.md). The agent reads only files it maps to a screen / API / job.
The MCP stays for MR metadata, and for diffs only when a commit is not available locally (exit 2 says so).
Git calls never write.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import PurePosixPath

from qa_common import InvalidInput, Rejected

DIFF_PLAN_FILE = "diff-plan.json"  # run-dir copy of the plan (impact.md cites it)
MAX_LINES = 300
_GIT_TIMEOUT_S = 60
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/@{}^~-]*$")  # commit sha or ref name; never an option
_LOCKFILES = frozenset({
    "package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml", "bun.lockb", "composer.lock",
    "Gemfile.lock", "poetry.lock", "Pipfile.lock", "uv.lock", "Cargo.lock", "go.sum", "mix.lock", "pubspec.lock",
    "packages.lock.json", "gradle.lockfile",
})
_GENERATED_DIRS = frozenset({"dist", "build", "out", "coverage", "vendor", "node_modules", "__generated__",
                             "generated", ".next", ".nuxt"})
_GENERATED_NAME = re.compile(r"(?:\.min\.(?:js|css)|\.map|\.generated\.[A-Za-z0-9]+|\.g\.dart|\.pb\.go|_pb2\.py|"
                             r"\.snap)$")
_TEST_DIRS = frozenset({"test", "tests", "__tests__", "spec", "e2e", "cypress", "playwright"})
_TEST_NAME = re.compile(r"(?:\.(?:test|spec|cy)\.[A-Za-z0-9]+|_test\.go|_spec\.rb|Test\.(?:java|kt|cs|php))$"
                        r"|^test_[^/]+\.py$")


def skip_reason(path: str) -> str | None:
    """Why a changed file is not read at Q3 (None = review candidate)."""
    parts = PurePosixPath(path).parts
    name = parts[-1] if parts else path
    if name in _LOCKFILES or name.endswith(".lock"):
        return "lockfile"
    if any(part in _GENERATED_DIRS for part in parts[:-1]) or _GENERATED_NAME.search(name):
        return "generated"
    if any(part in _TEST_DIRS for part in parts[:-1]) or _TEST_NAME.search(name):
        return "test"
    return None


@dataclass(frozen=True)
class ChangedFile:
    path: str
    added: int | None  # None = binary (numstat "-")
    removed: int | None

    @property
    def lines(self) -> int:
        return (self.added or 0) + (self.removed or 0)


def parse_numstat(text: str) -> list[ChangedFile]:
    """`git diff --numstat -z` output: "<added>\\t<removed>\\t<path>\\0", renames "<a>\\t<r>\\t\\0<old>\\0<new>\\0"."""
    fields = text.split("\0")
    files, index = [], 0
    while index < len(fields):
        head = fields[index]
        index += 1
        if not head:
            continue
        added, removed, path = (head.split("\t", 2) + ["", ""])[:3]
        if not path:  # rename / copy: old path, then new path
            path = fields[index + 1] if index + 1 < len(fields) else ""
            index += 2
        if path:
            files.append(ChangedFile(path, None if added == "-" else int(added), None if removed == "-" else int(removed)))
    return files


def _git(repo: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=False, timeout=_GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidInput(f"git {args[0]} in {repo}: {exc}") from exc


def _local_commit(repo: str, ref: str, label: str) -> None:
    if not _REF.match(ref):
        raise InvalidInput(f"--{label} {ref!r} is not a commit sha or ref name")
    if _git(repo, "cat-file", "-e", f"{ref}^{{commit}}").returncode != 0:
        raise Rejected(f"{label} {ref} is not available locally: git fetch it (read-only), or read the MR diffs "
                       "with read_merge_request (MCP fallback)")


def diff_plan(repo: str, base: str, head: str, max_lines: int = MAX_LINES) -> dict:
    """Review list + skipped files of base...head (merge-base diff, as the MR shows it)."""
    _local_commit(repo, base, "base")
    _local_commit(repo, head, "head")
    done = _git(repo, "diff", "--numstat", "-z", "--no-renames", f"{base}...{head}")
    if done.returncode != 0:
        raise InvalidInput(f"git diff --numstat failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    review, skipped = [], []
    for item in parse_numstat(done.stdout.decode("utf-8", "replace")):
        reason = "binary" if item.added is None else skip_reason(item.path)
        if reason:
            skipped.append({"path": item.path, "reason": reason})
        else:
            review.append({"path": item.path, "lines": item.lines, "cut": item.lines > max_lines})
    return {
        "range": f"{base}...{head}",
        "argv_prefix": ["git", "-C", repo, "--no-pager", "diff", "-U3", f"{base}...{head}", "--"],
        "max_lines": max_lines,
        "review": review,
        "skipped": skipped,
    }
