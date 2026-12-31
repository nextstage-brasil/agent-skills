#!/usr/bin/env python3
"""Unit tests for judge_receipt.py."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "judge_receipt.py"
CODE_SCRIPT = SCRIPT.parents[2] / "ns-reviewer" / "scripts" / "review_receipt.py"
TABLE = "| File | Checked against | Evidence | Result |\n|---|---|---|---|\n| app.py | caps | app.py:1 | ok |\n"
VERDICT = "Delivery Review: Approved"


class JudgeReceiptTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name).resolve()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "i"],
            cwd=self.root,
            check=True,
        )
        (self.root / "app.py").write_text("a = 1\n")
        self.code_line = self.run_script(CODE_SCRIPT, "write", stdin=TABLE).stdout.strip()
        self.code_id = self.code_line.split()[2]

    def run_script(self, script: Path, *args: str, stdin: str = "") -> subprocess.CompletedProcess:
        return subprocess.run(
            [sys.executable, str(script), *args], cwd=self.root, input=stdin, capture_output=True, text=True
        )

    def write(self, *proof: str, code_receipt: str | None = None, **overrides: object) -> subprocess.CompletedProcess:
        check = {"claim": "a is set", "evidence": [{"type": "internal", "ref": "app.py:1"}]}
        payload = {"score": 10, "verdict": "Approved", "findings": [], "checks": [check], **overrides}
        findings = self.root / ".git" / "findings.json"
        findings.write_text(json.dumps(payload))
        mode = proof or ("--mode", "adhoc")
        return self.run_script(SCRIPT, "write", str(findings), "--code-receipt", code_receipt or self.code_id, *mode)

    def ac_file(self, *lines: str) -> str:
        path = self.root / ".git" / "ac.md"
        path.write_text("#### Acceptance criteria:\n" + "".join(f"- [ ] {line}\n" for line in lines))
        return str(path)

    def hook(self, message: str) -> str:
        payload = json.dumps({"last_assistant_message": message, "cwd": str(self.root)})
        result = self.run_script(SCRIPT, "hook", stdin=payload)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout)["reason"] if result.stdout else ""

    def test_valid_receipt_accepted(self) -> None:
        result = self.write()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.hook(f"{result.stdout}{VERDICT}"), "")

    def test_write_refuses_unproven_approval(self) -> None:
        for overrides, expected in [
            ({"checks": []}, "Approved requires checks"),
            ({"score": 9}, "score == 10"),
            ({"verdict": "Rejected"}, "only an Approved"),
            ({"code_receipt": "0123456789ab"}, "never written"),
        ]:
            with self.subTest(overrides=overrides):
                result = self.write(**overrides)
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)

    def test_missing_ac_token_refused(self) -> None:
        result = self.write("--mode", "issue", "--ac-file", self.ac_file("Shows `btn-save`"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("btn-save", result.stderr)

    def test_proof_that_did_not_run_refused(self) -> None:
        for proof in [("--mode", "issue"), ("--mode", "closure", "--requirements", "ghost.md")]:
            with self.subTest(proof=proof):
                result = self.write(*proof)
                self.assertEqual(result.returncode, 1)
                self.assertIn("prove_ac did not run", result.stderr)

    def test_closure_without_ledger_refused(self) -> None:
        sdd = self.root / "docs" / "versions" / "v1" / "sdd"
        (sdd / "source").mkdir(parents=True)
        (sdd / "source" / "brief.md").write_text("brief\n")
        (sdd / "requirements.md").write_text("#### Acceptance criteria:\n- [ ] Sets `a = 1`\n")
        result = self.write("--mode", "closure", "--version", "v1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("prove_ac rejected", result.stderr)
        self.assertNotIn("Traceback", result.stderr)

    def test_mode_is_required(self) -> None:
        self.assertIn("--mode", self.write("--repo", ".").stderr)

    def test_ac_proof_states_real_coverage(self) -> None:
        for lines, expected in [
            (["Sets `a = 1`", "Feels fast"], "AC proof: pass (1 of 2 AC lines checked)"),
            (["Feels fast"], "AC proof: not proven (0 of 1 AC lines have tokens)"),
            ([], "AC proof: n/a (no AC line in ac.md)"),
        ]:
            with self.subTest(expected=expected):
                result = self.write("--mode", "issue", "--ac-file", self.ac_file(*lines))
                self.assertEqual(result.stdout.splitlines()[0], expected, result.stderr)
        self.assertIn("AC proof: n/a (no AC source)", self.write().stdout)

    def test_hook_requires_true_ac_proof_line(self) -> None:
        receipt = self.write().stdout.splitlines()[1]
        for claimed in ["", "AC proof: pass\n"]:
            with self.subTest(claimed=claimed):
                self.assertIn("n/a (no AC source)", self.hook(f"{claimed}{receipt}\n{VERDICT}"))

    def test_hook_blocks_unbacked_verdict(self) -> None:
        for message in [VERDICT, f"| Delivery verdict | `{VERDICT}` |", f"{self.code_line}\n{VERDICT}"]:
            with self.subTest(message=message):
                self.assertIn("no `Judge receipt:` line", self.hook(message))

    def test_hook_blocks_code_receipt_posing_as_judge(self) -> None:
        self.assertIn("never written", self.hook(f"Judge receipt: {self.code_id}\n{VERDICT}"))

    def test_hook_blocks_after_code_change(self) -> None:
        line = self.write().stdout
        (self.root / "app.py").write_text("a = 2\n")
        self.assertIn("app.py", self.hook(f"{line}{VERDICT}"))

    def test_no_bytecode_left_in_installed_skills(self) -> None:
        skills = self.root / "skills"
        for script in (SCRIPT, SCRIPT.parent / "review_gate.py", SCRIPT.parent / "prove_ac.py", CODE_SCRIPT):
            target = skills / script.relative_to(SCRIPT.parents[2])
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(script, target)
        self.run_script(skills / SCRIPT.relative_to(SCRIPT.parents[2]), "hook", stdin="{}")
        self.assertEqual(list(skills.rglob("__pycache__")), [])

    def test_hook_ignores_other_messages(self) -> None:
        for message in ["Done.", "Delivery Review: Rejected", "Code Review: Approved", f"`{VERDICT}` needs proof."]:
            with self.subTest(message=message):
                self.assertEqual(self.hook(message), "")


if __name__ == "__main__":
    unittest.main()
