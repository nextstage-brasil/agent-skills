#!/usr/bin/env python3
"""Tests for the dev <-> QA integration of Wave 5: status cycle (Q1 guard with *_from lists, Q9 dev issue result
status), dev handoff from a marked comment, bridge-mode pauses (literal answer text, `PAUSED` line).
Stdlib only; posts nothing.

Every refusal asserts its specific reason.
"""

from __future__ import annotations

import argparse
import json
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import (
    RUN_ID,
    SCRIPTS,
    _run_script,
    base_run,
    clone,
    filled_profile_text,
    run_gate,
    run_publish,
    sha256_bytes,
    write_json,
    write_publishable_run,
    write_repo_with_profile,
)
from qa_handoff_rules import NO_HANDOFF, from_comments, same_commit  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_next import bridge_line  # noqa: E402
from qa_publish_plan import _Context, command_approval  # noqa: E402
from qa_publish_rules import (  # noqa: E402
    DevStatus,
    PublicationPlan,
    StatusChange,
    Target,
    dev_status_change,
    parse_preview,
    render_preview,
)
from qa_common import Rejected  # noqa: E402
from qa_status_rules import SET, NO_OP, SKIPPED, STOP, SideRule, StatusTransitions, side_action  # noqa: E402
from qa_summary import Summary  # noqa: E402

QA_RUN = SCRIPTS / "qa_run.py"
STAMP = "2026-11-24T12:00:00Z"
HEAD = "abc1234def5678"
LABELS = {"status_backlog": "Status: Backlog", "status_in_progress": "Status: In progress",
          "status_done": "Status: Done", "status_ready_for_homologation": "Status: Ready",
          "status_in_homologation": "Status: In QA", "status_homologated": "Status: Accepted",
          "status_homologation_rejected": "Status: Rejected"}
DEV_RESULT = ("  # dev_result:                   # optional: dev issue status after Q9 (unset = dev issue stays in "
              "dev_running)\n  #   homologated: status_homologated\n  #   homologation_rejected: status_backlog   # a "
              "state the dev flow starts from again\n")
DEV_RESULT_ON = ("  dev_result:\n    homologated: status_homologated\n"
                 "    homologation_rejected: status_backlog\n")


class _Reasons(unittest.TestCase):
    def assertReason(self, errors: list[str], expected: str):
        self.assertTrue(any(expected in error for error in errors), f"{expected!r} not in {errors}")


def _run_at_q0(level: str = "L1", version: str = "0.12.0") -> dict:
    run = clone(base_run())
    run.update(phase="Q0", phases=[{"phase": "Q0", "state": "passed", "updated_at": STAMP}], checkpoints=[],
               pauses=[], mr={"ref": "group/app!9", "head_sha": HEAD}, skill_version=version)
    run["level"] = {"declared": level, "effective": level, "caps": []}
    run["created_resources"] = [{"kind": "evidence_dir", "id": f"docs/qa/{RUN_ID}", "created_at": STAMP,
                                 "created_by_phase": "Q0", "via": "agent"}]
    return run


class _RunDirCase(_Reasons):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.profile = write_repo_with_profile(self.root, filled_profile_text())
        self.run_dir = self.root / "docs" / "qa" / RUN_ID
        self.run_dir.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def use_profile(self, replacements: dict[str, str]) -> None:
        self.profile.write_text(filled_profile_text(replacements), encoding="utf-8")

    def write_run(self, run: dict) -> None:
        run["profile_sha256"] = sha256_bytes(self.profile.read_bytes())
        write_json(self.run_dir / "run.json", run)

    def qa(self, command: str, *extra: str) -> tuple[int, dict]:
        profile = () if command == "handoff" else ("--profile", str(self.profile))
        return _run_script(QA_RUN, [command, "--run-dir", str(self.run_dir), "--repo", str(self.root), *profile,
                                    *extra], self.root)


class ProfileStatusKeysTests(_RunDirCase):
    """*_from takes one key or a list; dev_result optional; every listed key checked against status_source."""

    def check(self, replacements: dict[str, str]) -> tuple[int, dict]:
        self.use_profile(replacements)
        return run_gate(["--check-profile", str(self.profile), "--repo", str(self.root)])

    def test_template_lists_are_valid_and_single_key_still_works(self):
        code, payload = self.check({})
        self.assertEqual((code, payload["warnings"]), (0, []), payload)
        code, payload = self.check({"dev_from: [status_ready_for_homologation, status_done]":
                                    "dev_from: status_done"})
        self.assertEqual(code, 0, payload)

    def test_bad_lists_refused(self):
        for value, reason in (("[]", "tracker/status_sync/dev_from"), ("[status_done, Done]", "dev_from"),
                              ("[status_done, status_done]", "dev_from")):
            with self.subTest(value=value):
                code, payload = self.check({"dev_from: [status_ready_for_homologation, status_done]":
                                            f"dev_from: {value}"})
                self.assertEqual(code, 3, payload)
                self.assertReason(payload["errors"], reason)

    def test_dev_result_keys_checked_against_status_source(self):
        code, payload = self.check({DEV_RESULT: DEV_RESULT_ON})
        self.assertEqual((code, payload["warnings"]), (0, []), payload)
        code, payload = self.check({DEV_RESULT: DEV_RESULT_ON.replace("status_backlog", "status_reopened")})
        self.assertEqual(code, 0, payload)
        self.assertReason(payload["warnings"], "tracker.dev_result.homologation_rejected: key 'status_reopened' absent")
        code, payload = self.check({DEV_RESULT: "  dev_result: { closed: status_done }\n"})
        self.assertEqual(code, 3, payload)
        self.assertReason(payload["errors"], "dev_result")


class SideActionTests(unittest.TestCase):
    RULE = SideRule("dev", ("status_ready_for_homologation", "status_done"), "status_in_homologation")

    def test_decisions(self):
        cases = (
            ("Status: Done", SET, "status_done -> status_in_homologation"),
            ("Status: Ready", SET, "status_ready_for_homologation -> status_in_homologation"),
            ("Status: In QA", NO_OP, "already status_in_homologation"),
            ("Status: In progress", STOP, "neither tracker.status_sync.dev_from"),
            ("", STOP, "current `` is neither"),
        )
        for current, action, reason in cases:
            with self.subTest(current=current):
                decided = side_action(self.RULE, LABELS, current, "cfg.md")
                self.assertEqual(decided.action, action)
                self.assertIn(reason, decided.reason)

    def test_absent_keys_skip_the_side(self):
        missing_running = {key: value for key, value in LABELS.items() if key != "status_in_homologation"}
        self.assertEqual(side_action(self.RULE, missing_running, "Status: Done", "cfg.md").action, SKIPPED)
        no_source = {key: value for key, value in LABELS.items()
                     if key not in ("status_ready_for_homologation", "status_done")}
        self.assertEqual(side_action(self.RULE, no_source, "Status: Done", "cfg.md").action, SKIPPED)
        partial = {key: value for key, value in LABELS.items() if key != "status_ready_for_homologation"}
        self.assertEqual(side_action(self.RULE, partial, "Status: Done", "cfg.md").action, SET)

    def test_mode_none_has_no_qa_side(self):
        tracker = {"qa_issues": {"mode": "none"}, "status_sync": {"dev_from": "status_done", "dev_running": "x"}}
        self.assertEqual([rule.side for rule in StatusTransitions.from_tracker(tracker).sides()], ["dev"])


class StatusGuardCliTests(_RunDirCase):
    def guard(self, *extra: str) -> tuple[int, dict]:
        return self.qa("status-guard", *extra)

    def record(self) -> dict:
        return json.loads((self.run_dir / "status-guard.json").read_text(encoding="utf-8"))

    def test_delivered_issue_and_rehomologation_proceed(self):
        self.write_run(_run_at_q0())
        code, payload = self.guard("--dev-status", "Status: Done", "--qa-status", "Status: Rejected")
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["apply"], [{"side": "dev", "label": "Status: In QA"},
                                            {"side": "qa", "label": "Status: In progress"}])
        self.assertIs(self.record()["proceed"], True)

    def test_side_elsewhere_stops_before_any_write(self):
        self.write_run(_run_at_q0())
        code, payload = self.guard("--dev-status", "Status: In progress", "--qa-status", "Status: Backlog")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "dev issue: current `Status: In progress` is neither")
        self.assertReason(payload["errors"], "stop at Q1, change nothing on either issue")
        self.assertEqual((self.record()["proceed"], self.record()["apply"]), (False, []))

    def test_l0_records_without_writes(self):
        self.write_run(_run_at_q0("L0"))
        code, payload = self.guard("--dev-status", "Status: In progress", "--qa-status", "Status: Backlog")
        self.assertEqual(code, 0, payload)
        self.assertEqual((self.record()["proceed"], self.record()["apply"]), (False, []))
        code, payload = self.guard("--dev-status", "Status: Done", "--qa-status", "Status: Backlog")
        self.assertEqual((code, self.record()["apply"]), (0, []))
        self.assertEqual([side["action"] for side in self.record()["sides"]], [SET, SET])

    def test_qa_status_iff_qa_issue(self):
        self.write_run(_run_at_q0())
        code, payload = self.guard("--dev-status", "Status: Done")
        self.assertEqual(code, 3, payload)
        self.assertReason(payload["errors"], "--qa-status required")
        self.use_profile({"mode: separate_project ": "mode: none ", "    project: filled-": "    # project: filled-"})
        self.write_run(_run_at_q0())
        code, payload = self.guard("--dev-status", "Status: Done", "--qa-status", "Status: Backlog")
        self.assertReason(payload["errors"], "--qa-status with tracker.qa_issues.mode none")
        code, payload = self.guard("--dev-status", "Status: Done")
        self.assertEqual((code, payload["apply"]), (0, [{"side": "dev", "label": "Status: In QA"}]), payload)


class Q1GateTests(_RunDirCase):
    """Runs created by 0.12.0+ pass Q1 only with this run's status-guard.json (>= L1: proceed) + handoff.json."""

    def prepare(self, version: str) -> None:
        self.write_run(_run_at_q0(version=version))
        (self.run_dir / "intake.md").write_text("# Intake\n", encoding="utf-8")
        (self.run_dir / "issue-description.md").write_text("- [ ] saves the form\n", encoding="utf-8")
        code, payload = _run_script(SCRIPTS / "qa_issue_lines.py", ["--run-dir", str(self.run_dir), "--description",
                                                                    "issue-description.md"], self.root)
        self.assertEqual(code, 0, payload)

    def pass_q1(self) -> tuple[int, dict]:
        return self.qa("phase", "--set", "Q1", "--state", "passed")

    def test_new_runs_need_guard_and_handoff_records(self):
        self.prepare("0.12.0")
        code, payload = self.pass_q1()
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "status-guard.json missing or of another run")
        self.assertReason(payload["errors"], "handoff.json missing or of another run")
        self.assertEqual(self.qa("status-guard", "--dev-status", "Status: In progress", "--qa-status",
                                 "Status: Backlog")[0], 2)
        self.assertEqual(self.qa("handoff")[0], 0)
        code, payload = self.pass_q1()
        self.assertReason(payload["errors"], "status guard stopped the run at Q1")
        self.assertEqual(self.qa("status-guard", "--dev-status", "Status: Done", "--qa-status", "Status: Backlog")[0], 0)
        code, payload = self.pass_q1()
        self.assertEqual(code, 0, payload)

    def test_older_runs_keep_their_gate(self):
        self.prepare("0.11.0")
        code, payload = self.pass_q1()
        self.assertEqual(code, 0, payload)


def _comment(body: str, note_id: int, created_at: str | None = None) -> dict:
    note = {"id": note_id, "body": body}
    if created_at:
        note["created_at"] = created_at
    return note


def _handoff(commit: str, text: str = "## Acceptance criteria\n\n- AC-1: form saves\n- AC-2: error shown\n") -> str:
    return f"<!-- ns-dev:handoff;commit={commit} -->\n\nissue: group/app#42 · commit: {commit}\n\n{text}"


class HandoffTests(_RunDirCase):
    """Local file first (same checkout), else the latest marked comment (any machine); fresh = MR head."""

    def test_pure_rules(self):
        notes = [_comment(_handoff("aaaaaaa"), 1, "2026-11-24T10:00:00Z"),
                 _comment(_handoff("bbbbbbb"), 2, "2026-11-24T09:00:00Z"),
                 _comment("text quoting <!-- ns-dev:handoff;commit=ccccccc -->", 3, "2026-11-24T11:00:00Z")]
        self.assertEqual((from_comments(notes).ref, from_comments(notes).commit), ("1", "aaaaaaa"))
        self.assertEqual(from_comments([_comment(_handoff("aaaaaaa"), 1), _comment(_handoff("bbbbbbb"), 2)]).ref, "2")
        self.assertEqual(from_comments([_comment("plain", 1)]), NO_HANDOFF)
        self.assertEqual((same_commit("abc1234", HEAD), same_commit("fff0000", HEAD), same_commit(None, HEAD)),
                         (True, False, None))

    def record(self) -> dict:
        return json.loads((self.run_dir / "handoff.json").read_text(encoding="utf-8"))

    def test_comment_used_when_no_local_file(self):
        self.write_run(_run_at_q0())
        write_json(self.run_dir / "issue-comments.json",
                   [_comment(_handoff("fff0000"), 10, "2026-11-23T10:00:00Z"),
                    _comment(_handoff("abc1234"), 11, "2026-11-24T10:00:00Z")])
        code, payload = self.qa("handoff", "--comments", "issue-comments.json")
        self.assertEqual(code, 0, payload)
        record = self.record()
        self.assertEqual((record["source"], record["ref"], record["commit"], record["fresh"], record["ac_ids"]),
                         ("comment", "11", "abc1234", True, ["AC-1", "AC-2"]))
        self.assertIn("- AC-1: form saves", (self.run_dir / "dev-handoff.md").read_text(encoding="utf-8"))

    def test_local_file_wins_and_staleness_is_reported(self):
        self.write_run(_run_at_q0())
        local = self.root / "docs" / "qa" / "handoff" / "42" / "qa-handoff.md"
        local.parent.mkdir(parents=True)
        local.write_text("issue: group/app#42 · commit: `fff0000`\n\n## Acceptance criteria\n\n- AC-1: x\n",
                         encoding="utf-8")
        write_json(self.run_dir / "issue-comments.json", {"comments": [_comment(_handoff("abc1234"), 11)]})
        code, payload = self.qa("handoff", "--comments", "issue-comments.json")
        self.assertEqual(code, 0, payload)
        record = self.record()
        self.assertEqual((record["source"], record["ref"], record["commit"], record["fresh"]),
                         ("file", "docs/qa/handoff/42/qa-handoff.md", "fff0000", False))

    def test_none_and_refusals(self):
        self.write_run(_run_at_q0())
        code, payload = self.qa("handoff")
        self.assertEqual((code, self.record()["source"], self.record()["fresh"]), (0, "none", None), payload)
        self.assertFalse((self.run_dir / "dev-handoff.md").exists())
        code, payload = self.qa("handoff", "--comments", "../comments.json")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "comments ../comments.json must be a path inside the run dir")
        write_json(self.run_dir / "issue-comments.json", {"notes": []})
        code, payload = self.qa("handoff", "--comments", "issue-comments.json")
        self.assertEqual(code, 3, payload)
        self.assertReason(payload["errors"], "expected a JSON list of notes")
        run = _run_at_q0()
        del run["mr"]
        self.write_run(run)
        code, payload = self.qa("handoff")
        self.assertReason(payload["errors"], "run.json mr not pinned")


def _plan(dev: DevStatus | None) -> PublicationPlan:
    summary = Summary(verdict="homologated", confidence=100, score=10.0, min_score=8.5, loop="passed", rounds=0)
    plan = PublicationPlan(run_id=RUN_ID, target=Target("group/qa#7", "qa"),
                           status=StatusChange("status_homologated", "Status: Accepted", "verdict homologated"),
                           evidence_folder=f"docs/qa/{RUN_ID}", summary=summary, dev=dev)
    plan.bodies = [f"<!-- ns-qa:run={RUN_ID};kind=qa -->\nbody\n"]
    return plan


class DevResultRulesTests(unittest.TestCase):
    def test_mapping_and_hold(self):
        result = {"homologated": "status_homologated", "homologation_rejected": "status_backlog"}
        cases = (
            (("homologated", result, LABELS), StatusChange("status_homologated", "Status: Accepted", "verdict homologated")),
            (("not_homologated", result, LABELS), StatusChange("status_backlog", "Status: Backlog",
                                                               "verdict not_homologated")),
            (("blocked", result, LABELS), StatusChange(None, None, "verdict blocked: dev issue stays in dev_running")),
            (("homologated", {}, LABELS), StatusChange(None, None, "tracker.dev_result.homologated not set: dev issue "
                                                                   "stays in dev_running")),
            (("homologated", result, {}), StatusChange(None, None, "key status_homologated absent from cfg.md: status "
                                                                   "step skipped")),
        )
        for args, expected in cases:
            with self.subTest(args=args[0]):
                self.assertEqual(dev_status_change(*args, "cfg.md"), expected)
        self.assertEqual(dev_status_change("homologated", result, LABELS, "cfg.md", held="below the bar").reason,
                         "below the bar")

    def test_preview_rows_round_trip(self):
        dev = DevStatus("group/app#42", StatusChange("status_homologated", "Status: Accepted", "verdict homologated"),
                        "Status: In QA")
        parsed = parse_preview(render_preview(_plan(dev)))
        self.assertEqual((parsed["dev_status"], parsed["dev_current_status"]),
                         ({"issue": "group/app#42", "key": "status_homologated", "label": "Status: Accepted"},
                          "Status: In QA"))
        held = parse_preview(render_preview(_plan(DevStatus("group/app#42", StatusChange(None, None, "why")))))
        self.assertEqual((held["dev_status"], held["dev_status_reason"], held["dev_current_status"]),
                         (None, "why", None))
        absent = parse_preview(render_preview(_plan(None)))
        self.assertEqual((absent["dev_status"], absent["dev_status_reason"]), (None, None))
        self.assertNotIn("| Dev issue |", render_preview(_plan(None)))


class DevResultPublishTests(_Reasons):
    """Profile with tracker.dev_result: preview shows the dev issue current -> new, status-check --side dev guards
    dev_running, record needs that check."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.profile, self.run_dir = write_publishable_run(
            self.root, run_mutate=lambda run: run.update(skill_version="0.8.0"),
            profile_replacements={DEV_RESULT: DEV_RESULT_ON})
        code, payload = _run_script(SCRIPTS / "qa_report.py", ["render", "--run-dir", str(self.run_dir), "--profile",
                                                               str(self.profile)], self.root)
        self.assertEqual(code, 0, payload)

    def tearDown(self):
        self._tmp.cleanup()

    def publish(self, command: str, *extra: str) -> tuple[int, dict]:
        return run_publish([command, "--run-dir", str(self.run_dir), "--profile", str(self.profile), *extra],
                           cwd=self.root)

    def ok(self, command: str, *extra: str) -> dict:
        code, payload = self.publish(command, *extra)
        self.assertEqual(code, 0, payload)
        return payload

    def refused(self, result: tuple[int, dict], reason: str) -> None:
        self.assertEqual(result[0], 2, result[1])
        self.assertReason(result[1]["errors"], reason)

    def test_dev_status_flow(self):
        self.refused(self.publish("preview", "--current-status", "Status: In progress"),
                     "the preview names a dev issue status: pass --dev-current-status")
        self.ok("preview", "--current-status", "Status: In progress", "--dev-current-status", "Status: In QA")
        preview = (self.run_dir / "preview.md").read_text(encoding="utf-8")
        for row in ("| Dev issue | `group/app#42` |", "| Dev current status | `Status: In QA` |",
                    "| Dev status | `status_homologated` → `Status: Accepted` |"):
            self.assertIn(row, preview)
        self.ok("approval", "--answer", "approve", "--answer-text", "approve")
        self.assertEqual(json.loads((self.run_dir / "run.json").read_text(encoding="utf-8"))["pauses"][-1]
                         ["answer_text"], "approve")
        payload = self.ok("payload")
        self.assertEqual(payload["dev_status"], {"issue": "group/app#42", "key": "status_homologated",
                                                 "label": "Status: Accepted"})
        self.ok("status-check", "--current-status", "Status: In progress")
        self.refused(self.publish("record", "--state", "published"),
                     "the approved preview names a dev issue status: run status-check (before set_issue_status) "
                     "first (--side dev)")
        result = self.ok("status-check", "--side", "dev", "--current-status", "Status: Done")
        self.assertEqual((result["set_status"], result["side"]), (False, "dev"))
        self.assertIn("current status `Status: Done` is not dev_running `Status: In QA`", result["reason"])
        result = self.ok("status-check", "--side", "dev", "--current-status", "Status: In QA")
        self.assertIs(result["set_status"], True)
        record = self.ok("record", "--state", "published")
        self.assertEqual((record["status_applied"], record["dev_status_applied"]), (True, True))


class BridgeModeTests(_RunDirCase):
    """qa-agent as subagent: every pause ends the turn with `PAUSED: <reason> <path>`; answers are the human's reply
    verbatim (runs created by 0.12.0+), never inferred."""

    def test_wait_step_carries_bridge_line(self):
        run = _run_at_q0()
        run["pauses"].append({"at": STAMP, "phase": "Q0", "reason": "stall", "resolved_at": None, "answer": None,
                              "note": "Q0 · tried: x · need: y"})
        self.write_run(run)
        code, payload = self.qa("next")
        self.assertEqual(code, 0, payload)
        self.assertEqual(payload["step"]["bridge"], f"PAUSED: stall {self.run_dir / 'run.json'}")
        self.assertEqual(bridge_line("preview_approval", self.run_dir),
                         f"PAUSED: preview_approval {self.run_dir / 'preview.md'}")

    def test_resolved_pause_needs_answer_text_from_0_12_0(self):
        run = _run_at_q0()
        run["pauses"].append({"at": STAMP, "phase": "Q0", "reason": "stall", "resolved_at": STAMP,
                              "answer": "continue"})
        path = write_json(self.run_dir / "run.json", run)
        code, payload = run_gate(["--check-run", str(path)])
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "/pauses/0: resolved pause needs answer_text")
        run["pauses"][0]["answer_text"] = "ok, continue with the fixed seed"
        write_json(path, run)
        self.assertEqual(run_gate(["--check-run", str(path)])[0], 0)
        run.update(skill_version="0.11.0")
        del run["pauses"][0]["answer_text"]
        write_json(path, run)
        self.assertEqual(run_gate(["--check-run", str(path)])[0], 0)

    def test_approval_refused_without_answer_text(self):
        run = _run_at_q0()
        run["pauses"].append({"at": STAMP, "phase": "Q9", "reason": "preview_approval", "resolved_at": None,
                              "answer": None})
        (self.run_dir / "preview.md").write_text("# preview\n", encoding="utf-8")
        ctx = _Context(run_dir=self.run_dir, run=run, plan=None, preview="", policy=None)
        with self.assertRaises(Rejected) as caught:
            command_approval(ctx, argparse.Namespace(answer="adjust", answer_text=None))
        self.assertIn("--answer-text required", caught.exception.errors[0])
        command_approval(ctx, argparse.Namespace(answer="adjust", answer_text="change the wording of §1"))
        self.assertEqual((run["pauses"][-1]["answer"], run["pauses"][-1]["answer_text"]),
                         ("adjust", "change the wording of §1"))


if __name__ == "__main__":
    unittest.main()
