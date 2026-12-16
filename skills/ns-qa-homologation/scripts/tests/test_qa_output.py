#!/usr/bin/env python3
"""Tests for qa_output.py (compact script stdout) and its use by the gate scripts."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import GATE, _run_script, filled_profile_text
from qa_output import MAX_ERRORS, Output  # noqa: E402


class OutputTests(unittest.TestCase):
    def test_success_is_one_line_with_wrote_and_summary(self):
        line = Output("judge", wrote=["a.json"], summary={"score": 9}).render(
            {"ok": True, "errors": [], "score": 9, "dimensions": {"x": 1}})
        self.assertNotIn("\n", line)
        self.assertEqual(json.loads(line), {"mode": "judge", "ok": True, "wrote": ["a.json"], "summary": {"score": 9}})

    def test_success_without_summary_keeps_payload_minus_envelope(self):
        line = Output("x").render({"command": "plan", "ok": True, "errors": [], "steps": [1]})
        self.assertEqual(json.loads(line), {"mode": "x", "command": "plan", "ok": True, "wrote": [],
                                            "summary": {"steps": [1]}})

    def test_failure_cuts_errors_and_writes_the_full_list(self):
        errors = [f"error {index}" for index in range(MAX_ERRORS + 5)]
        with tempfile.TemporaryDirectory() as tmp:
            payload = json.loads(Output("gate", errors_dir=Path(tmp)).render({"ok": False, "errors": errors}))
            self.assertEqual((payload["errors"], payload["error_count"]), (errors[:MAX_ERRORS], len(errors)))
            self.assertEqual(payload["errors_file"], str(Path(tmp) / "errors-gate.json"))
            self.assertEqual(json.loads(Path(payload["errors_file"]).read_text(encoding="utf-8")), errors)

    def test_failure_without_directory_uses_a_temp_file(self):
        errors = ["e"] * (MAX_ERRORS + 1)
        payload = json.loads(Output(None).render({"ok": False, "errors": errors}))
        path = Path(payload["errors_file"])
        try:
            self.assertIn("ns-qa-usage-errors-", path.name)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), errors)
        finally:
            path.unlink()

    def test_short_failure_unchanged(self):
        payload = {"ok": False, "errors": ["one"], "extra": 1}
        self.assertEqual(json.loads(Output("m").render(payload)), {"mode": "m", **payload})

    def test_verbose_is_indented_full_payload(self):
        rendered = Output("m", verbose=True, summary={"a": 1}).render({"ok": True, "errors": [], "big": [1, 2]})
        self.assertIn("\n", rendered)
        self.assertEqual(json.loads(rendered), {"mode": "m", "ok": True, "errors": [], "big": [1, 2]})


class GateCompactTests(unittest.TestCase):
    def test_check_profile_default_and_verbose(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp) / "qa-profile.md"
            profile.write_text(filled_profile_text(), encoding="utf-8")
            code, compact = _run_script(GATE, ["--check-profile", str(profile)], Path(tmp), verbose=False)
            self.assertEqual(code, 0, compact)
            self.assertEqual(set(compact), {"mode", "ok", "wrote", "summary"})
            code, full = _run_script(GATE, ["--check-profile", str(profile)], Path(tmp))
            self.assertEqual(code, 0, full)
            self.assertIn("profile_sha256", full)


if __name__ == "__main__":
    unittest.main()
