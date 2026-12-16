#!/usr/bin/env python3
"""Tests for the 0.9.0 execution guards: issue-scoped tags, report rounds, round merge (junit_to_ledger.py),
cross-check + PRODUCT lock (triage), assertion records (qa_evidence.py), resume (--check-resume), L3 branch
pattern, report pieces. Stdlib only.

Every rejection asserts its specific reason.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from qa_fixtures import (
    V09_E2E_COMMIT,
    V09_SPEC,
    assertion_record,
    base_run,
    clone,
    filled_profile_text,
    round_manifest,
    run_attempt,
    run_evidence,
    run_gate,
    run_junit_to_ledger,
    sha256_bytes,
    v09_ledger,
    write_json,
    write_ledger,
    write_manifest,
    write_repo_with_profile,
)
from qa_confirm_rules import cross_check  # noqa: E402
from qa_i18n import Labels  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_junit_rules import BARE, SCOPED, TagScope, map_cases, parse_reports  # noqa: E402
from qa_junit_sets import ReportSet, check_listed, copies, source_from_args  # noqa: E402
from qa_report_facts import IssueLines, ReportFacts  # noqa: E402
from qa_report_rounds import commit_rows, cross_check_value, fix_diff_blocks, got_value, issue_scope_lines  # noqa: E402
from qa_report_rounds import rerun_tag, rounds_block  # noqa: E402
from qa_resume import DONE, RESUME, SUPERSEDED, decide  # noqa: E402
from qa_triage_rules import TriageError, replay  # noqa: E402

SCENARIOS = [{"id": "S-1", "lane": "runner", "covers": ["AC-1"]}, {"id": "S-2", "lane": "runner", "covers": ["AC-2"]}]


def _cases(title: str, scope: TagScope):
    raw = f'<testsuite name="s"><testcase name="{title}"/></testsuite>'.encode()
    return map_cases(parse_reports([("results/r/a.xml", raw)], scope), SCENARIOS, scope)


class _Reasons(unittest.TestCase):
    def assertReason(self, errors: list[str], expected: str):
        self.assertTrue(any(expected in error for error in errors), f"{expected!r} not in {errors}")


class TagScopeTests(_Reasons):
    def test_scoped_run_credits_only_own_issue(self):
        scope = TagScope(iid="42", mode=SCOPED)
        mapped, _ = _cases("saves @42:S-1 @42:AC-1", scope)
        self.assertEqual(list(mapped), ["S-1"])
        mapped, unmapped = _cases("saves @S-1 @AC-1", scope)
        self.assertEqual(mapped, {})
        self.assertReason([item["reason"] for item in unmapped], "route hint only, never credit")
        mapped, unmapped = _cases("saves @317:S-1", scope)
        self.assertEqual(mapped, {})
        self.assertReason([item["reason"] for item in unmapped], "317")

    def test_older_run_keeps_bare_tags(self):
        scope = TagScope(iid="42", mode=BARE)
        self.assertEqual(list(_cases("saves @S-1 @AC-1", scope)[0]), ["S-1"])
        self.assertEqual(scope.tag("S-1"), "@S-1")
        self.assertEqual(TagScope(iid="42", mode=SCOPED).tag("S-1"), "@42:S-1")


class ReportSetTests(_Reasons):
    def test_files_of_one_round_only(self):
        self.assertEqual(source_from_args(["results/r/a.xml", "results/r/b.xml"], "results"),
                         ("results/r/", ("results/r/a.xml", "results/r/b.xml")))
        with self.assertRaisesRegex(Exception, "one round folder"):
            source_from_args(["results/r/a.xml", "results/s/b.xml"], "results")
        with self.assertRaisesRegex(Exception, "merged whole"):
            check_listed(ReportSet("results/r/", ("results/r/a.xml", "results/r/b.xml")), ("results/r/a.xml",))

    def test_copies_detected(self):
        self.assertReason(copies({"results/r/b.xml": "x"}, {"results/q/a.xml": "x"}),
                          "results/r/b.xml has the same content as results/q/a.xml")
        self.assertEqual(copies({"results/r/b.xml": "y"}, {"results/q/a.xml": "x"}), [])


class _MergeCase(_Reasons):
    """0.9.0 run whose S-1 has not run yet: rounds are merged with junit_to_ledger.py."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.run_dir = Path(self._tmp.name)
        ledger = v09_ledger(self.run_dir)
        ledger["scenarios"][0].update(status="not_run", not_run_reason="pending execution", attempts=0, history=[],
                                      evidence=[ledger["scenarios"][0]["evidence"][1]])
        ledger.pop("e2e_commit")
        ledger.pop("adherence")
        shutil.rmtree(self.run_dir / "results" / "run-1")
        shutil.rmtree(self.run_dir / "runner")
        self.path = write_ledger(self.run_dir, ledger)

    def tearDown(self):
        self._tmp.cleanup()

    def round(self, name: str, outcome: str, spec_text: str, base_url: str = "http://localhost:8080",
              manifest: bool = True, title: str = "saves @42:S-1 @42:AC-1") -> str:
        folder = self.run_dir / "results" / name
        folder.mkdir(parents=True)
        body = '<failure message="expected 10 to equal 12"/>' if outcome == "fail" else ""
        (folder / "junit-a.xml").write_text(
            f'<testsuite name="s" timestamp="{name}"><testcase name="{title}">{body}</testcase></testsuite>',
            encoding="utf-8")
        source = f"results/{name}/"
        if manifest:
            write_manifest(self.run_dir, round_manifest(source, [{"path": V09_SPEC,
                                                                  "sha256": sha256_bytes(spec_text.encode())}],
                                                        base_url=base_url))
            snapshot = self.run_dir / "raw" / "specs" / f"results-{name}" / V09_SPEC
            snapshot.parent.mkdir(parents=True, exist_ok=True)
            snapshot.write_text(spec_text, encoding="utf-8")
        return source

    def merge(self, *args: str) -> tuple[int, dict]:
        return run_junit_to_ledger(["--ledger", str(self.path), *args])

    def ledger(self) -> dict:
        return json.loads(self.path.read_text(encoding="utf-8"))

    def edit_last(self, **fields) -> None:
        ledger = self.ledger()
        ledger["scenarios"][0]["history"][-1].update(fields)
        write_ledger(self.run_dir, ledger)


class MergeTests(_MergeCase):
    def test_round_binds_target_spec_and_commit(self):
        source = self.round("run-1", "pass", "spec v1\n")
        code, payload = self.merge("--junit", source)
        self.assertEqual(code, 0, payload)
        attempt = self.ledger()["scenarios"][0]["history"][0]
        self.assertEqual((attempt["source"], attempt["target_url"]), (source, "http://localhost:8080"))
        self.assertEqual(self.ledger()["e2e_commit"], V09_E2E_COMMIT)

    def test_refusals(self):
        self.assertReason(self.merge("--junit", self.round("run-1", "pass", "s", manifest=False))[1]["errors"],
                          "no Q6 round manifest runner/results-run-1.json")
        self.assertReason(self.merge("--junit", self.round("run-2", "pass", "s", base_url="http://other:1"))[1]["errors"],
                          "the runner targeted http://other:1, but the run environment is http://localhost:8080")
        source = self.round("run-3", "pass", "s")
        self.assertReason(self.merge("--junit", f"{source}junit-a.xml")[1]["errors"],
                          "or the round folder results/<name>/")

    def test_copied_report_refused(self):
        first = self.round("run-1", "fail", "spec v1\n")
        self.assertEqual(self.merge("--junit", first)[0], 0)
        copy = self.round("run-2", "pass", "spec v1\n")
        (self.run_dir / copy / "junit-a.xml").write_bytes((self.run_dir / first / "junit-a.xml").read_bytes())
        self.edit_last(health="ok", suggested_class="TEST")
        code, payload = self.merge("--junit", copy, "--change", "S-1=spec_fix")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "a copied report is never a new round")

    def test_spec_fix_needs_changed_spec_and_keeps_diff(self):
        self.assertEqual(self.merge("--junit", self.round("run-1", "fail", "cy.get('#a')\n"))[0], 0)
        self.edit_last(health="ok", suggested_class="TEST")
        same = self.round("run-2", "pass", "cy.get('#a')\n")
        self.assertReason(self.merge("--junit", same, "--change", "S-1=spec_fix")[1]["errors"],
                          "--change spec_fix but its spec files are unchanged")
        fixed = self.round("run-3", "pass", "cy.get('[data-testid=a]')\n")
        self.assertReason(self.merge("--junit", fixed)[1]["errors"], "spec files changed since results/run-1/")
        code, payload = self.merge("--junit", fixed, "--change", "S-1=spec_fix")
        self.assertEqual(code, 0, payload)
        diff = self.ledger()["scenarios"][0]["history"][-1]["fix_diff"]
        self.assertEqual((diff["path"], diff["added"], diff["removed"]), ("raw/spec-fix/S-1-2.diff", 1, 1))
        self.assertIn("+cy.get('[data-testid=a]')", (self.run_dir / diff["path"]).read_text(encoding="utf-8"))
        self.assertEqual(run_gate(["--check-ledger", str(self.path)])[0], 0)


class TriageTests(_Reasons):
    def product(self, **fields) -> dict:
        attempt = run_attempt("fail", health="ok", suggested_class="PRODUCT", source="results/x/")
        attempt.update(fields)
        return attempt

    def test_cross_check_outcomes(self):
        first = self.product()
        self.assertEqual(replay([first, self.product(cross_check="confirmed")], 0).status, "fail")
        self.assertEqual(replay([first, self.product(cross_check="no_tool")], 0).status, "fail")
        decision = replay([first, self.product(cross_check="not_reproduced")], 0)
        self.assertEqual((decision.action, decision.triage), ("fix_spec", "TEST"))
        self.assertEqual(replay([first, self.product(cross_check="inconclusive")], 0).action, "stall")
        with self.assertRaisesRegex(TriageError, "belongs on the run that confirms"):
            replay([self.product(cross_check="confirmed")], 0)

    def test_product_lock_in_strict_runs(self):
        history = [self.product(), run_attempt("fail", health="ok", suggested_class="TEST", source="results/y/")]
        self.assertEqual(replay(history, 0).action, "fix_spec")
        self.assertEqual(replay(history, 0, strict=True).action, "stall")
        history[1]["signals"] = ["spec_error"]
        history[1]["suggested_class"] = None
        self.assertEqual(replay(history, 0, strict=True).action, "fix_spec")


class CrossCheckGateTests(_Reasons):
    """Confirmed runner defect on a critical/high AC: browser cross-check confirmed (record match false) or no_tool."""

    def ctx(self, run_dir: Path, criticality: str, strict: bool = True, **last) -> SimpleNamespace:
        attempt = run_attempt("fail", health="ok", suggested_class="PRODUCT", source="results/x/")
        attempt.update(last)
        scenario = {"id": "S-1", "lane": "runner", "status": "fail", "triage": "PRODUCT", "covers": ["AC-1"],
                    "history": [attempt], "evidence": []}
        ledger = {"criteria": [{"id": "AC-1", "criticality": criticality}]}
        return SimpleNamespace(strict=strict, ledger=ledger, scenarios=[scenario], run_dir=run_dir)

    def test_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            self.assertReason(cross_check(self.ctx(run_dir, "critical")), "needs cross_check confirmed")
            self.assertEqual(cross_check(self.ctx(run_dir, "medium")), [])
            self.assertEqual(cross_check(self.ctx(run_dir, "critical", strict=False)), [])
            self.assertEqual(cross_check(self.ctx(run_dir, "high", cross_check="no_tool")), [])
            ctx = self.ctx(run_dir, "high", cross_check="confirmed")
            self.assertReason(cross_check(ctx), "needs an assertion record with match false")
            (run_dir / "evidence").mkdir()
            (run_dir / "evidence" / "S-1-01-a.json").write_text(json.dumps(assertion_record(False)), encoding="utf-8")
            ctx.scenarios[0]["evidence"].append({"kind": "assertion", "path": "evidence/S-1-01-a.json"})
            self.assertEqual(cross_check(ctx), [])


class AssertionEvidenceTests(_Reasons):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.profile = write_repo_with_profile(self.root, filled_profile_text({}))
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def add(self, record: object) -> tuple[int, dict]:
        source = self.root / "check.json"
        source.write_text(json.dumps(record), encoding="utf-8")
        return run_evidence(["add", "--run-dir", str(self.run_dir), "--profile", str(self.profile), "--scenario",
                             "S-2", "--kind", "assertion", "--file", str(source), "--label", "error check"],
                            cwd=self.root)

    def test_record_stored_redacted(self):
        code, payload = self.add(assertion_record(False, observed="mail ana@example.com shown"))
        self.assertEqual(code, 0, payload)
        stored = json.loads((self.run_dir / payload["path"]).read_text(encoding="utf-8"))
        self.assertNotIn("ana@example.com", stored["observed"])
        self.assertTrue(payload["path"].endswith(".json"))

    def test_bad_records_refused(self):
        record = assertion_record(True)
        record["source"] = "ocr"
        self.assertReason(self.add(record)[1]["errors"], "source must be one of a11y_snapshot")
        record = assertion_record(True)
        record["match"] = "yes"
        self.assertReason(self.add(record)[1]["errors"], "match must be true or false")


class ResumeTests(_Reasons):
    def v09_run(self, **fields) -> dict:
        run = clone(base_run())
        run.update(skill_version="0.9.0", mr={"ref": "group/app!9", "head_sha": "abc1234def"})
        run.update(fields)
        return run

    def test_decisions(self):
        self.assertEqual(decide(self.v09_run(), "abc1234def").action, RESUME)
        self.assertEqual(decide(self.v09_run(), "abc1234").action, RESUME)
        self.assertEqual(decide(self.v09_run(), "fff0000").action, SUPERSEDED)
        self.assertEqual(decide(self.v09_run(), "none").action, SUPERSEDED)
        self.assertEqual(decide(self.v09_run(mr=None), "abc1234").action, SUPERSEDED)
        self.assertEqual(decide(self.v09_run(mr=None), "none").next_phase, "Q8")
        done = self.v09_run()
        done["phases"].append({"phase": "Q10", "state": "passed", "updated_at": "2026-11-24T14:00:00Z"})
        self.assertEqual(decide(done, "abc1234def").action, DONE)
        older = clone(base_run())
        self.assertEqual(decide(older, "fff0000").action, RESUME)

    def test_check_resume_marks_superseded(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = write_json(Path(tmp) / "run.json", self.v09_run())
            code, payload = run_gate(["--check-resume", str(path), "--mr-head", "fff0000"])
            self.assertEqual((code, payload["action"]), (0, SUPERSEDED), payload)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["superseded"]["head_sha"], "fff0000")
            code, payload = run_gate(["--check-resume", str(path)])
            self.assertEqual(code, 3, payload)
            self.assertReason(payload["errors"], "needs --mr-head")


class ProfileBranchTests(_Reasons):
    def test_l3_needs_run_id(self):
        with tempfile.TemporaryDirectory() as tmp:
            text = filled_profile_text({"autonomy_level: L1  ": "autonomy_level: L3  ",
                                        '"qa/{iid}-{run_id}"': '"qa/{iid}-{slug}"'})
            profile = write_repo_with_profile(Path(tmp), text)
            code, payload = run_gate(["--check-profile", str(profile), "--repo", tmp])
            self.assertEqual(code, 3, payload)
            self.assertReason(payload["errors"], "branch_pattern must contain {run_id} at L3")


def _view(run: dict, ledger: dict | None = None, verdict: dict | None = None, facts: ReportFacts | None = None):
    labels = Labels("en")
    inputs = SimpleNamespace(run=run, ledger=ledger, verdict=verdict, facts=facts or ReportFacts())
    return SimpleNamespace(inputs=inputs, labels=labels, label=labels.value)


class ReportPieceTests(_Reasons):
    def test_issue_scope_and_commit_rows(self):
        run = base_run()
        self.assertEqual(issue_scope_lines(_view(run)), [])
        view = _view(run, facts=ReportFacts(issue_lines=IssueLines(True, 3, 2, 1)))
        self.assertEqual(issue_scope_lines(view), ["- Criteria from the issue: 2/3 covered (1 excluded with reason)"])
        view = _view(run, facts=ReportFacts(issue_lines=IssueLines(False, 0, 0, 0)))
        self.assertIn("free text", issue_scope_lines(view)[0])
        verdict = {"commit": {"match": "ancestor", "commits_ahead": 2, "retouched_files": ["src/a.py"]}}
        rows = dict(commit_rows(_view(run, ledger={"e2e_commit": "c" * 40}, verdict=verdict)))
        self.assertIn("2 commit(s) deployed on top", rows["row_commit_match"])
        self.assertEqual(rows["row_retouched"], "`src/a.py`")
        self.assertIn("c" * 40, rows["row_e2e_commit"])

    def test_card_pieces(self):
        record = assertion_record(False, observed="no error shown")
        facts = ReportFacts(assertions={"evidence/S-2-02-a.json": record},
                            fix_diffs={"raw/spec-fix/S-2-2.diff": "-old\n+new token=abcdefghijklmnop1234\n"})
        scenario = {"id": "S-2", "lane": "browser", "evidence": [{"kind": "assertion", "path": "evidence/S-2-02-a.json"}],
                    "history": [run_attempt("fail"), {**run_attempt("fail", change="spec_fix"),
                                                      "fix_diff": {"path": "raw/spec-fix/S-2-2.diff", "sha256": "0" * 64,
                                                                   "added": 1, "removed": 1}}]}
        scenario["history"][0]["failure"] = "runner said"
        view = _view(base_run(), facts=facts)
        self.assertEqual(got_value(view, scenario), "`no error shown` (a11y_snapshot)")
        scenario["history"][-1]["cross_check"] = "confirmed"
        self.assertIn("confirmed", cross_check_value(view, scenario))
        diff = "\n".join(fix_diff_blocks(view, scenario))
        self.assertIn("Spec fix, run 2 (+1 −1)", diff)
        self.assertIn("```diff", diff)

    def test_rounds_table_and_scoped_rerun_tag(self):
        manifest = round_manifest("results/run-1/", [{"path": V09_SPEC, "sha256": "d" * 64, "reused": True,
                                                       "assertions": "missing"}])
        block = "\n".join(rounds_block(_view(base_run(), facts=ReportFacts(rounds=(manifest,)))))
        self.assertIn("Runner rounds (1)", block)
        self.assertIn(f"without assertion: {V09_SPEC}", block)
        scenario = {"id": "S-1"}
        self.assertEqual(rerun_tag(_view({**base_run(), "skill_version": "0.9.0"}), scenario, V09_SPEC), "@42:S-1")
        self.assertEqual(rerun_tag(_view(base_run()), scenario, V09_SPEC), "@S-1")


if __name__ == "__main__":
    unittest.main()
