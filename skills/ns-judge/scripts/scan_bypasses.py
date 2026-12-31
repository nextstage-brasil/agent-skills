#!/usr/bin/env python3
"""Scan a diff for suppression candidates. Always exit 0.

Diff source: stdin, or the checkout given by --repo (tracked changes since --base + untracked files).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

PATTERNS = [
    ("noqa", re.compile(r"\bnoqa\b", re.IGNORECASE)),
    ("eslint-disable", re.compile(r"eslint-disable")),
    ("ts-ignore", re.compile(r"@ts-ignore|@ts-expect-error")),
    ("pylint-disable", re.compile(r"pylint:\s*disable")),
    ("nosec", re.compile(r"\bnosec\b")),
    (
        "test-skip",
        re.compile(
            r"@pytest\.mark\.skip|\bit\.skip\b|\bdescribe\.skip\b|\btest\.skip\b|"
            r"\bxit\b|\.skip\(|markTestSkipped"
        ),
    ),
    (
        "type-escape",
        re.compile(r":\s*any\b|\bas\s+any\b|@phpstan-ignore|@psalm-suppress"),
    ),
    ("suppress-warnings", re.compile(r"@SuppressWarnings")),
]


def scan(diff_text: str) -> list[dict]:
    findings: list[dict] = []
    current_file = ""
    new_line = 0
    for raw in diff_text.splitlines():
        if raw.startswith("+++ b/"):
            current_file = raw[6:]
            new_line = 0
            continue
        if raw.startswith("@@"):
            match = re.search(r"\+(\d+)", raw)
            new_line = int(match.group(1)) - 1 if match else 0
            continue
        if raw.startswith("+") and not raw.startswith("+++"):
            new_line += 1
            body = raw[1:]
            for kind, pattern in PATTERNS:
                if pattern.search(body):
                    findings.append(
                        {
                            "kind": kind,
                            "path": current_file,
                            "line": new_line,
                            "text": body.strip(),
                        }
                    )
        elif raw.startswith(" "):
            new_line += 1
    return findings


def git(repo: Path, *args: str) -> str:
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode != 0:
        print(result.stderr.decode("utf-8", "replace").strip(), file=sys.stderr)
    return result.stdout.decode("utf-8", "replace")


def untracked_as_diff(repo: Path) -> str:
    """`git diff` omits untracked files; render each as an all-added hunk."""
    chunks = []
    for name in git(repo, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        path = repo / name
        if not name or not path.is_file():
            continue
        added = "\n".join(f"+{line}" for line in path.read_text(encoding="utf-8", errors="replace").splitlines())
        chunks.append(f"+++ b/{name}\n@@ -0,0 +1 @@\n{added}\n")
    return "".join(chunks)


def checkout_diff(repo: Path, base: str) -> str:
    root = Path(git(repo, "rev-parse", "--show-toplevel").strip() or repo)
    merge_base = git(root, "merge-base", base, "HEAD").strip() or base
    return git(root, "diff", merge_base) + untracked_as_diff(root)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--repo", type=Path, help="scan this checkout instead of stdin")
    parser.add_argument("--base", default="HEAD", help="ref the work started from")
    args = parser.parse_args()
    diff_text = checkout_diff(args.repo, args.base) if args.repo else sys.stdin.read()
    print(json.dumps({"bypasses": scan(diff_text)}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
