#!/usr/bin/env python3
"""Tests for the 0.14.0 criteria rules: `source: issue` proves its origin, and nothing runs on criteria the agent
inferred until the human approves the exact list (qa_run.py criteria). Stdlib only.

Every rejection asserts its specific reason so an unrelated rule cannot make it pass.
"""

from __future__ import annotations

import json
import os
import unittest

from test_qa_run_cli import _RunDirCase, _run_at
from qa_artifacts import read_yaml  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_criteria_rules import confirmed_text, criteria_sha256  # noqa: E402
from qa_common import Rejected  # noqa: E402

VERSION = "0.14.0"
REPLY = "yes, that is the list"
DOCUMENT = "# Records\n\nA saved record must appear in the list\nwithout a page reload.\n"
QUOTE = "a saved record must appear in the list without a page reload"
DESCRIPTION = "Please add the record form to the app.\n"


def _criterion(number: int, source: str, criticality: str = "medium", extra: str = "") -> str:
    assumption = '    assumption: "Nobody wrote it"\n' if source == "derived" else ""
    return (f'  - id: AC-{number}\n    text: "Behavior number {number} is visible"\n    source: {source}\n'
            f"    criticality: {criticality}\n    ambiguity: clear\n{assumption}{extra}")


def _quote(file: str, text: str) -> str:
    return f'    source_quote: {{ file: {file}, text: "{text}" }}\n'


def _acceptance(*criteria: str, searched: str | None = "[docs/records.md]") -> str:
    tail = f"documents_searched: {searched}\n" if searched is not None else ""
    return "acceptance_version: 1\nissue: group/app#42\ncriteria:\n" + "".join(criteria) + tail


INFERRED = _acceptance(_criterion(1, "derived", "critical"), _criterion(2, "derived", "low"))
DOCUMENTED = _acceptance(_criterion(1, "issue", "critical", _quote("docs/records.md", QUOTE)),
                         _criterion(2, "derived", "low"))


class _CriteriaCase(_RunDirCase):
    def setUp(self):
        super().setUp()
        (self.root / "docs" / "records.md").write_text(DOCUMENT, encoding="utf-8")
        (self.run_dir / "issue-description.md").write_text(DESCRIPTION, encoding="utf-8")

    def start(self, acceptance: str, level: str = "L1", version: str = VERSION) -> None:
        self.write_run(_run_at("Q1", level, version=version))
        self.write_acceptance(acceptance)

    def write_acceptance(self, text: str) -> None:
        (self.run_dir / "acceptance.yml").write_text(text, encoding="utf-8")

    def acceptance(self) -> dict:
        return read_yaml(self.run_dir / "acceptance.yml")

    def criteria(self, *args: str) -> tuple[int, dict]:
        return self.qa("criteria", "--profile", str(self.profile), *args)

    def answer(self, answer: str, text: str = REPLY) -> tuple[int, dict]:
        return self.criteria("--answer", answer, "--answer-text", text)

    def pass_q2(self) -> tuple[int, dict]:
        return self.qa("phase", "--profile", str(self.profile), "--set", "Q2", "--state", "passed")

    def step(self) -> dict:
        code, payload = self.qa("next", "--profile", str(self.profile))
        self.assertEqual(code, 0, payload)
        return payload["step"]

    def assertRefused(self, result: tuple[int, dict], reason: str):
        self.assertEqual(result[0], 2, result[1])
        self.assertReason(result[1]["errors"], reason)

    def assertNeeded(self, expected: bool):
        code, payload = self.criteria()
        self.assertEqual((code, payload.get("needed")), (0, expected), payload)


class OriginTests(_CriteriaCase):
    def _problem(self, extra: str) -> tuple[int, dict]:
        self.start(_acceptance(_criterion(1, "issue", "high", extra)))
        return self.criteria()

    def test_issue_source_without_proof_refused(self):
        refused = "source issue needs issue_lines or source_quote"
        self.assertRefused(self._problem('    origin: "issue description"\n'), refused)
        self.assertRefused(self.pass_q2(), refused)

    def test_quote_must_be_in_the_file(self):
        self.assertRefused(self._problem(_quote("docs/records.md", "records are exported as a spreadsheet")),
                           "source_quote not found in docs/records.md")
        self.assertRefused(self._problem(_quote("docs/records.md", "record")), "needs >= 12 characters")
        self.assertRefused(self._problem(_quote("docs/absent.md", QUOTE)), "file not found")

    def test_quote_only_from_documents(self):
        (self.root / "save.ts").write_text(f"// {QUOTE}\n", encoding="utf-8")
        (self.run_dir / "intake.md").write_text(QUOTE, encoding="utf-8")
        os.symlink(self.root / "save.ts", self.root / "docs" / "linked.md")
        own_notes = (self.run_dir / "intake.md").relative_to(self.root).as_posix()
        cases = {"save.ts": "is not a document", own_notes: "is QA run output", own_notes.replace("docs/qa", "docs/QA"): "QA run output", f"docs/./{own_notes[5:]}": "QA run output",
                 "docs/linked.md": "symlink", "../outside.md": "must be a path inside"}
        for name, reason in cases.items():
            with self.subTest(file=name):
                self.assertRefused(self._problem(_quote(name, QUOTE)), reason)

    def test_run_dir_outside_docs_qa_is_no_source(self):
        self.run_dir = self.root / "evidence" / self.run_dir.name
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "notes.md").write_text(QUOTE, encoding="utf-8")
        name = (self.run_dir / "notes.md").relative_to(self.root).as_posix()
        self.assertRefused(self._problem(_quote(name, QUOTE)), "is QA run output")

    def test_comment_quote_ignores_qa_reports_and_dev_handoffs(self):
        def note(body: str) -> None:
            (self.run_dir / "issue-comments.json").write_text(json.dumps([{"id": 1, "body": body}]), encoding="utf-8")

        quote = _quote("issue-comments.json", QUOTE)
        for body in (f"<!-- ns-qa:run=42;kind=qa -->\n{QUOTE}", f"<!-- ns-dev:handoff;commit=abc1234 -->\n{QUOTE}"):
            with self.subTest(body=body):
                note(body)
                self.assertRefused(self._problem(quote), "source_quote not found in issue-comments.json")
        note(f"One more thing: {QUOTE}.")
        self.assertEqual(self._problem(quote)[1].get("needed"), False)

    def test_inferred_criterion_cannot_claim_a_source(self):
        self.start(_acceptance(_criterion(1, "derived", "low", _quote("docs/records.md", QUOTE))))
        self.assertRefused(self.criteria(), "a criterion somebody wrote is source issue")


class ConfirmationTests(_CriteriaCase):
    def test_documented_criteria_do_not_ask(self):
        self.start(DOCUMENTED)
        self.assertNeeded(False)
        self.assertFalse((self.run_dir / "criteria.md").exists())
        self.assertEqual(self.pass_q2()[0], 0)

    def test_when_the_human_is_asked(self):
        issue_quote = _quote("issue-description.md", "add the record form to the app")
        documented = _criterion(1, "issue", "low", _quote("docs/records.md", QUOTE))
        cases = {"all inferred, low": _acceptance(_criterion(1, "derived", "low")),
                 "free-text description only": _acceptance(_criterion(1, "issue", "low", issue_quote)),
                 "inferred high": _acceptance(documented, _criterion(2, "derived", "high"))}
        for name, acceptance in cases.items():
            with self.subTest(case=name):
                self.start(acceptance)
                self.assertRefused(self.pass_q2(), "criteria need the human's confirmation")
                self.assertNeeded(True)

    def test_ask_writes_the_list_and_waits(self):
        self.start(INFERRED)
        self.assertNeeded(True)
        shown = (self.run_dir / "criteria.md").read_text(encoding="utf-8")
        for part in ("Behavior number 1 is visible", "Behavior number 2 is visible", "docs/records.md", "`plan_only`"):
            self.assertIn(part, shown)
        step = self.step()
        self.assertEqual((step["action"], step["phase"]), ("wait", "Q2"))
        self.assertEqual(step["bridge"], f"PAUSED: criteria_approval {self.run_dir / 'criteria.md'}")
        self.assertRefused(self.pass_q2(), "criteria need the human's confirmation")
        self.assertNeeded(True)
        self.assertEqual(len(self.read_run()["pauses"]), 1)  # asking again reuses the open pause

    def test_documents_must_be_searched_before_asking(self):
        for searched, reason in ((None, "documents_searched missing"), ("[docs/absent.md]", "file not found")):
            with self.subTest(searched=searched):
                self.start(_acceptance(_criterion(1, "derived", "low"), searched=searched))
                self.assertRefused(self.criteria(), reason)
        self.start(_acceptance(_criterion(1, "derived", "low"), searched="[]"))
        self.assertNeeded(True)

    def test_approve_confirms_the_shown_list(self):
        self.start(INFERRED)
        self.criteria()
        self.assertEqual(self.answer("approve")[0], 0)
        self.assertEqual([item["source"] for item in self.acceptance()["criteria"]], ["confirmed", "confirmed"])
        self.assertEqual(self.read_run()["pauses"][0]["answer_text"], REPLY)
        self.assertNeeded(False)
        self.assertEqual(self.pass_q2()[0], 0)
        self.assertEqual(self.step()["phase"], "Q3")

    def test_approve_refused_for_a_list_not_shown(self):
        self.start(INFERRED)
        self.criteria()
        self.write_acceptance(INFERRED.replace("Behavior number 2", "Other behavior"))
        self.assertRefused(self.answer("approve"), "changed since criteria.md was shown")

    def test_edit_after_approval_asks_again(self):
        self.start(INFERRED)
        self.criteria()
        self.answer("approve")
        approved = (self.run_dir / "acceptance.yml").read_text(encoding="utf-8")
        self.write_acceptance(approved.replace("Behavior number 1", "Other behavior"))
        self.assertRefused(self.pass_q2(), "criteria need the human's confirmation")
        self.assertNeeded(True)

    def test_adjust_asks_again(self):
        self.start(INFERRED)
        self.criteria()
        self.assertEqual(self.answer("adjust", "AC-2 is wrong")[0], 0)
        self.assertEqual(self.step()["phase"], "Q2")
        self.assertRefused(self.pass_q2(), "criteria need the human's confirmation")
        self.assertNeeded(True)
        self.assertEqual(len(self.read_run()["pauses"]), 2)

    def test_plan_only_lowers_the_run_to_l0(self):
        self.start(INFERRED, level="L2")
        self.criteria()
        code, payload = self.answer("plan_only", "just the plan")
        self.assertEqual((code, payload.get("effective")), (0, "L0"), payload)
        self.assertEqual(self.pass_q2()[0], 0)
        run = self.read_run()
        self.assertTrue(any("not confirmed" in cap for cap in run["level"]["caps"]))
        run["level"]["effective"] = "L2"
        self.write_run(run)
        self.assertRefused(self.pass_q2(), "answer plan_only needs effective L0")

    def test_stop_ends_incomplete(self):
        self.start(INFERRED)
        self.criteria()
        self.answer("stop", "leave it")
        step = self.step()
        self.assertEqual((step["phase"], step["outcome"]), ("Q10", "incomplete"))

    def test_answer_needs_the_question_and_the_reply(self):
        self.start(INFERRED)
        self.assertRefused(self.answer("approve"), "no open criteria_approval pause")
        self.criteria()
        self.assertRefused(self.criteria("--answer", "approve"), "--answer-text required")
        self.assertRefused(self.answer("approve", "  "), "--answer-text required")

    def test_agent_cannot_write_confirmed(self):
        low = _criterion(2, "confirmed", "low")
        self.start(_acceptance(_criterion(1, "issue", "high", _quote("docs/records.md", QUOTE)), low))
        self.assertRefused(self.pass_q2(), "source confirmed holds only for the list the human approved")
        self.start(_acceptance(_criterion(1, "confirmed", "critical")), level="L0")
        self.assertRefused(self.pass_q2(), "source confirmed holds only for the list the human approved")

    def test_l0_and_older_runs_do_not_ask(self):
        for level, version in (("L0", VERSION), ("L1", "0.13.0")):
            with self.subTest(level=level, version=version):
                self.start(INFERRED, level, version)
                self.assertNeeded(False)
                self.assertEqual(self.pass_q2()[0], 0)


class ConfirmedTextTests(unittest.TestCase):
    def test_only_the_source_changes(self):
        raw = ('acceptance_version: 1\ncriteria:\n  - { id: AC-1, source: derived, text: "a" }\n  - id: AC-2\n'
               "    source: derived   # inferred\n    text: \"b\"\n")
        self.assertEqual(confirmed_text(raw), raw.replace("source: derived", "source: confirmed"))

    def test_text_that_looks_like_the_key_is_refused(self):
        raw = 'criteria:\n  - { id: AC-1, source: derived, text: "x, source: derived, y" }\n'
        with self.assertRaises(Rejected):
            confirmed_text(raw)

    def test_hash_ignores_source_only(self):
        item = {"id": "AC-1", "text": "a", "criticality": "low", "source": "derived"}
        base = criteria_sha256({"criteria": [item]})
        self.assertEqual(base, criteria_sha256({"criteria": [{**item, "source": "confirmed"}]}))
        for key, value in (("text", "b"), ("criticality", "high"), ("id", "AC-2")):
            self.assertNotEqual(base, criteria_sha256({"criteria": [{**item, key: value}]}))


if __name__ == "__main__":
    unittest.main()
