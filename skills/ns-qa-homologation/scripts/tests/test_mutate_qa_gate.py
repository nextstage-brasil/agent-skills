#!/usr/bin/env python3
"""Mutation tests: each mutation of a consistent fixture (ledger, run manifest, plan) must flip qa_gate to exit 2."""

from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import (
    ACCEPTANCE_YML,
    PLAN_YML,
    V09_JUNIT,
    V09_RECORD,
    V09_ROUND,
    V09_SPEC,
    assertion_record,
    acceptance_yml_for,
    base_ledger,
    base_run,
    clone,
    run_attempt,
    run_gate,
    sha256_bytes,
    v09_ledger,
    v13_junit,
    v13_ledger,
    write_acceptance_for,
    write_json,
    write_ledger,
    write_plan_run,
)
from qa_yaml_lite import parse  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)


def tamper_evidence_file(ledger: dict, run_dir: Path) -> None:
    (run_dir / ledger["scenarios"][0]["evidence"][1]["path"]).write_bytes(b"tampered")


def delete_evidence_file(ledger: dict, run_dir: Path) -> None:
    (run_dir / ledger["scenarios"][0]["evidence"][0]["path"]).unlink()


def flip_hash_char(ledger: dict, _run_dir: Path) -> None:
    entry = ledger["scenarios"][0]["evidence"][0]
    entry["sha256"] = ("0" if entry["sha256"][0] != "0" else "1") + entry["sha256"][1:]


def drop_covering_scenario(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"] = [item for item in ledger["scenarios"] if "AC-1" not in item["covers"]]


def drop_residual_state(ledger: dict, _run_dir: Path) -> None:
    del ledger["residual_state"]


def orphan_finding(ledger: dict, _run_dir: Path) -> None:
    ledger["findings"][0]["scenario"] = "S-99"


def duplicate_scenario_id(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["id"] = ledger["scenarios"][0]["id"]


def pass_over_alternation(ledger: dict, _run_dir: Path) -> None:
    scenario = ledger["scenarios"][0]
    scenario["history"].insert(0, run_attempt("fail", health="ok", suggested_class="PRODUCT", source="results/run-1.xml"))
    scenario["attempts"] = 2


def product_after_one_run(ledger: dict, _run_dir: Path) -> None:
    scenario = ledger["scenarios"][1]
    scenario["history"] = scenario["history"][:1]
    scenario["attempts"] = 1


def drop_runner_junit(ledger: dict, _run_dir: Path) -> None:
    scenario = ledger["scenarios"][0]
    scenario["evidence"] = [entry for entry in scenario["evidence"] if entry["kind"] != "junit"]


def browser_tool_without_screenshot(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["tool"]["missing"].append("screenshot")


def capture_named_for_other_scenario(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["evidence"][0]["path"] = "evidence/S-1-01-saved.png"


def attempts_drift(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["attempts"] = 5


def env_reset_beyond_counter(ledger: dict, _run_dir: Path) -> None:
    scenario = ledger["scenarios"][0]
    scenario["history"] = [
        run_attempt("fail", health="failed", source="results/run-1.xml"),
        run_attempt("pass", change="env_reset", source="results/run-1.xml"),
    ]
    scenario.update(attempts=2, triage="ENV")


def pass_history_over_failing_junit(ledger: dict, run_dir: Path) -> None:
    data = b'<testsuite><testcase name="save @S-1"><failure>boom</failure></testcase></testsuite>'
    (run_dir / "results" / "run-1.xml").write_bytes(data)
    ledger["scenarios"][0]["evidence"][0]["sha256"] = hashlib.sha256(data).hexdigest()


def same_source_twice(ledger: dict, run_dir: Path) -> None:
    data = b'<testsuite><testcase name="save @S-1"><failure>boom</failure></testcase></testsuite>'
    (run_dir / "results" / "run-1.xml").write_bytes(data)
    scenario = ledger["scenarios"][0]
    scenario["evidence"][0]["sha256"] = hashlib.sha256(data).hexdigest()
    reproduction = run_attempt("fail", health="ok", suggested_class="PRODUCT", source="results/run-1.xml")
    scenario.update(status="fail", triage="PRODUCT", attempts=2, history=[reproduction, dict(reproduction)])
    ledger["findings"].append({"id": "F-2", "scenario": "S-1", "severity": "high", "class": "delivery_defect", "reproduced": 2})


def product_without_runs(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1].update(history=[], attempts=0)


def video_in_browser_lane(ledger: dict, run_dir: Path) -> None:
    (run_dir / "evidence" / "S-2-02-run.mp4").write_bytes(b"video")
    ledger["scenarios"][1]["evidence"].append({"kind": "runner_video", "path": "evidence/S-2-02-run.mp4",
                                               "sha256": sha256_bytes(b"video")})


def network_without_capability(ledger: dict, run_dir: Path) -> None:
    (run_dir / "evidence" / "S-2-02-calls.har").write_bytes(b"{}")
    scenario = ledger["scenarios"][1]
    scenario["tool"]["missing"].append("network")
    scenario["evidence"].append({"kind": "network", "path": "evidence/S-2-02-calls.har", "sha256": sha256_bytes(b"{}")})


LEDGER_MUTATIONS = {
    tamper_evidence_file: "sha256 mismatch for evidence/S-1-01-saved.png",
    delete_evidence_file: "file results/run-1.xml not found",
    flip_hash_char: "sha256 mismatch for results/run-1.xml",
    drop_covering_scenario: "/criteria/AC-1: not covered by any scenario",
    drop_residual_state: "missing required 'residual_state'",
    orphan_finding: "/findings/F-1: references unknown scenario S-99",
    duplicate_scenario_id: "/scenarios: duplicate id S-1",
    pass_over_alternation: "/scenarios/S-1: triage replay not terminal (next action rerun_stability)",
    product_after_one_run: "/scenarios/S-2: triage replay not terminal (next action reproduce)",
    drop_runner_junit: "/scenarios/S-1: lane runner status pass needs junit evidence",
    browser_tool_without_screenshot: "tool playwright-mcp lacks required screenshot",
    capture_named_for_other_scenario: "names S-1, not S-2",
    attempts_drift: "/scenarios/S-2: attempts 5 != history length 2",
    env_reset_beyond_counter: "1 env_reset run(s) in history > environment.resets 0",
    pass_history_over_failing_junit: "outcome pass but results/run-1.xml gives fail for S-1",
    same_source_twice: "source results/run-1.xml backs more than one run (one run per JUnit file)",
    product_without_runs: "/scenarios/S-2: status fail without any run in history",
    video_in_browser_lane: "/scenarios/S-2: lane browser cannot cite runner_video evidence",
    network_without_capability: "/scenarios/S-2: network evidence but tool playwright-mcp lacks network",
}

def untouched_skeleton(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0].update(status="not_run", not_run_reason="pending execution", attempts=0, history=[],
                                  evidence=[])


LEDGER_MUTATIONS[untouched_skeleton] = "/scenarios/S-1: not_run_reason 'pending execution' is the untouched skeleton"


# Rules of runs created by 0.8.0+ (run.json skill_version): acceptance.yml copy, finding class + floor, cites.
def v08_ledger(run_dir: Path) -> dict:
    """base_ledger + what a 0.8.0 run records: failure text on failed runs, adherence citing its proof."""
    ledger = base_ledger(run_dir)
    for attempt in ledger["scenarios"][1]["history"]:
        attempt["failure"] = "error message missing under the field"
    ledger["adherence"] = [
        {"scenario": "S-1", "ac": "AC-1", "adherent": True, "reason": "asserts the stored record",
         "cites": [{"kind": "junit_case", "ref": "results/run-1.xml"}]},
        {"scenario": "S-2", "ac": "AC-2", "adherent": True, "reason": "screenshot shows the missing error",
         "cites": [{"kind": "evidence", "ref": "evidence/S-2-01-error.png"}]},
    ]
    return ledger


def copy_edits_criticality(ledger: dict, _run_dir: Path) -> None:
    ledger["criteria"][1]["criticality"] = "low"


def copy_edits_source(ledger: dict, _run_dir: Path) -> None:
    ledger["criteria"][1]["source"] = "issue"


def free_text_finding_class(ledger: dict, _run_dir: Path) -> None:
    ledger["findings"][0]["class"] = "product_defect"


def product_finding_reclassed(ledger: dict, _run_dir: Path) -> None:
    ledger["findings"][0]["class"] = "environment"


def pre_existing_without_proof(ledger: dict, _run_dir: Path) -> None:
    ledger["findings"][0]["class"] = "pre_existing"


def severity_below_floor(ledger: dict, run_dir: Path) -> None:
    ledger["criteria"][1]["criticality"] = "high"
    write_acceptance_for(run_dir, ledger)


def adherent_without_cites(ledger: dict, _run_dir: Path) -> None:
    del ledger["adherence"][0]["cites"]


def cites_other_scenario_capture(ledger: dict, _run_dir: Path) -> None:
    ledger["adherence"][0]["cites"] = [{"kind": "evidence", "ref": "evidence/S-2-01-error.png"}]


def cites_untagged_testcase(ledger: dict, run_dir: Path) -> None:
    data = b'<testsuite name="records"><testcase name="save stores the record @S-1"/></testsuite>'
    (run_dir / "results" / "run-1.xml").write_bytes(data)
    ledger["scenarios"][0]["evidence"][0]["sha256"] = hashlib.sha256(data).hexdigest()


def cites_spec_never_run(ledger: dict, _run_dir: Path) -> None:
    ledger["adherence"][0]["cites"] = [{"kind": "spec_line", "ref": "cypress/e2e/other.cy.ts:12"}]


V08_LEDGER_MUTATIONS = {
    copy_edits_criticality: "/criteria/AC-2: criticality 'low' but acceptance.yml says 'medium'",
    copy_edits_source: "/criteria/AC-2: source 'issue' but acceptance.yml says 'derived'",
    free_text_finding_class: "/findings/F-1: class product_defect not one of delivery_defect, pre_existing",
    product_finding_reclassed: "/findings/F-1: class environment on S-2 (fail, PRODUCT): a confirmed product defect is",
    pre_existing_without_proof: "/findings/F-1: class pre_existing needs proof",
    severity_below_floor: "/findings/F-1: severity medium below high: a confirmed defect on high AC-2",
    adherent_without_cites: "S-1/AC-1 adherent without cites",
    cites_other_scenario_capture: "evidence evidence/S-2-01-error.png is not a capture of S-1",
    cites_untagged_testcase: "junit_case results/run-1.xml: no test case tagged @S-1 @AC-1",
    cites_spec_never_run: "cypress/e2e/other.cy.ts is not a spec this scenario ran",
}


# Rules of runs created by 0.9.0+: runner rounds, issue-scoped tags (0.9.0-0.12.x), assertion records, cross-check.
def round_cited_as_file(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0]["history"][0]["source"] = V09_JUNIT


def round_without_manifest(_ledger: dict, run_dir: Path) -> None:
    (run_dir / "runner" / "results-run-1.json").unlink()


def other_target_url(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0]["history"][0]["target_url"] = "http://other:8080"


def spec_hash_edited(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0]["history"][0]["spec_sha256"] = "e" * 64


def e2e_commit_moved(ledger: dict, _run_dir: Path) -> None:
    ledger["e2e_commit"] = "f" * 40


def e2e_commit_dropped(ledger: dict, _run_dir: Path) -> None:
    del ledger["e2e_commit"]


def _add_round_file(ledger: dict, run_dir: Path, data: bytes, cite: bool) -> None:
    (run_dir / "results" / "run-1" / "junit-b.xml").write_bytes(data)
    if cite:
        ledger["scenarios"][0]["evidence"].append({"kind": "junit", "path": "results/run-1/junit-b.xml",
                                                   "sha256": sha256_bytes(data)})


def copied_report(ledger: dict, run_dir: Path) -> None:
    _add_round_file(ledger, run_dir, (run_dir / V09_JUNIT).read_bytes() + b"\n<!-- copy -->", cite=True)


def round_file_uncited(ledger: dict, run_dir: Path) -> None:
    _add_round_file(ledger, run_dir, b'<testsuite><testcase name="other @42:S-1"/></testsuite>', cite=False)


def bare_tags_in_scoped_run(ledger: dict, run_dir: Path) -> None:
    data = b'<testsuite name="records"><testcase name="save stores the record @S-1 @AC-1"/></testsuite>'
    (run_dir / V09_JUNIT).write_bytes(data)
    ledger["scenarios"][0]["evidence"][0]["sha256"] = sha256_bytes(data)


def browser_fail_without_record(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["evidence"] = [item for item in ledger["scenarios"][1]["evidence"]
                                          if item["kind"] != "assertion"]


def record_from_missing_capability(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["tool"]["missing"].append("a11y_snapshot")


def record_edited(_ledger: dict, run_dir: Path) -> None:
    (run_dir / V09_RECORD).write_text(json.dumps(assertion_record(True)), encoding="utf-8")


def cites_unmet_assertion(ledger: dict, _run_dir: Path) -> None:
    ledger["adherence"][1]["cites"] = [{"kind": "assertion", "ref": V09_RECORD}]


def cross_check_before_confirmation(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["history"][0]["cross_check"] = "confirmed"


def cross_check_on_pass(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0]["history"][0]["cross_check"] = "confirmed"


def inconclusive_cross_check_recorded_as_fail(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["history"][1]["cross_check"] = "inconclusive"


V09_LEDGER_MUTATIONS = {
    round_cited_as_file: "/scenarios/0/history/0/source: does not match",
    round_without_manifest: "no Q6 round manifest runner/results-run-1.json",
    other_target_url: "target_url 'http://other:8080', round manifest http://localhost:8080",
    spec_hash_edited: "spec_sha256 differs from the spec files in runner/results-run-1.json",
    e2e_commit_moved: f"/e2e_commit: {V09_ROUND} ran on cccccccccccc, ledger says ffffffffffff",
    e2e_commit_dropped: "/e2e_commit: required once a runner round is merged",
    copied_report: "have the same content: a copied report is never a new round",
    round_file_uncited: "results/run-1/junit-b.xml not a junit evidence of this scenario (a round is cited whole)",
    bare_tags_in_scoped_run: f"{V09_ROUND} has no testcase for S-1",
    browser_fail_without_record: "browser lane status fail needs an assertion record with match false",
    record_from_missing_capability: "read from a11y_snapshot but tool playwright-mcp lacks a11y_snapshot",
    record_edited: f"sha256 mismatch for {V09_RECORD}",
    cites_unmet_assertion: f"assertion {V09_RECORD} has match false",
    cross_check_before_confirmation: "cross_check belongs on the run that confirms the defect",
    cross_check_on_pass: "cross_check only on a failed run suggested PRODUCT",
    inconclusive_cross_check_recorded_as_fail: "triage replay not terminal (next action stall)",
}


def publish_with_status_at_l1(run: dict) -> None:
    run["pauses"].append({"at": "2026-11-24T13:00:00Z", "phase": "Q7b", "reason": "below_min_score",
                          "resolved_at": "2026-11-24T13:10:00Z", "answer": "publish_with_status"})


def rename_resource_outside_run(run: dict) -> None:
    run["created_resources"][-1]["id"] = "shared-stack-app-1"


def register_resource_twice(run: dict) -> None:
    run["created_resources"].append(dict(run["created_resources"][0]))


def switch_provider_to_url(run: dict) -> None:
    run["environment"]["provider"] = "url"


def escape_evidence_dir(run: dict) -> None:
    run["created_resources"][0]["id"] = "../" + run["created_resources"][0]["id"]


def inject_shell_into_id(run: dict) -> None:
    run["created_resources"][-1]["id"] += "; rm -rf ~"


def claim_other_run(run: dict) -> None:
    run["created_resources"][-1]["id"] = run["created_resources"][-1]["id"].replace("qa-42-", "qa-142-")


def flip_checkpoint_decision(run: dict) -> None:
    run["checkpoints"][0]["decision"] = "stop"


def checkpoint_without_pause(run: dict) -> None:
    run["pauses"] = []


def answer_outside_reason(run: dict) -> None:
    run["pauses"][0]["answer"] = "approve"


def unpinned_delivery(run: dict) -> None:
    run["skill_version"] = "0.9.0"


def superseded_by_same_head(run: dict) -> None:
    run["mr"] = {"ref": "group/app!9", "head_sha": "abc1234"}
    run["superseded"] = {"at": "2026-11-24T13:00:00Z", "head_sha": "abc1234def"}


RUN_MUTATIONS = {
    rename_resource_outside_run: "id does not embed run_id",
    register_resource_twice: "/created_resources: duplicate resource evidence_dir:",
    switch_provider_to_url: "provider url has no qa-env script",
    escape_evidence_dir: "/created_resources/0/id: does not match",
    inject_shell_into_id: "/created_resources/5/id: does not match",
    claim_other_run: "id does not embed run_id",
    flip_checkpoint_decision: "/checkpoints/0: decision stop but its pause answer is continue",
    checkpoint_without_pause: "/checkpoints: 1 checkpoint(s) but 0 checkpoint pause(s)",
    answer_outside_reason: "/pauses/0: answer approve not valid for reason checkpoint",
    publish_with_status_at_l1: "/pauses/1: answer publish_with_status needs effective L2+",
    unpinned_delivery: "/mr: Q1 passed without the pinned delivery",
    superseded_by_same_head: "/superseded: head_sha equals the pinned mr head",
}

PLAN_MUTATIONS = {
    "drop_negative": (
        ACCEPTANCE_YML,
        PLAN_YML.replace("type: negative", "type: regression"),
        "acceptance.criteria.AC-1: critical needs a negative scenario",
    ),
    "drop_waiver_reason": (
        ACCEPTANCE_YML,
        PLAN_YML.replace(', reason: "Save has no business rule beyond required fields"', ""),
        "plan.yml /waivers/0: missing required 'reason'",
    ),
    "orphan_area": (
        ACCEPTANCE_YML,
        PLAN_YML.replace("areas: [IA-2]", "areas: []"),
        "plan.areas.IA-2: indirect area has no scenario",
    ),
    "unknown_ac": (
        ACCEPTANCE_YML,
        PLAN_YML.replace("covers: [AC-2]", "covers: [AC-2, AC-9]"),
        "plan.scenarios.S-4: covers unknown AC-9",
    ),
    "duplicate_ac": (
        ACCEPTANCE_YML.replace("id: AC-2", "id: AC-1"),
        PLAN_YML,
        "acceptance.criteria: duplicate id AC-1",
    ),
}


class _ReasonCase(unittest.TestCase):
    def assertRejected(self, code: int, payload: dict, reason: str):
        self.assertEqual(code, 2, payload)
        self.assertTrue(any(reason in error for error in payload["errors"]), f"{reason!r} not in {payload['errors']}")


class MutateInferredMarker(unittest.TestCase):
    """Dropping or rewording a '# inferred' marker must change the inferred set."""

    def test_marker_mutations(self):
        base = "a:\n  b: x # inferred from config\n"
        self.assertEqual(parse(base).inferred, ["a.b"])
        self.assertEqual(parse(base.replace(" # inferred from config", "")).inferred, [])
        self.assertEqual(parse(base.replace("inferred", "INFERRED")).inferred, ["a.b"])
        mention = parse(base.replace("# inferred from config", "# not inferred"))
        self.assertEqual((mention.inferred, mention.unclear_inferred), (["a.b"], ["a.b"]))


class MutateLedger(_ReasonCase):
    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            code, payload = run_gate(["--check-ledger", str(write_ledger(run_dir, base_ledger(run_dir)))])
            self.assertEqual(code, 0, payload)

    def test_each_mutation_rejected(self):
        for mutate, reason in LEDGER_MUTATIONS.items():
            with self.subTest(mutation=mutate.__name__), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                ledger = clone(base_ledger(run_dir))
                mutate(ledger, run_dir)
                code, payload = run_gate(["--check-ledger", str(write_ledger(run_dir, ledger))])
                self.assertRejected(code, payload, reason)


class MutateLedgerV08(_ReasonCase):
    """0.8.0 run: ledger criteria = acceptance.yml, findings classed by rule, adherent decisions cite proof."""

    @staticmethod
    def _run_dir(root: Path) -> Path:
        write_json(root / "run.json", {"skill_version": "0.8.0"})
        return root

    def _check(self, run_dir: Path, ledger: dict) -> tuple[int, dict]:
        return run_gate(["--check-ledger", str(write_ledger(run_dir, ledger))])

    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = self._run_dir(Path(tmp))
            ledger = v08_ledger(run_dir)
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)
            self.assertTrue(payload["acceptance_checked"])

    def test_each_mutation_rejected(self):
        for mutate, reason in V08_LEDGER_MUTATIONS.items():
            with self.subTest(mutation=mutate.__name__), tempfile.TemporaryDirectory() as tmp:
                run_dir = self._run_dir(Path(tmp))
                ledger = clone(v08_ledger(run_dir))
                (run_dir / "acceptance.yml").write_text(acceptance_yml_for(ledger), encoding="utf-8")
                mutate(ledger, run_dir)
                self.assertRejected(*self._check(run_dir, ledger), reason)

    def test_older_runs_keep_free_class_and_uncited_adherence(self):
        """Rules of 0.8.0 never reject a run created before it (resumable run dirs)."""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            write_json(run_dir / "run.json", {"skill_version": "0.7.0"})
            ledger = v08_ledger(run_dir)
            for mutate in (free_text_finding_class, adherent_without_cites):
                mutate(ledger, run_dir)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)


class MutateLedgerV09(_ReasonCase):
    """0.9.0 run: rounds bound to manifests, issue-scoped tags, assertion records, cross-check protocol."""

    def _check(self, run_dir: Path, ledger: dict) -> tuple[int, dict]:
        return run_gate(["--check-ledger", str(write_ledger(run_dir, ledger))])

    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            ledger = v09_ledger(run_dir)
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)

    def test_each_mutation_rejected(self):
        for mutate, reason in V09_LEDGER_MUTATIONS.items():
            with self.subTest(mutation=mutate.__name__), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                ledger = clone(v09_ledger(run_dir))
                write_acceptance_for(run_dir, ledger)
                mutate(ledger, run_dir)
                self.assertRejected(*self._check(run_dir, ledger), reason)

    def test_older_runs_keep_file_rounds_and_bare_tags(self):
        """0.9.0 rules never reject a run created before it: base fixture (no skill_version) stays valid."""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            write_json(run_dir / "run.json", {"skill_version": "0.8.0"})
            ledger = v08_ledger(run_dir)
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)


# Rules of runs created by 0.13.0+: bare tags credit only from the spec files a scenario declares.
def _rewrite_round(ledger: dict, run_dir: Path, data: bytes) -> None:
    (run_dir / V09_JUNIT).write_bytes(data)
    ledger["scenarios"][0]["evidence"][0]["sha256"] = sha256_bytes(data)


def same_tag_in_undeclared_file(ledger: dict, run_dir: Path) -> None:
    _rewrite_round(ledger, run_dir, v13_junit(spec="cypress/e2e/reports.cy.ts"))


def issue_prefixed_tag(ledger: dict, run_dir: Path) -> None:
    _rewrite_round(ledger, run_dir, v13_junit(title="save stores the record @42:S-1 @42:AC-1"))


def spec_file_unknown(ledger: dict, run_dir: Path) -> None:
    _rewrite_round(ledger, run_dir, v13_junit(spec=None))


def specs_dropped(ledger: dict, _run_dir: Path) -> None:
    del ledger["scenarios"][0]["specs"]


def specs_on_browser_scenario(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][1]["specs"] = [{"path": V09_SPEC}]


def specs_escape_root(ledger: dict, _run_dir: Path) -> None:
    ledger["scenarios"][0]["specs"] = [{"path": "e2e/../save.cy.ts"}]


def listed_title_from_other_file(ledger: dict, run_dir: Path) -> None:
    _rewrite_round(ledger, run_dir, v13_junit(title="@S-3 @AC-5 saves", spec="cypress/e2e/reports.cy.ts"))
    ledger["scenarios"][0]["specs"] = [{"path": V09_SPEC, "cases": ["@S-3 @AC-5 saves"]}]


V13_LEDGER_MUTATIONS = {
    same_tag_in_undeclared_file: f"{V09_ROUND} has no testcase for S-1",
    issue_prefixed_tag: f"{V09_ROUND} has no testcase for S-1",
    spec_file_unknown: f"{V09_ROUND} has no testcase for S-1",
    specs_dropped: "runner scenario S-1 declares no specs",
    specs_on_browser_scenario: "/scenarios/1: specs on a browser scenario",
    specs_escape_root: "/scenarios/0/specs/0/path: does not match",
    listed_title_from_other_file: f"{V09_ROUND} has no testcase for S-1",
}


class MutateLedgerV13(_ReasonCase):
    """0.13.0 run: bare tags, credit only from declared spec files (or listed titles), issue-prefixed tags = hints."""

    def _check(self, run_dir: Path, ledger: dict) -> tuple[int, dict]:
        return run_gate(["--check-ledger", str(write_ledger(run_dir, ledger))])

    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            ledger = v13_ledger(run_dir)
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)

    def test_listed_case_with_other_tag_numbers_credits(self):
        """Reuse of an existing business spec: its exact title, listed under the declared file, credits S-1 and backs
        the junit_case cite although its tags were numbered for another issue."""
        title = "invoice is saved @S-3 @AC-5"
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            ledger = v13_ledger(run_dir, junit=v13_junit(title=title),
                                specs=[{"path": V09_SPEC, "cases": [title]}])
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)

    def test_each_mutation_rejected(self):
        for mutate, reason in V13_LEDGER_MUTATIONS.items():
            with self.subTest(mutation=mutate.__name__), tempfile.TemporaryDirectory() as tmp:
                run_dir = Path(tmp)
                ledger = clone(v13_ledger(run_dir))
                write_acceptance_for(run_dir, ledger)
                mutate(ledger, run_dir)
                self.assertRejected(*self._check(run_dir, ledger), reason)

    def test_scoped_runs_keep_issue_tags(self):
        """0.9.0-0.12.x runs stay resumable: their issue-scoped tags still credit, with no specs declared."""
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            ledger = v09_ledger(run_dir)
            write_json(run_dir / "run.json", {"skill_version": "0.12.0"})
            write_acceptance_for(run_dir, ledger)
            code, payload = self._check(run_dir, ledger)
            self.assertEqual(code, 0, payload)


class MutateRun(_ReasonCase):
    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, payload = run_gate(["--check-run", str(write_json(Path(tmp) / "run.json", base_run()))])
            self.assertEqual(code, 0, payload)

    def test_each_mutation_rejected(self):
        for mutate, reason in RUN_MUTATIONS.items():
            with self.subTest(mutation=mutate.__name__), tempfile.TemporaryDirectory() as tmp:
                run = clone(base_run())
                mutate(run)
                code, payload = run_gate(["--check-run", str(write_json(Path(tmp) / "run.json", run))])
                self.assertRejected(code, payload, reason)


class MutatePlan(_ReasonCase):
    def test_baseline_consistent(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, payload = run_gate(["--check-plan", str(write_plan_run(Path(tmp)))])
            self.assertEqual(code, 0, payload)

    def test_each_mutation_rejected(self):
        for name, (acceptance, plan, reason) in PLAN_MUTATIONS.items():
            with self.subTest(mutation=name), tempfile.TemporaryDirectory() as tmp:
                self.assertNotEqual((acceptance, plan), (ACCEPTANCE_YML, PLAN_YML), "mutation must change input")
                code, payload = run_gate(["--check-plan", str(write_plan_run(Path(tmp), acceptance, plan))])
                self.assertRejected(code, payload, reason)


if __name__ == "__main__":
    unittest.main()
