#!/usr/bin/env python3
"""Tests for qa_issue_lines.py (Q1 issue criteria lines) and the --check-plan completeness rule. Stdlib only."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import ACCEPTANCE_YML, PLAN_YML, SCRIPTS, _run_script, run_gate, write_json, write_plan_run
from qa_issue_lines import extract_lines  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)

ISSUE_LINES = SCRIPTS / "qa_issue_lines.py"

DESCRIPTION = """# Draft attachments

Context paragraph with a - dash that is not a list.

## Acceptance criteria

- Saving a valid form stores the record
- [x] Invalid input shows an inline error

## Technical notes

- refactor the save handler
```
- [ ] inside a code fence
```
"""

# AC-1 tests L-1; AC-2 tests L-2 (ACCEPTANCE_YML: AC-1 issue, AC-2 derived -> made issue here).
MAPPED_ACCEPTANCE = (ACCEPTANCE_YML
                     .replace('    origin: "issue description"\n', '    origin: "issue description"\n'
                              '    issue_lines: [L-1]\n')
                     .replace("    source: derived\n", "    source: issue\n    issue_lines: [L-2]\n"))


CARD_PLAN = PLAN_YML.replace("    covers:", '    entry: "Records screen"\n    steps: ["open", "save"]\n'
                                             '    expect: "record listed"\n    covers:')


class ExtractTests(unittest.TestCase):
    def test_criteria_section_and_checkboxes(self):
        self.assertEqual(extract_lines(DESCRIPTION),
                         ["Saving a valid form stores the record", "Invalid input shows an inline error"])

    def test_checkbox_anywhere_bold_heading_and_duplicates(self):
        text = ("Intro\n\n- [ ] Export keeps the total\n\n**Critérios de aceite:**\n1. O total confere\n"
                "* [X] Export keeps the total\n\n**Notas**\n- not a criterion\n")
        self.assertEqual(extract_lines(text), ["Export keeps the total", "O total confere"])

    def test_nested_heading_keeps_section_open(self):
        text = "## Acceptance\n### Save\n- stores it\n## Other\n- ignored\n"
        self.assertEqual(extract_lines(text), ["stores it"])

    def test_free_text_issue_has_no_lines(self):
        self.assertEqual(extract_lines("The export total is wrong. Please fix.\n\n- a list without heading\n"), [])


class _RunDir(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name) / "run"
        self.run_dir.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def extract(self, description: str = DESCRIPTION, name: str = "issue-description.md") -> tuple[int, dict]:
        (self.run_dir / "issue-description.md").write_text(description, encoding="utf-8")
        return _run_script(ISSUE_LINES, ["--run-dir", str(self.run_dir), "--description", name], None)


class CliTests(_RunDir):
    def test_writes_issue_lines(self):
        code, payload = self.extract()
        self.assertEqual(code, 0, payload)
        data = json.loads((self.run_dir / "issue-lines.json").read_text(encoding="utf-8"))
        self.assertEqual([(item["id"], item["text"]) for item in data["lines"]],
                         [("L-1", "Saving a valid form stores the record"), ("L-2", "Invalid input shows an inline error")])
        self.assertTrue(data["checklist"])

    def test_description_confined_to_run_dir(self):
        code, payload = self.extract(name="../outside.md")
        self.assertEqual(code, 2, payload)
        self.assertIn("must be a path inside the run dir", payload["errors"][0])
        (self.run_dir / "link.md").symlink_to(self.run_dir / "issue-description.md")
        code, payload = self.extract(name="link.md")
        self.assertEqual(code, 2, payload)
        self.assertIn("symlink", payload["errors"][0])


class PlanCompletenessTests(_RunDir):
    """--check-plan on a run created by 0.8.0: every issue line maps to an AC or an exclusion."""

    def plan(self, acceptance: str = MAPPED_ACCEPTANCE, version: str = "0.8.0", extract: bool = True):
        write_plan_run(self.run_dir, acceptance, CARD_PLAN)
        write_json(self.run_dir / "run.json", {"skill_version": version})
        if extract:
            self.assertEqual(self.extract()[0], 0)
        return run_gate(["--check-plan", str(self.run_dir)])

    def assertRejected(self, result: tuple[int, dict], reason: str) -> None:
        code, payload = result
        self.assertEqual(code, 2, payload)
        self.assertTrue(any(reason in error for error in payload["errors"]), f"{reason!r} not in {payload['errors']}")

    def test_every_line_mapped(self):
        code, payload = self.plan()
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["summary"]["issue_lines"], {"total": 2, "covered": 2, "excluded": 0})

    def test_line_without_ac_refused_until_excluded(self):
        dropped = MAPPED_ACCEPTANCE.replace("    issue_lines: [L-2]\n", "    origin: \"comment\"\n")
        self.assertRejected(self.plan(dropped), "issue line L-2 ('Invalid input shows an inline error') has no AC")
        excluded = dropped + "excluded_lines:\n  - { line: L-2, reason: \"moved to issue 50\", cited_comment: \"PO, 2026-12-01\" }\n"
        code, payload = self.plan(excluded)
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["summary"]["issue_lines"], {"total": 2, "covered": 1, "excluded": 1})

    def test_mapping_errors(self):
        cases = {
            "unknown line": (MAPPED_ACCEPTANCE.replace("[L-2]", "[L-2, L-9]"), "acceptance: L-9 unknown"),
            "tested and excluded": (MAPPED_ACCEPTANCE + "excluded_lines:\n  - { line: L-1, reason: dup }\n",
                                    "issue line L-1 both tested (AC-1) and excluded"),
            "derived citing the issue": (MAPPED_ACCEPTANCE.replace("    source: issue\n    issue_lines: [L-2]\n",
                                                                   "    source: derived\n    issue_lines: [L-2]\n"),
                                         "AC-2: source derived but cites issue lines"),
            "issue source without basis": (MAPPED_ACCEPTANCE.replace("    issue_lines: [L-2]\n", "") +
                                           "excluded_lines:\n  - { line: L-2, reason: dup }\n",
                                           "AC-2: source issue without issue_lines needs origin"),
        }
        for name, (acceptance, reason) in cases.items():
            with self.subTest(case=name):
                self.assertRejected(self.plan(acceptance), reason)

    def test_hand_edited_lines_refused(self):
        self.assertEqual(self.extract()[0], 0)
        path = self.run_dir / "issue-lines.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["lines"] = data["lines"][:1]
        path.write_text(json.dumps(data), encoding="utf-8")
        self.assertRejected(self.plan(MAPPED_ACCEPTANCE.replace("[L-2]", "[]"), extract=False),
                            "issue-lines.json differs from the extraction of issue-description.md")

    def test_required_only_from_0_8_0(self):
        self.assertRejected(self.plan(extract=False), "issue-lines.json missing: run qa_issue_lines.py at Q1")
        code, payload = self.plan(ACCEPTANCE_YML, version="0.7.0", extract=False)
        self.assertEqual(code, 0, payload)

    def test_free_text_issue_skips_completeness(self):
        self.extract("The export total is wrong.\n")
        code, payload = self.plan(ACCEPTANCE_YML, extract=False)
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["summary"]["issue_lines"], {"total": 0, "covered": 0, "excluded": 0})


if __name__ == "__main__":
    unittest.main()
