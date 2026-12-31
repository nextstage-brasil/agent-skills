#!/usr/bin/env python3
"""Unit tests for review_receipt.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "review_receipt.py"
HEADER = "| File | Checked against | Evidence | Result |\n| --- | --- | --- | --- |\n"


def row(name: str, evidence: str, result: str = "ok", against: str = "score caps") -> str:
    return f"| `{name}` | {against} | {evidence} | {result} |\n"


class ReceiptTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve() / "repo"
        self.root.mkdir()
        self.git("init", "-q", "-b", "main")
        (self.root / "app.py").write_text("a = 1\n")
        (self.root / "old.py").write_text("gone = 1\n")
        self.commit("init")
        (self.root / "app.py").write_text("a = 2\n")
        (self.root / "new.py").write_text("b = 1\nc = 2\n")
        self.table = HEADER + row("app.py", "app.py:1") + row("new.py", "`new.py:1`; app.py:1")

    def git(self, *args: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(["git", *identity, *args], cwd=self.root, check=True, capture_output=True)

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)

    def run_script(self, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *args], cwd=self.root, input=stdin, capture_output=True, text=True
        )

    def receipt(self, *args: str) -> str:
        result = self.run_script("write", *args, stdin=self.table)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def rejected(self, table: str, expected: str) -> None:
        result = self.run_script("write", stdin=table)
        self.assertEqual(result.returncode, 1)
        self.assertIn(expected, result.stderr)

    def hook(self, message: str) -> str:
        payload = json.dumps({"last_assistant_message": message, "cwd": str(self.root)})
        result = self.run_script("hook", stdin=payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["reason"] if result.stdout else ""

    def test_files_include_untracked(self) -> None:
        self.assertEqual(self.run_script("files").stdout.split(), ["app.py", "new.py"])

    def test_missing_row_for_untracked_file(self) -> None:
        self.rejected(HEADER + row("app.py", "app.py:1"), "new.py: no row")

    def test_bad_evidence(self) -> None:
        for evidence, expected in [
            ("", "is not path:line"),
            ("tests pass", "is not path:line"),
            ("new.py:99", "does not exist"),
            ("ghost.py:1", "does not exist"),
            ("app.py:1", "must cite a line of the file itself"),
        ]:
            with self.subTest(evidence=evidence):
                self.rejected(HEADER + row("app.py", "app.py:1") + row("new.py", evidence), expected)

    def test_row_not_ok_or_unchecked(self) -> None:
        self.rejected(HEADER + row("app.py", "app.py:1", "W1") + row("new.py", "new.py:1"), "result is not `ok`")
        self.rejected(HEADER + row("app.py", "app.py:1", against="") + row("new.py", "new.py:1"), "Checked against")

    def test_row_outside_diff(self) -> None:
        self.rejected(self.table + row("old.py", "old.py:1"), "outside the diff")

    def test_deleted_and_uncitable_files(self) -> None:
        (self.root / "old.py").unlink()
        (self.root / "logo.png").write_bytes(b"\x89\xff\x00")
        (self.root / "empty.py").write_text("")
        self.table += row("old.py", "deleted, no callers") + row("logo.png", "n/a binary") + row("empty.py", "n/a empty")
        self.receipt()

    def test_clean_tree_needs_base(self) -> None:
        self.commit("work")
        self.rejected(self.table, "--base")

    def test_committed_work_with_base(self) -> None:
        self.git("switch", "-q", "-c", "feature")
        self.commit("work")
        self.assertEqual(self.hook(f"{self.receipt('--base', 'main')}\nCode Review: Approved"), "")

    def test_hook_ignores_other_messages(self) -> None:
        for message in [
            "Done.",
            "Code Review: Rejected",
            "`Code Review: Approved` needs a receipt.",
            "Code Review: {Approved|Rejected|Blocked}",
        ]:
            with self.subTest(message=message):
                self.assertEqual(self.hook(message), "")

    def test_hook_blocks_unbacked_verdict(self) -> None:
        for verdict in [
            "Code Review: Approved",
            "**Code Review: Approved**",
            "| Code verdict | `Code Review: Approved` |",
            "- `Code Review: Approved`",
        ]:
            with self.subTest(verdict=verdict):
                self.assertIn("no `Review receipt:` line", self.hook(f"All good.\n{verdict}\nFatto!"))

    def test_hook_blocks_invented_receipt(self) -> None:
        self.assertIn("never written", self.hook("Review receipt: 0123456789ab\nCode Review: Approved"))

    def test_hook_accepts_valid_receipt(self) -> None:
        line = self.receipt()
        self.assertEqual(self.hook(f"{line}\nCode Review: Approved"), "")
        self.assertEqual(self.hook(f"| Review receipt | `{line}` |\n| Code verdict | `Code Review: Approved` |"), "")

    def test_receipt_survives_commit_and_closure_docs(self) -> None:
        line = self.receipt()
        (self.root / "docs").mkdir()
        (self.root / "docs" / "handoff.md").write_text("done\n")
        self.commit("work")
        self.assertEqual(self.hook(f"{line}\nCode Review: Approved"), "")

    def test_receipt_stale_after_change(self) -> None:
        line = self.receipt()
        (self.root / "late.py").write_text("x = 1\n")
        self.assertIn("late.py", self.hook(f"{line}\nCode Review: Approved"))
        (self.root / "late.py").unlink()
        (self.root / "app.py").write_text("a = 3\n")
        self.assertIn("app.py", self.hook(f"{line}\nCode Review: Approved"))

    def test_receipt_written_in_worktree(self) -> None:
        self.git("worktree", "add", "-q", "../tree", "-b", "feature")
        (self.root.parent / "tree" / "app.py").write_text("a = 9\n")
        self.table = HEADER + row("app.py", "app.py:1")
        line = self.receipt("--repo", "../tree")
        self.assertEqual(self.hook(f"{line}\nCode Review: Approved"), "")


if __name__ == "__main__":
    unittest.main()
