#!/usr/bin/env python3
"""Tests for qa_run.py (next, phase, register, init-ledger, diff-plan) and the phase cards it points to.
Stdlib only; diff-plan builds a throwaway git repo (read-only git calls under test).

Every rejection asserts its specific reason so an unrelated rule cannot make it pass.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import (
    ACCEPTANCE_YML,
    PLAN_YML,
    RUN_ID,
    RUN_NS,
    SCRIPTS,
    SKILL,
    _run_script,
    automation_passed,
    base_run,
    filled_profile_text,
    sha256_bytes,
    write_json,
    write_plan_run,
    write_repo_with_profile,
)
from qa_diff_plan import parse_numstat, skip_reason  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_next import CARDS, gate_scripts  # noqa: E402
from qa_phase_gates import LEVEL_PHASES  # noqa: E402
from qa_resume import PHASE_ORDER  # noqa: E402

QA_RUN = SCRIPTS / "qa_run.py"
STAMP = "2026-11-24T12:00:00Z"
HEAD = "abc1234def5678"
CARD_MAX_BYTES = 1536
GATE_COMMANDS = SKILL / "references" / "gate-commands.md"


def run_qa(args: list[str], cwd: Path | None = None) -> tuple[int, dict]:
    return _run_script(QA_RUN, args, cwd)


class ReasonAssertions(unittest.TestCase):
    def assertReason(self, errors: list[str], expected: str):
        self.assertTrue(any(expected in error for error in errors), f"{expected!r} not in {errors}")


def _run_at(phase: str | None, level: str = "L1", provider: str = "script", version: str = "0.10.0") -> dict:
    """Valid run.json whose gates passed up to `phase` (None = nothing passed yet)."""
    run = base_run()
    order = LEVEL_PHASES[level]
    passed = order[:order.index(phase) + 1] if phase else ()
    run.update(phase=phase, phases=[{"phase": item, "state": "passed", "updated_at": STAMP} for item in passed],
               checkpoints=[], pauses=[], mr={"ref": "group/app!9", "head_sha": HEAD}, skill_version=version)
    if "Q8" in passed:
        run["automation"] = automation_passed()
    run["level"] = {"declared": level, "effective": level, "caps": []}
    run["environment"]["provider"] = provider
    run["created_resources"] = [{"kind": "evidence_dir", "id": f"docs/qa/{RUN_ID}", "created_at": STAMP,
                                 "created_by_phase": "Q0", "via": "agent"}]
    return run


class _RunDirCase(ReasonAssertions):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.profile = write_repo_with_profile(self.root, filled_profile_text())
        self.run_dir = self.root / "docs" / "qa" / RUN_ID
        self.run_dir.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def write_run(self, run: dict) -> None:
        run["profile_sha256"] = sha256_bytes(self.profile.read_bytes())
        write_json(self.run_dir / "run.json", run)

    def read_run(self) -> dict:
        return json.loads((self.run_dir / "run.json").read_text(encoding="utf-8"))

    def qa(self, *args: str) -> tuple[int, dict]:
        return run_qa([args[0], "--run-dir", str(self.run_dir), "--repo", str(self.root), *args[1:]], cwd=self.root)


class NextTests(_RunDirCase):
    def step(self) -> dict:
        code, payload = self.qa("next", "--profile", str(self.profile))
        self.assertEqual(code, 0, payload)
        return payload["step"]

    def test_no_run_starts_at_q0(self):
        step = self.step()
        self.assertEqual((step["action"], step["phase"]), ("phase", "Q0"))
        self.assertTrue(step["card"].endswith(f"{CARDS}/Q0.md"))
        self.assertIn("--set Q0 --state passed", step["record"])

    def test_level_sequence(self):
        cases = (("L1", "Q4", "Q5"), ("L1", "Q7b", "Q10"), ("L2", "Q7b", "Q9"), ("L3", "Q7b", "Q8"),
                 ("L3", "Q8", "Q9"), ("L1", None, "Q0"))
        for level, phase, expected in cases:
            with self.subTest(level=level, phase=phase):
                self.write_run(_run_at(phase, level))
                self.assertEqual(self.step()["phase"], expected)

    def test_gate_argv_has_run_paths(self):
        self.write_run(_run_at("Q3"))
        step = self.step()
        self.assertEqual(step["phase"], "Q4")
        self.assertIn(f"qa_gate.py --check-plan {self.run_dir}", step["gate"][0])

    def test_q3_gate_fills_pinned_head(self):
        self.write_run(_run_at("Q2"))
        self.assertIn(f"--head {HEAD}", self.step()["gate"][0])

    def test_l0_ends_with_report(self):
        self.write_run(_run_at("Q4", "L0"))
        step = self.step()
        self.assertEqual(step["action"], "report")
        self.assertIn("qa_report.py render", step["gate"][0])

    def test_open_pause_waits(self):
        run = _run_at("Q5")
        run["checkpoints"] = [{"window": 1, "at": STAMP, "decision": "pending"}]
        run["pauses"] = [{"at": STAMP, "phase": "Q6", "reason": "checkpoint", "resolved_at": None, "answer": None}]
        self.write_run(run)
        step = self.step()
        self.assertEqual((step["action"], step["phase"]), ("wait", "Q6"))
        self.assertIn("checkpoint", step["note"])

    def test_stop_answer_goes_to_cleanup_incomplete(self):
        run = _run_at("Q5")
        run["checkpoints"] = [{"window": 1, "at": STAMP, "decision": "stop"}]
        run["pauses"] = [{"at": STAMP, "phase": "Q6", "reason": "checkpoint", "resolved_at": STAMP, "answer": "stop"}]
        self.write_run(run)
        step = self.step()
        self.assertEqual((step["phase"], step["outcome"]), ("Q10", "incomplete"))
        self.assertIn("--outcome incomplete", step["gate"][1])

    def test_blocked_judge_loop_goes_to_cleanup_blocked(self):
        self.write_run(_run_at("Q7"))
        write_json(self.run_dir / "qa-judgment.json", {"run_id": RUN_ID, "loop": {"state": "blocked", "reason": "x"}})
        step = self.step()
        self.assertEqual((step["phase"], step["outcome"]), ("Q10", "blocked"))

    def test_failed_environment_continues_to_blocked_ledger(self):
        run = _run_at("Q4")
        run["phases"].append({"phase": "Q5", "state": "failed", "updated_at": STAMP, "note": "commit mismatch"})
        self.write_run(run)
        self.assertEqual(self.step()["phase"], "Q6")

    def test_done_and_superseded(self):
        run = _run_at("Q10")
        self.write_run(run)
        self.assertEqual(self.step()["action"], "done")
        run = _run_at("Q4")
        run["superseded"] = {"at": STAMP, "head_sha": "f" * 12}
        self.write_run(run)
        self.assertEqual(self.step()["action"], "new_run")


class PhaseTests(_RunDirCase):
    def test_passed_reruns_the_gate(self):
        self.write_run(_run_at("Q3", version="0.6.0"))  # before plan card fields + issue lines
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q4", "--state", "passed")
        self.assertEqual(code, 3, payload)  # acceptance.yml / plan.yml missing: unreadable
        self.assertEqual(self.read_run()["phase"], "Q3")
        write_plan_run(self.run_dir, ACCEPTANCE_YML, PLAN_YML)
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q4", "--state", "passed")
        self.assertEqual(code, 0, payload)
        run = self.read_run()
        self.assertEqual(run["phase"], "Q4")
        self.assertEqual([item["phase"] for item in run["phases"]][-1], "Q4")

    def test_rejected_gate_writes_nothing(self):
        self.write_run(_run_at("Q2"))
        (self.run_dir / "impact.md").write_text("  \n", encoding="utf-8")
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q3", "--state", "passed")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "Q3 gate: impact.md missing or empty")
        self.assertEqual(self.read_run()["phase"], "Q2")

    def test_order_level_and_skip_rules(self):
        self.write_run(_run_at("Q1"))
        (self.run_dir / "impact.md").write_text("areas\n", encoding="utf-8")
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q3", "--state", "passed")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "Q3 gate: Q2 is not recorded: record it passed first")
        self.write_run(_run_at("Q4", "L0"))
        code, payload = self.qa("phase", "--set", "Q5", "--state", "running")
        self.assertReason(payload["errors"], "Q5 does not run at effective L0")
        code, payload = self.qa("phase", "--set", "Q3", "--state", "skipped")
        self.assertReason(payload["errors"], "only Q8 may be skipped")

    def test_running_and_failed_need_no_gate(self):
        self.write_run(_run_at("Q5"))
        code, payload = self.qa("phase", "--set", "Q6", "--state", "failed", "--note", "stopped at checkpoint")
        self.assertEqual(code, 0, payload)
        run = self.read_run()
        self.assertEqual(run["phase"], "Q5")
        self.assertEqual(run["phases"][-1], {"phase": "Q6", "state": "failed", "updated_at": run["phases"][-1]
                                             ["updated_at"], "note": "stopped at checkpoint"})

    def test_profile_changed_since_q0_refused(self):
        self.write_run(_run_at("Q2"))
        (self.run_dir / "impact.md").write_text("areas\n", encoding="utf-8")
        self.profile.write_text(self.profile.read_text(encoding="utf-8") + "\n", encoding="utf-8")
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q3", "--state", "passed")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "profile changed since Q0")

    def test_q5_gate_reads_env_json(self):
        self.write_run(_run_at("Q4"))
        write_json(self.run_dir / "env.json", {"health": "failed", "commit_verified": False})
        code, payload = self.qa("phase", "--profile", str(self.profile), "--set", "Q5", "--state", "passed")
        self.assertReason(payload["errors"], "env.json health 'failed' is not ok")
        self.assertReason(payload["errors"], "commit_verified is not true")


class RegisterTests(_RunDirCase):
    def test_appends_at_the_current_phase(self):
        self.write_run(_run_at("Q4"))
        code, payload = self.qa("register", "--kind", "container", "--id", f"{RUN_NS}-app-1", "--via", "qa-env")
        self.assertEqual(code, 0, payload)
        resource = self.read_run()["created_resources"][-1]
        self.assertEqual((resource["kind"], resource["created_by_phase"], resource["via"]), ("container", "Q5", "qa-env"))

    def test_run_rules_refuse_before_writing(self):
        self.write_run(_run_at("Q4"))
        code, payload = self.qa("register", "--kind", "container", "--id", "shared-db", "--via", "qa-env")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "id does not embed run_id")
        code, payload = self.qa("register", "--kind", "evidence_dir", "--id", f"docs/qa/{RUN_ID}", "--via", "agent")
        self.assertReason(payload["errors"], "duplicate resource evidence_dir")
        self.assertEqual(len(self.read_run()["created_resources"]), 1)


class InitLedgerTests(_RunDirCase):
    ENV = {"urls": [{"name": "app", "url": "http://localhost:8080"}], "commit": "abc1234", "health": "ok",
           "commit_verified": True, "attempts": {"env_reset": 1, "reseed": 0},
           "data": [{"entity": "record", "ref": f"{RUN_ID}-r1", "data_source": "db_fixture", "scenarios": ["S-2"]}]}

    def setUp(self):
        super().setUp()
        write_plan_run(self.run_dir, ACCEPTANCE_YML, PLAN_YML)
        write_json(self.run_dir / "env.json", self.ENV)

    def test_skeleton_from_artifacts(self):
        self.write_run(_run_at("Q5"))
        code, payload = self.qa("init-ledger", "--browser-tool", "playwright-mcp", "--tool-missing", "storage")
        self.assertEqual(code, 0, payload)
        ledger = json.loads((self.run_dir / "qa-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual(ledger["mr"], {"ref": "group/app!9", "commit": HEAD})
        self.assertEqual(ledger["environment"], {"commit": "abc1234", "url": "http://localhost:8080", "health": "ok",
                                                 "resets": 1})
        self.assertEqual([item["id"] for item in ledger["criteria"]], ["AC-1", "AC-2"])
        self.assertEqual([item["id"] for item in ledger["scenarios"]], ["S-1", "S-2", "S-3", "S-4"])
        self.assertEqual({item["not_run_reason"] for item in ledger["scenarios"]}, {"pending execution"})
        self.assertEqual([item["data_source"] for item in ledger["scenarios"]],
                         ["real", "db_fixture", "real", "real"])
        self.assertEqual(ledger["scenarios"][3]["tool"], {"name": "playwright-mcp", "missing": ["storage"]})
        self.assertNotIn("tool", ledger["scenarios"][0])
        self.assertEqual(ledger["residual_state"], [])

    def test_provider_url_lists_seeded_data_as_residual(self):
        self.write_run(_run_at("Q5", provider="url"))
        code, payload = self.qa("init-ledger", "--browser-tool", "none")
        self.assertEqual(code, 0, payload)
        ledger = json.loads((self.run_dir / "qa-ledger.json").read_text(encoding="utf-8"))
        self.assertEqual([item["ref"] for item in ledger["residual_state"]], [f"{RUN_ID}-r1"])

    def test_refusals(self):
        self.write_run(_run_at("Q5"))
        code, payload = self.qa("init-ledger")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "S-4 is a browser scenario: probe the browser tool first")
        run = _run_at("Q5")
        del run["mr"]
        run["skill_version"] = "0.8.0"
        self.write_run(run)
        code, payload = self.qa("init-ledger", "--browser-tool", "none")
        self.assertReason(payload["errors"], "run.json has no mr pin")
        self.write_run(_run_at("Q5"))
        self.assertEqual(self.qa("init-ledger", "--browser-tool", "none")[0], 0)
        code, payload = self.qa("init-ledger", "--browser-tool", "none")
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "qa-ledger.json exists")


def _git(repo: Path, *args: str) -> str:
    identity = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
                "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **identity})
    return done.stdout.strip()


class DiffPlanTests(ReasonAssertions):
    def test_skip_reasons(self):
        cases = {"package-lock.json": "lockfile", "poetry.lock": "lockfile", "web/dist/app.js": "generated",
                 "assets/app.min.js": "generated", "src/a.test.ts": "test", "tests/test_api.py": "test",
                 "cypress/e2e/x.cy.js": "test", "pkg/handler_test.go": "test", "src/form/save.ts": None,
                 "app/models/user.rb": None}
        for path, reason in cases.items():
            with self.subTest(path=path):
                self.assertEqual(skip_reason(path), reason)

    def test_parse_numstat_binary_and_rename(self):
        files = parse_numstat("3\t1\tsrc/a.ts\0-\t-\tlogo.png\0" "2\t0\t\0old.ts\0new.ts\0")
        self.assertEqual([(item.path, item.added, item.lines) for item in files],
                         [("src/a.ts", 3, 4), ("logo.png", None, 0), ("new.ts", 2, 2)])

    def test_local_diff_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            _git(repo, "init", "-q", "-b", "main")
            (repo / "src").mkdir()
            (repo / "src" / "save.ts").write_text("a\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "base")
            base = _git(repo, "rev-parse", "HEAD")
            (repo / "src" / "save.ts").write_text("a\nb\nc\n", encoding="utf-8")
            (repo / "package-lock.json").write_text("{}\n", encoding="utf-8")
            (repo / "src" / "save.test.ts").write_text("t\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "change")
            head = _git(repo, "rev-parse", "HEAD")
            run_dir = repo / "run"
            run_dir.mkdir()
            code, payload = run_qa(["diff-plan", "--run-dir", str(run_dir), "--repo", str(repo), "--base", base,
                                    "--head", head, "--max-lines", "1"])
            self.assertEqual(code, 0, payload)
            self.assertEqual(payload["review"], [{"path": "src/save.ts", "lines": 2, "cut": True}])
            self.assertEqual({item["path"]: item["reason"] for item in payload["skipped"]},
                             {"package-lock.json": "lockfile", "src/save.test.ts": "test"})
            self.assertEqual(payload["argv_prefix"][-2:], [f"{base}...{head}", "--"])
            self.assertTrue((run_dir / "diff-plan.json").is_file())
            code, payload = run_qa(["diff-plan", "--run-dir", str(run_dir), "--repo", str(repo), "--base", base,
                                    "--head", "f" * 40])
            self.assertEqual(code, 2, payload)
            self.assertReason(payload["errors"], "is not available locally")
            code, payload = run_qa(["diff-plan", "--run-dir", str(run_dir), "--repo", str(repo), "--base", "--all",
                                    "--head", head])
            self.assertEqual(code, 3, payload)


_SCRIPT_CALL = re.compile(r"scripts/([a-z0-9_]+\.py)(?: ([a-z][a-z-]*|--[a-z][a-z-]*))?")


class PhaseCardTests(unittest.TestCase):
    """Cards are the per-phase instructions: small, one per phase, every command in the gate command table."""

    def test_one_small_card_per_phase(self):
        folder = SKILL / CARDS
        self.assertEqual(sorted(path.stem for path in folder.glob("*.md")), sorted(PHASE_ORDER))
        for path in folder.glob("*.md"):
            with self.subTest(card=path.name):
                self.assertLessEqual(len(path.read_bytes()), CARD_MAX_BYTES)

    def test_card_commands_exist_in_gate_table(self):
        table = GATE_COMMANDS.read_text(encoding="utf-8")
        for path in sorted((SKILL / CARDS).glob("*.md")):
            for script, first in _SCRIPT_CALL.findall(path.read_text(encoding="utf-8")):
                with self.subTest(card=path.name, script=script, first=first):
                    self.assertTrue((SCRIPTS / script).is_file())
                    self.assertIn(f"`scripts/{script}", table)
                    if first:
                        self.assertIn(first, table)

    def test_next_gate_argv_exist_in_gate_table(self):
        table = GATE_COMMANDS.read_text(encoding="utf-8")
        for script, firsts in gate_scripts().items():
            for first in firsts:
                with self.subTest(script=script, first=first):
                    self.assertTrue((SCRIPTS / script).is_file())
                    self.assertIn(f"`scripts/{script}", table)
                    self.assertIn(first, table)


if __name__ == "__main__":
    unittest.main()
