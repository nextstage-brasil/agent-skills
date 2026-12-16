#!/usr/bin/env python3
"""Tests for qa_report.py / qa_report_rules.py / qa_report_sections.py / qa_i18n.py (report rendered by script)."""

from __future__ import annotations

import dataclasses
import json
import re
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import SCRIPTS, SKILL, _run_script, clone, write_publishable_run
from qa_i18n import GuardWords, Labels, languages, placeholders, resolve_language  # noqa: E402
from qa_publish_rules import report_conflicts  # noqa: E402
from qa_report import load_report_inputs  # noqa: E402
from qa_report_rules import SLOT_MAX_CHARS, render  # noqa: E402
from qa_verdict_rules import VERDICTS  # noqa: E402

REPORT = SCRIPTS / "qa_report.py"
TEMPLATES = SKILL / "templates"
I18N = TEMPLATES / "qa-report-i18n.json"
ACCEPTANCE = """acceptance_version: 1
issue: group/app#42
criteria:
  - { id: AC-1, text: "Save stores the record", source: issue, criticality: medium, ambiguity: clear, origin: "issue description" }
  - { id: AC-2, text: "List shows the record", source: issue, criticality: low, ambiguity: clear, origin: "issue description" }
"""
EMPTY_CONCLUSION = "<!-- slot:conclusion -->\n<!-- /slot:conclusion -->"
# Label prefix (qa_i18n.Labels.value) -> (schema file, JSON path of the enum it labels).
ENUM_LABELS = {
    "status": ("qa-ledger.schema.json", ("properties", "scenarios", "items", "properties", "status")),
    "triage": ("qa-ledger.schema.json", ("properties", "scenarios", "items", "properties", "triage")),
    "data": ("qa-ledger.schema.json", ("properties", "scenarios", "items", "properties", "data_source")),
    "severity": ("qa-ledger.schema.json", ("properties", "findings", "items", "properties", "severity")),
    "evidence": ("qa-ledger.schema.json", ("$defs", "evidence", "properties", "kind")),
    "lane": ("qa-plan.schema.json", ("properties", "scenarios", "items", "properties", "lane")),
    "type": ("qa-plan.schema.json", ("properties", "scenarios", "items", "properties", "type")),
    "area": ("qa-plan.schema.json", ("properties", "areas", "items", "properties", "kind")),
    "criticality": ("qa-acceptance.schema.json", ("properties", "criteria", "items", "properties", "criticality")),
    "source": ("qa-acceptance.schema.json", ("properties", "criteria", "items", "properties", "source")),
    "criterion": ("qa-verdict.schema.json", ("properties", "criteria", "items", "properties", "status")),
    "dimension": ("qa-judgment.schema.json", ("properties", "missing_for_10", "items", "properties", "dimension")),
    "loop": ("qa-judgment.schema.json", ("properties", "loop", "properties", "state")),
}


def _enum(schema_file: str, path: tuple[str, ...]) -> list:
    node = json.loads((TEMPLATES / schema_file).read_text(encoding="utf-8"))
    for key in path:
        node = node[key]
    return node["enum"]


class _RunCase(unittest.TestCase):
    language = "en"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        replacements = {} if self.language == "en" else {"language: en": f"language: {self.language}"}
        self.profile, self.run_dir = write_publishable_run(self.root, profile_replacements=replacements)
        (self.run_dir / "acceptance.yml").write_text(ACCEPTANCE, encoding="utf-8")
        self.report = self.run_dir / "report.md"

    def tearDown(self):
        self._tmp.cleanup()

    def cli(self, command: str, *extra: str) -> tuple[int, dict]:
        return _run_script(REPORT, [command, "--run-dir", str(self.run_dir), "--profile", str(self.profile), *extra],
                           self.root)

    def rendered(self) -> str:
        code, payload = self.cli("render")
        self.assertEqual(code, 0, payload)
        return self.report.read_text(encoding="utf-8")

    def assertRefused(self, *reasons: str) -> None:
        code, payload = self.cli("check")
        self.assertEqual(code, 2, payload)
        for reason in reasons:
            self.assertTrue(any(reason in error for error in payload["errors"]), payload["errors"])


class RenderTests(_RunCase):
    def test_render_then_check(self):
        text = self.rendered()
        for number in range(1, 9):
            self.assertRegex(text, rf"(?m)^## {number}\. ")
        self.assertIn(EMPTY_CONCLUSION, text)
        code, payload = self.cli("check")
        self.assertEqual(code, 0, payload)

    def test_compact_output_names_empty_slots(self):
        code, payload = _run_script(REPORT, ["render", "--run-dir", str(self.run_dir), "--profile", str(self.profile)],
                                    self.root, verbose=False)
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["wrote"], [str(self.report)])
        self.assertEqual(payload["summary"], {"language": "en", "slots": ["conclusion"], "empty_slots": ["conclusion"]})

    def test_rendering_passes_the_publication_guard(self):
        """§1 and §8 state no score, percentage or verdict label: the summary block is their only source."""
        self.assertEqual(report_conflicts(self.rendered(), GuardWords.for_tag(self.language, VERDICTS)), [])

    def test_slot_text_survives_rerender(self):
        conclusion = "Save and list behave as the issue asks; export was not in scope."
        self.report.write_text(self.rendered().replace(
            EMPTY_CONCLUSION, f"<!-- slot:conclusion -->\n{conclusion}\n<!-- /slot:conclusion -->"), encoding="utf-8")
        self.assertIn(conclusion, self.rendered())
        self.assertEqual(self.cli("check")[0], 0)

    def test_slot_rules(self):
        cases = {
            "digit": ("Two screens checked", "Checked 2 screens", "no digits"),
            "verdict label": ("", "The delivery is Homologated", "names verdict label 'Homologated'"),
            "html": ("", "See <b>this</b>", "contains '<'"),
            "too long": ("", "x" * (SLOT_MAX_CHARS + 1), f"(max {SLOT_MAX_CHARS})"),
            "two lines": ("", "first\nsecond", "one line only"),
            "heading": ("", "# Title", "no heading"),
            "marker": ("", "ns-qa:run=x", "contains 'ns-qa:run='"),
        }
        base = self.rendered()
        for name, (_ok, content, reason) in cases.items():
            with self.subTest(case=name):
                self.report.write_text(base.replace(
                    EMPTY_CONCLUSION, f"<!-- slot:conclusion -->\n{content}\n<!-- /slot:conclusion -->"),
                    encoding="utf-8")
                self.assertRefused(reason)

    def test_unknown_and_duplicate_slots(self):
        base = self.rendered()
        self.report.write_text(base + "\n<!-- slot:extra -->\nx\n<!-- /slot:extra -->\n", encoding="utf-8")
        self.assertRefused("extra")
        self.report.write_text(base + "\n" + EMPTY_CONCLUSION + "\n", encoding="utf-8")
        self.assertRefused("slot conclusion appears more than once")

    def test_edit_outside_slots_refused_with_line(self):
        self.report.write_text(self.rendered().replace("| AC-1 | Save stores the record |",
                                                       "| AC-1 | Save stores everything |"), encoding="utf-8")
        code, payload = self.cli("check")
        self.assertEqual(code, 2, payload)
        self.assertTrue(any(re.search(r"line \d+", error) for error in payload["errors"]), payload["errors"])

    def test_stale_verdict_refused(self):
        self.rendered()
        ledger_path = self.run_dir / "qa-ledger.json"
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        ledger["residual_state"] = [{"entity": "record", "ref": "r-1", "reason": "edited after the verdict"}]
        ledger_path.write_text(json.dumps(ledger), encoding="utf-8")
        code, payload = self.cli("render")
        self.assertEqual(code, 2, payload)
        self.assertTrue(any("stale" in error for error in payload["errors"]), payload["errors"])

    def test_missing_acceptance_exit_3(self):
        (self.run_dir / "acceptance.yml").unlink()
        self.assertEqual(self.cli("render")[0], 3)


class EnvRecipeRowTests(_RunCase):
    """provider auto: report §7 shows the pinned recipe hash and the run's one rediscovery with its diff."""

    def test_recipe_rows(self):
        run_path = self.run_dir / "run.json"
        run = json.loads(run_path.read_text(encoding="utf-8"))
        run["environment"] = {"provider": "auto", "rediscover": {
            "at": "2026-11-24T12:00:00Z", "signature": "port_in_use", "old_recipe_sha256": "1" * 64,
            "new_recipe_sha256": "2" * 64, "changed": [{"path": "compose.override", "old": "a", "new": "b"}]}}
        run["env_cache_sha256"] = "2" * 64
        run_path.write_text(json.dumps(run), encoding="utf-8")
        text = self.rendered()
        self.assertIn(f"`{'2' * 64}`", text)
        self.assertIn("rediscovered once (port_in_use). Changed: compose.override: a → b", text)


class PortugueseRenderTests(_RunCase):
    language = "pt-BR"

    def test_labels_and_guard_in_profile_language(self):
        text = self.rendered()
        self.assertIn("## 1. Resumo", text)
        guard = GuardWords.for_tag("pt-BR", VERDICTS)
        self.assertEqual(report_conflicts(text, guard), [])
        self.assertNotEqual(report_conflicts(text + "\nHomologado\n", guard), [])


class FailureCardTests(_RunCase):
    """§2 card: everything a developer needs to reproduce, from plan.yml + ledger + env.json."""

    def _inputs_with_failure(self):
        inputs, labels = load_report_inputs(self.run_dir, self.profile, self.root)
        ledger, plan = clone(inputs.ledger), clone(inputs.plan)
        scenario = ledger["scenarios"][0]
        scenario.update(status="fail", triage="PRODUCT")
        scenario["history"][-1].update(outcome="fail", failure="expected 3 rows, got 2",
                                       spec="cypress/e2e/save.cy.ts", health="ok")
        plan["scenarios"][0].update(entry="Records screen", steps=["open form", "save"], expect="record listed")
        env = {"data": [{"entity": "record", "ref": "qa-42-r1", "scenarios": ["S-1"]},
                        {"entity": "user", "ref": "qa-42-u9", "scenarios": ["S-2"]}]}
        return dataclasses.replace(inputs, ledger=ledger, plan=plan, env=env, runner="cypress"), labels

    def test_card_fields(self):
        inputs, labels = self._inputs_with_failure()
        text = render(inputs, labels, {"card-note:S-1": "Seen only after the second save."})
        section = text[text.index("## 2."):text.index("## 3.")]
        for expected in ("<details open>", "Records screen", "1. open form · 2. save", "record listed",
                         "`expected 3 rows, got 2`", "cypress/e2e/save.cy.ts", "`qa-42-r1`",
                         "<!-- slot:card-note:S-1 -->\nSeen only after the second save.\n<!-- /slot:card-note:S-1 -->"):
            self.assertIn(expected, section)
        self.assertNotIn("qa-42-u9", section)


class I18nTableTests(unittest.TestCase):
    def setUp(self):
        self.table = json.loads(I18N.read_text(encoding="utf-8"))

    def test_bundled_languages(self):
        self.assertEqual(languages(), ("en", "pt-BR"))

    def test_every_key_in_every_language_with_same_placeholders(self):
        for key, values in self.table["labels"].items():
            with self.subTest(key=key):
                self.assertEqual(sorted(values), sorted(self.table["languages"]))
                self.assertTrue(all(isinstance(value, str) and value for value in values.values()))
                self.assertEqual(len({frozenset(placeholders(value)) for value in values.values()}), 1, values)

    def test_every_schema_enum_labelled(self):
        for prefix, (schema_file, path) in ENUM_LABELS.items():
            for raw in _enum(schema_file, path):
                if raw is None:
                    continue
                with self.subTest(prefix=prefix, value=raw):
                    self.assertTrue(Labels("en").has(f"{prefix}_{raw}"))

    def test_verdict_labels(self):
        self.assertEqual(Labels("pt-BR").verdict_labels(VERDICTS), {
            "homologated": "Homologado", "with_reservations": "Homologado com ressalvas",
            "not_homologated": "Não homologado", "blocked": "Bloqueado"})

    def test_language_resolution(self):
        self.assertEqual(resolve_language("pt-br"), "pt-BR")
        self.assertEqual(resolve_language("en-GB"), "en")
        self.assertIsNone(resolve_language("es"))
        self.assertEqual(Labels.for_tag("es").language, "en")

    def test_numbers_follow_language(self):
        self.assertEqual(Labels("pt-BR").number(8.5), "8,5")
        self.assertEqual(Labels("en").number(8.5), "8.5")

    def test_guard_words_case(self):
        guard = GuardWords.for_tag("pt-BR", VERDICTS)
        self.assertIn("Homologado com ressalvas", guard.labels)
        self.assertIn("Homologated", guard.labels)


class DocSyncTests(unittest.TestCase):
    def test_reference_names_commands_and_slots(self):
        text = (SKILL / "references" / "report-rendering.md").read_text(encoding="utf-8")
        for needle in ("qa_report.py render", "qa_report.py check", "`conclusion`", "`card-note:S-<n>`",
                       f"≤ {SLOT_MAX_CHARS} characters", "--cleanup-plan"):
            self.assertIn(needle, text)


if __name__ == "__main__":
    unittest.main()
