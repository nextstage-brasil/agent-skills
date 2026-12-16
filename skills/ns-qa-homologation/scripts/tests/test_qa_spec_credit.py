#!/usr/bin/env python3
"""Tests for the 0.13.0 spec credit rule: test titles carry bare @S-n / @AC-n (never an issue number) and a JUnit case
credits a runner scenario only from a spec file the scenario declares (plan/ledger `specs`), by its @S-n tag or by an
exact title listed in that file's `cases`. Runs created by 0.9.0-0.12.x keep issue-scoped tags, older runs bare tags.
Stdlib only.

Every rejection asserts its specific reason.
"""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from qa_fixtures import (
    ACCEPTANCE_YML,
    PLAN_YML,
    V09_SPEC,
    base_run,
    round_manifest,
    run_gate,
    run_junit_to_ledger,
    sha256_bytes,
    v13_ledger,
    write_json,
    write_ledger,
    write_manifest,
    write_plan_run,
)
from qa_automation_rules import select_scenarios  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_cites import Proofs, decision_problems  # noqa: E402
from qa_i18n import Labels  # noqa: E402
from qa_junit_rules import BARE, DECLARED, SCOPED, TagScope, map_cases, parse_reports  # noqa: E402
from qa_ledger_rules import check_ledger  # noqa: E402
from qa_report_facts import ReportFacts  # noqa: E402
from qa_report_rounds import rerun_tag  # noqa: E402
from qa_report_sections import _rerun  # noqa: E402
from qa_scaffold import ledger_skeleton  # noqa: E402
from qa_schema_lite import load_schema  # noqa: E402

DECLARED_SCOPE = TagScope(iid="42", mode=DECLARED)
TEMPLATES = Path(__file__).resolve().parents[2] / "templates"
OTHER_SPEC = "cypress/e2e/reports.cy.ts"
REUSED_TITLE = "invoice is saved @S-3 @AC-5"


def _scenarios(specs: list[dict] | None = None) -> list[dict]:
    first = {"id": "S-1", "lane": "runner", "covers": ["AC-1"]}
    if specs is not None:
        first["specs"] = specs
    return [first, {"id": "S-2", "lane": "runner", "covers": ["AC-2"], "specs": [{"path": OTHER_SPEC}]},
            {"id": "S-3", "lane": "browser", "covers": ["AC-1"]}]


def _report(title: str, spec: str | None = V09_SPEC, on_case: bool = False) -> bytes:
    file_attr = f' file="{spec}"' if spec else ""
    suite, case = ("", file_attr) if on_case else (file_attr, "")
    return f'<testsuite name="s"{suite}><testcase name="{title}"{case}/></testsuite>'.encode()


def _map(title: str, spec: str | None = V09_SPEC, specs: list[dict] | None = None, scope: TagScope = DECLARED_SCOPE,
         on_case: bool = False):
    cases = parse_reports([("results/r/a.xml", _report(title, spec, on_case))], scope)
    declared = [{"path": V09_SPEC}] if specs is None else specs
    mapped, unmapped = map_cases(cases, _scenarios(declared), scope)
    return mapped, [item["reason"] for item in unmapped]


class _Reasons(unittest.TestCase):
    def assertReason(self, errors: list[str], expected: str):
        self.assertTrue(any(expected in error for error in errors), f"{expected!r} not in {errors}")


class ModeTests(_Reasons):
    def test_mode_follows_run_version(self):
        def since_of(created: str):
            return lambda version: tuple(map(int, created.split("."))) >= tuple(map(int, version.split(".")))

        for created, mode in (("0.13.0", DECLARED), ("0.14.2", DECLARED), ("0.12.0", SCOPED), ("0.9.0", SCOPED),
                              ("0.8.0", BARE)):
            with self.subTest(created=created):
                scope = TagScope.for_run("group/app#42", since_of(created))
                self.assertEqual((scope.mode, scope.iid), (mode, "42"))
        self.assertEqual(DECLARED_SCOPE.tag("S-1"), "@S-1")


class DeclaredMappingTests(_Reasons):
    def test_declared_file_and_bare_tag_credit(self):
        mapped, reasons = _map("saves @S-1 @AC-1")
        self.assertEqual((list(mapped), reasons), (["S-1"], []))
        mapped, _ = _map("saves @S-1 @AC-1", on_case=True)
        self.assertEqual(list(mapped), ["S-1"])

    def test_same_bare_tag_in_undeclared_file_never_credits(self):
        mapped, reasons = _map("exports report @S-1 @AC-1", spec="cypress/e2e/legacy.cy.ts")
        self.assertEqual(mapped, {})
        self.assertReason(reasons, "cypress/e2e/legacy.cy.ts is not a spec S-1 declares (plan specs): hint only")

    def test_listed_title_with_other_tag_numbers_credits(self):
        mapped, reasons = _map(REUSED_TITLE, specs=[{"path": V09_SPEC, "cases": [REUSED_TITLE]}])
        self.assertEqual(list(mapped), ["S-1"])
        self.assertEqual(reasons, ["S-3 is lane browser"])  # the reused title's own tags stay hints
        mapped, reasons = _map(REUSED_TITLE + " (edited)", specs=[{"path": V09_SPEC, "cases": [REUSED_TITLE]}])
        self.assertEqual(mapped, {})

    def test_listed_title_counts_only_under_its_own_file(self):
        specs = [{"path": V09_SPEC}, {"path": "cypress/e2e/b.cy.ts", "cases": ["untagged title"]}]
        mapped, reasons = _map("untagged title", specs=specs)
        self.assertEqual(mapped, {})
        self.assertReason(reasons, "no @S-n tag and title not listed in a declared spec's cases")

    def test_issue_prefixed_tag_is_a_hint(self):
        mapped, reasons = _map("saves @42:S-1 @42:AC-1")
        self.assertEqual(mapped, {})
        self.assertReason(reasons, "@42:AC-1, @42:S-1 carry an issue number")
        mapped, reasons = _map("saves @S-1 @AC-1 @42:S-1")
        self.assertEqual(list(mapped), ["S-1"])
        self.assertReason(reasons, "@42:S-1 carry an issue number")

    def test_unknown_spec_file_never_credits(self):
        mapped, reasons = _map("saves @S-1 @AC-1", spec=None)
        self.assertEqual(mapped, {})
        self.assertReason(reasons, "spec file unknown (no `file` attribute on the test case or its suite): never "
                                   "credited to S-1")

    def test_criteria_tag_alone_never_credits(self):
        mapped, reasons = _map("saves @AC-1")
        self.assertEqual(mapped, {})
        self.assertReason(reasons, "@AC-1 without @S-n")

    def test_lane_ledger_and_covers_still_apply(self):
        self.assertReason(_map("x @S-9", specs=[{"path": V09_SPEC}])[1], "@S-9 not in ledger")
        self.assertReason(_map("x @S-3")[1], "S-3 is lane browser")
        self.assertReason(_map("x @S-1 @AC-2")[1], "@AC-2 not covered by S-1")

    def test_scenario_without_specs_never_credits(self):
        cases = parse_reports([("results/r/a.xml", _report("saves @S-1 @AC-1"))], DECLARED_SCOPE)
        mapped, unmapped = map_cases(cases, _scenarios(None), DECLARED_SCOPE)
        self.assertEqual(mapped, {})
        self.assertReason([item["reason"] for item in unmapped], "is not a spec S-1 declares")


class OlderRunTests(_Reasons):
    def test_scoped_and_bare_runs_ignore_declared_files(self):
        scoped = TagScope(iid="42", mode=SCOPED)
        self.assertEqual(list(_map("x @42:S-1 @42:AC-1", spec=OTHER_SPEC, scope=scoped)[0]), ["S-1"])
        self.assertEqual(_map("x @S-1 @AC-1", scope=scoped)[0], {})
        bare = TagScope(iid="42", mode=BARE)
        self.assertEqual(list(_map("x @S-1 @AC-1", spec=None, scope=bare)[0]), ["S-1"])
        self.assertEqual(list(_map("x @AC-1", spec=OTHER_SPEC, scope=bare)[0]), ["S-1"])


class CiteTests(_Reasons):
    def _problems(self, title: str, specs: list[dict]) -> list[str]:
        scenario = {"id": "S-1", "lane": "runner", "covers": ["AC-1"], "specs": specs,
                    "evidence": [{"kind": "junit", "path": "results/r/a.xml"}], "history": []}
        cases = parse_reports([("results/r/a.xml", _report(title))], DECLARED_SCOPE)
        per_scenario = map_cases(cases, [scenario], DECLARED_SCOPE)[0]
        proofs = Proofs(cases_of=lambda _ref: per_scenario, tag=DECLARED_SCOPE.tag)
        decision = {"scenario": "S-1", "ac": "AC-1", "adherent": True,
                    "cites": [{"kind": "junit_case", "ref": "results/r/a.xml"}]}
        return decision_problems(decision, scenario, proofs)

    def test_junit_case_from_declared_spec(self):
        self.assertEqual(self._problems("saves @S-1 @AC-1", [{"path": V09_SPEC}]), [])
        self.assertEqual(self._problems(REUSED_TITLE, [{"path": V09_SPEC, "cases": [REUSED_TITLE]}]), [])
        self.assertReason(self._problems("saves @S-1 @AC-1", [{"path": OTHER_SPEC}]),
                          "no test case of a spec S-1 declares tagged @S-1 @AC-1 or listed in its cases")


class SelectionTests(unittest.TestCase):
    def _reason(self, scenario: dict) -> str | None:
        plan = {"scenarios": [{"id": "S-1", "lane": "runner", "automate": True, **scenario}]}
        selection = select_scenarios(plan, {"scenarios": [{"id": "S-1", "status": "pass"}]}, False)
        return selection.excluded[0]["reason"] if selection.excluded else None

    def test_existing_reused_only_when_declared(self):
        hit = [f"{OTHER_SPEC} (@AC-1)"]
        self.assertIsNone(self._reason({"existing": hit, "specs": [{"path": V09_SPEC}]}))
        self.assertEqual(self._reason({"existing": hit, "specs": [{"path": OTHER_SPEC}]}),
                         "existing runner coverage reused")
        self.assertEqual(self._reason({"existing": hit}), "existing runner coverage reused")  # plan before 0.13.0


class RerunTagTests(unittest.TestCase):
    def test_bare_tag_or_whole_spec(self):
        labels = Labels("en")
        view = SimpleNamespace(inputs=SimpleNamespace(run={**base_run(), "skill_version": "0.13.0"},
                                                      facts=ReportFacts()), labels=labels, label=labels.value)
        self.assertEqual(rerun_tag(view, {"id": "S-1", "specs": [{"path": V09_SPEC}]}, V09_SPEC), "@S-1")
        listed = {"id": "S-1", "specs": [{"path": V09_SPEC, "cases": [REUSED_TITLE]}]}
        self.assertIsNone(rerun_tag(view, listed, V09_SPEC))
        view.inputs.runner = "cypress"
        history = [{"outcome": "fail", "spec": V09_SPEC}]
        self.assertIn(f"npx cypress run --spec {V09_SPEC} --env grepTags=@S-1",
                      _rerun(view, {"id": "S-1", "lane": "runner", "history": history, "specs": [{"path": V09_SPEC}]}))
        whole = _rerun(view, {**listed, "lane": "runner", "history": history})
        self.assertIn(f"npx cypress run --spec {V09_SPEC}", whole)
        self.assertNotIn("grepTags", whole)


class PlanTests(_Reasons):
    def _check(self, plan: str, version: str | None = "0.13.0") -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = write_plan_run(Path(tmp), ACCEPTANCE_YML, plan)
            if version:
                write_json(run_dir / "run.json", {"skill_version": version})
            return run_gate(["--check-plan", str(run_dir)])

    @staticmethod
    def _declared(plan: str = PLAN_YML, s1: str = f"[{{ path: {V09_SPEC} }}]") -> str:
        specs = {"S-1": s1, "S-2": f"[{{ path: {V09_SPEC} }}]", "S-3": "[{ path: tests-e2e/list.spec.ts }]"}
        for sid, value in specs.items():
            plan = plan.replace(f"  - id: {sid}\n", f"  - id: {sid}\n    specs: {value}\n")
        return plan

    def test_runner_scenarios_declare_specs_in_new_runs(self):
        code, payload = self._check(PLAN_YML)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "plan.scenarios.S-1: runner scenario S-1 declares no specs")
        self.assertNotIn("S-4 declares no specs", json.dumps(payload["errors"]))
        code, payload = self._check(self._declared(), version=None)
        self.assertEqual(code, 0, payload)  # entry/steps/expect only required for 0.7.0+, specs for 0.13.0+
        code, payload = self._check(PLAN_YML, version="0.12.0")
        self.assertNotIn("declares no specs", json.dumps(payload["errors"]))

    def test_declared_specs_shape(self):
        listed = f'[{{ path: {V09_SPEC}, cases: ["{REUSED_TITLE}"] }}]'
        cases = {
            "[{ path: ../save.cy.ts }]": "does not match",
            "[{ path: /abs/save.cy.ts }]": "does not match",
            "[{ path: cypress/./save.cy.ts }]": "must be relative to the E2E root",
            f"[{{ path: {V09_SPEC} }}, {{ path: {V09_SPEC} }}]": f"spec {V09_SPEC} declared twice",
        }
        for value, reason in cases.items():
            with self.subTest(value=value):
                code, payload = self._check(self._declared(s1=value), version=None)
                self.assertEqual(code, 2, payload)
                self.assertReason(payload["errors"], reason)
        browser = self._declared().replace("  - id: S-4\n", f"  - id: S-4\n    specs: [{{ path: {V09_SPEC} }}]\n")
        self.assertReason(self._check(browser, version=None)[1]["errors"], "S-4: specs on a browser scenario")
        self.assertEqual(self._check(self._declared(s1=listed), version=None)[0], 0)


class LedgerPlanMatchTests(_Reasons):
    def test_specs_added_after_the_plan_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            ledger = v13_ledger(run_dir)
            plan = {"plan_version": 1, "areas": [], "waivers": [], "scenarios": [
                {key: copy.deepcopy(item[key]) for key in ("id", "covers", "type", "lane", "specs") if key in item}
                for item in ledger["scenarios"]]}
            ledger["scenarios"][0]["specs"].append({"path": OTHER_SPEC})
            report = check_ledger(ledger, run_dir, load_schema(TEMPLATES / "qa-ledger.schema.json"), plan)
            self.assertReason(report.errors, "/scenarios/S-1: specs")
            self.assertReason(report.errors, "but plan.yml says")


class SkeletonTests(unittest.TestCase):
    def test_skeleton_copies_specs(self):
        env = {"commit": "a" * 40, "health": "ok", "urls": [{"name": "app", "url": "http://localhost:8080"}]}
        run = {**base_run(), "mr": None}
        plan = {"scenarios": [{"id": "S-1", "covers": ["AC-1"], "type": "positive", "lane": "runner",
                               "specs": [{"path": V09_SPEC, "cases": [REUSED_TITLE]}]},
                              {"id": "S-2", "covers": ["AC-1"], "type": "positive", "lane": "runner"}]}
        acceptance = {"criteria": [{"id": "AC-1", "text": "t", "source": "issue", "criticality": "low"}]}
        ledger = ledger_skeleton(run, env, acceptance, plan, "app", None)
        self.assertEqual(ledger["scenarios"][0]["specs"], [{"path": V09_SPEC, "cases": [REUSED_TITLE]}])
        self.assertNotIn("specs", ledger["scenarios"][1])


class MergeTests(_Reasons):
    """junit_to_ledger.py on a 0.13.0 run whose S-1 has not run yet."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name)
        ledger = v13_ledger(self.run_dir)
        first = ledger["scenarios"][0]
        first.update(status="not_run", not_run_reason="pending execution", attempts=0, history=[],
                     evidence=[first["evidence"][1]])
        for key in ("e2e_commit", "adherence"):
            ledger.pop(key)
        shutil.rmtree(self.run_dir / "results" / "run-1")
        shutil.rmtree(self.run_dir / "runner")
        self.path = write_ledger(self.run_dir, ledger)

    def tearDown(self):
        self._tmp.cleanup()

    def merge(self, title: str, spec: str | None) -> tuple[int, dict]:
        folder = self.run_dir / "results" / "run-2"
        folder.mkdir(parents=True)
        (folder / "junit-a.xml").write_bytes(_report(title, spec))
        write_manifest(self.run_dir, round_manifest("results/run-2/", [{"path": V09_SPEC,
                                                                        "sha256": sha256_bytes(b"spec")}]))
        return run_junit_to_ledger(["--ledger", str(self.path), "--junit", "results/run-2/"])

    def test_declared_spec_credits(self):
        code, payload = self.merge("saves @S-1 @AC-1", V09_SPEC)
        self.assertEqual(code, 0, payload)
        self.assertEqual([item["id"] for item in payload["scenarios"]], ["S-1"])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["scenarios"][0]["history"][0]["spec"],
                         V09_SPEC)

    def test_undeclared_or_unknown_spec_or_issue_tag_records_nothing(self):
        for title, spec, reason in (("x @S-1 @AC-1", OTHER_SPEC, f"{OTHER_SPEC} is not a spec S-1 declares"),
                                    ("x @S-1 @AC-1", None, "spec file unknown"),
                                    ("x @42:S-1 @42:AC-1", V09_SPEC, "carry an issue number")):
            with self.subTest(reason=reason):
                shutil.rmtree(self.run_dir / "results" / "run-2", ignore_errors=True)
                code, payload = self.merge(title, spec)
                self.assertEqual(code, 2, payload)
                self.assertReason(payload["errors"], "no test case recorded a run for a runner scenario")
                self.assertReason(payload["errors"], reason)


if __name__ == "__main__":
    unittest.main()
