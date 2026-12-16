#!/usr/bin/env python3
"""Tests for runner rounds on a real git E2E worktree (runs created by 0.9.0): qa_runner.py command (manifest,
argv, lint, worktree base), Q8 record-run round binding, worktree = declared files (git status), record-mr
marker. Stdlib + git only; git is run read-only by the scripts, written only by the fixture.

Every rejection asserts its specific reason.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from qa_fixtures import (
    E2E_SPEC,
    MR_URL,
    SCRIPTS,
    _run_script,
    assertion_record,
    round_manifest,
    sha256_bytes,
    write_json,
    write_manifest,
)
from qa_rounds import specs_sha256  # noqa: E402  (qa_fixtures puts scripts/ on sys.path)
from qa_runner import runner_argv  # noqa: E402
from test_qa_automation import SPEC_OK, WT, _AutomationRepo, _junit

RUNNER = SCRIPTS / "qa_runner.py"
APP_URL = "http://localhost:8080"
_GIT_ID = ["-c", "user.name=fixture", "-c", "user.email=fixture@example.test"]


def _git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *_GIT_ID, "-C", str(cwd), *args], capture_output=True, text=True, check=True)
    return done.stdout.strip()


@unittest.skipUnless(shutil.which("git"), "git required")
class _RealWorktree(_AutomationRepo):
    """_AutomationRepo with a real E2E repo (e2e/, origin/main = HEAD), a linked worktree from it, and a run created
    by 0.9.0 whose Q6 round (results/run-1/) is bound to a manifest on that commit."""

    def make_worktree(self) -> None:
        repo = self.root / "e2e"
        (repo / "cypress" / "e2e").mkdir(parents=True)
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".worktrees/\n", encoding="utf-8")
        (repo / "cypress" / "e2e" / "existing.cy.ts").write_text(SPEC_OK, encoding="utf-8")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "base")
        _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        _git(repo, "worktree", "add", "-q", "--detach", WT, "origin/main")
        self.head = _git(repo, "rev-parse", "HEAD")

    def run_mutate(self, run: dict) -> None:
        super().run_mutate(run)
        run.update(skill_version="0.9.0", mr={"ref": "group/app!9", "head_sha": "abc1234"})

    def ledger_mutate(self, ledger: dict, run_dir: Path) -> None:
        """Publishable ledger as a 0.9.0 run records it: round folder + manifest, scoped tags, assertion record."""
        junit = b'<testsuite name="records"><testcase name="save stores the record @42:S-1 @42:AC-1"/></testsuite>'
        (run_dir / "results" / "run-1").mkdir(parents=True)
        (run_dir / "results" / "run-1" / "junit-a.xml").write_bytes(junit)
        (run_dir / "results" / "run-1.xml").unlink()
        manifest = round_manifest("results/run-1/", [{"path": E2E_SPEC, "sha256": sha256_bytes(SPEC_OK.encode())}],
                                  base_url=APP_URL, commit=self.head)
        write_manifest(run_dir, manifest)
        record = (json.dumps(assertion_record(True, observed="the record is listed"), indent=2) + "\n").encode()
        (run_dir / "evidence" / "S-2-02-list.json").write_bytes(record)
        first, second = ledger["scenarios"]
        first["history"][0].update(source="results/run-1/", target_url=APP_URL,
                                   spec_sha256=specs_sha256(manifest["specs"]))
        first["evidence"][0] = {"kind": "junit", "path": "results/run-1/junit-a.xml", "sha256": sha256_bytes(junit)}
        second["evidence"].append({"kind": "assertion", "path": "evidence/S-2-02-list.json",
                                   "sha256": sha256_bytes(record)})
        ledger["adherence"][0]["cites"] = [{"kind": "junit_case", "ref": "results/run-1/"}]
        ledger["environment"]["url"] = APP_URL
        ledger["e2e_commit"] = self.head
        write_json(run_dir / "env.json", {"urls": [{"name": "app", "url": APP_URL}]})

    def runner(self, *args: str) -> tuple[int, dict]:
        code, payload = _run_script(RUNNER, ["command", "--run-dir", str(self.run_dir), "--profile",
                                             str(self.profile), "--repo", str(self.root), *args], self.root)
        self.assertIn(code, (0, 2, 3), payload)
        return code, payload

    def round_report(self, folder: str, *cases: tuple[str, str]) -> None:
        target = self.run_dir / folder
        target.mkdir(parents=True, exist_ok=True)
        self.reports += 1
        text = _junit(*cases).replace("<testsuite ", f'<testsuite timestamp="2026-11-24T10:{self.reports:02d}:00" ', 1)
        (target / "junit-a.xml").write_text(text, encoding="utf-8")


class RunnerCommandTests(_RealWorktree):
    def test_manifest_and_argv(self):
        code, payload = self.runner("--spec", E2E_SPEC, "--reused", E2E_SPEC)
        self.assertEqual(code, 0, payload)
        self.assertEqual((payload["round"], payload["results"], payload["e2e_commit"]), ("run-2", "results/run-2/", self.head))
        argv, env = payload["argv"], payload["env"]
        self.assertEqual(argv[:5], ["npx", "playwright", "test", E2E_SPEC, "--retries=0"])
        self.assertTrue(env["PLAYWRIGHT_JUNIT_OUTPUT_NAME"].endswith("results/run-2/junit.xml"))
        self.assertEqual((env["BASE_URL"], env["PLAYWRIGHT_BASE_URL"]), (APP_URL, APP_URL))
        # declared-spec credit needs the case file: Playwright writes it only when asked, relative to the E2E root
        self.assertEqual(env["PLAYWRIGHT_JUNIT_ADD_FILE_ATTRIBUTE"], "1")
        self.assertTrue(Path(env["PLAYWRIGHT_JUNIT_FILE_ROOT"]).is_dir())
        self.assertEqual(payload["env"]["QA_RUN_ID"], "42-20261124T1200Z")
        manifest = json.loads((self.run_dir / payload["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["specs"][0]["reused"], True)
        self.assertTrue((self.run_dir / "raw" / "specs" / "results-run-2" / E2E_SPEC).is_file())
        code, second = self.runner("--spec", E2E_SPEC)
        self.assertEqual((code, second["round"]), (0, "run-3"), second)

    def test_new_spec_without_assertion_refused_reused_warns(self):
        self.write_spec("describe('s', () => {\n  it('saves @42:S-1 @42:AC-1', () => { cy.visit('/x') })\n})\n")
        code, payload = self.runner("--spec", E2E_SPEC)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], f"lint {E2E_SPEC}:2 no-assertion")
        code, payload = self.runner("--spec", E2E_SPEC, "--reused", E2E_SPEC)
        self.assertEqual(code, 0, payload)
        manifest = json.loads((self.run_dir / payload["manifest"]).read_text(encoding="utf-8"))
        self.assertEqual(manifest["specs"][0]["assertions"], "missing")

    def test_result_rules_block_reused_specs(self):
        self.write_spec("describe('s', { retries: 2 }, () => {\n  it('a @42:S-1', () => { cy.get('@a').should('exist') })\n})\n")
        code, payload = self.runner("--spec", E2E_SPEC, "--reused", E2E_SPEC)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], f"lint {E2E_SPEC}:1 in-spec-retries")

    def test_target_must_be_run_environment(self):
        write_json(self.run_dir / "env.json", {"urls": [{"name": "app", "url": "http://other:9000"}]})
        code, payload = self.runner("--spec", E2E_SPEC)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "differs from env.json app http://other:9000")

    def test_worktree_must_start_at_base_and_stay(self):
        repo = self.root / "e2e"
        (repo / "x.txt").write_text("x", encoding="utf-8")
        _git(repo, "add", "x.txt")
        _git(repo, "commit", "-q", "-m", "newer")
        _git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
        self.assertEqual(self.runner("--spec", E2E_SPEC)[0], 0)  # later round: same commit as round 1, base moved on
        _git(self.worktree, "checkout", "-q", "--detach", "origin/main")
        code, payload = self.runner("--spec", E2E_SPEC)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "moved since the first round")
        shutil.rmtree(self.run_dir / "runner")
        _git(self.worktree, "checkout", "-q", "--detach", self.head)
        code, payload = self.runner("--spec", E2E_SPEC)
        self.assertEqual(code, 2, payload)
        self.assertReason(payload["errors"], "is not origin/main")


class ReportV09Tests(_RealWorktree):
    def test_render_shows_rounds_and_check_agrees(self):
        report = SCRIPTS / "qa_report.py"
        argv = ["--run-dir", str(self.run_dir), "--profile", str(self.profile)]
        code, payload = _run_script(report, ["render", *argv], self.root)
        self.assertEqual(code, 0, payload)
        text = (self.run_dir / "report.md").read_text(encoding="utf-8")
        self.assertIn("Runner rounds (1)", text)
        self.assertIn(self.head, text)
        code, payload = _run_script(report, ["check", *argv], self.root)
        self.assertEqual(code, 0, payload)

class RunnerArgvTests(unittest.TestCase):
    def test_cypress_argv(self):
        argv, env = runner_argv("cypress", ["a.cy.ts", "b.cy.ts"], APP_URL, Path("/r/results/run-1"), Path("/r/raw/x"),
                                Path("/r/e2e"))
        self.assertEqual(argv[:5], ["npx", "cypress", "run", "--spec", "a.cy.ts,b.cy.ts"])
        self.assertEqual(argv[6], f"retries=0,baseUrl={APP_URL},screenshotsFolder=/r/raw/x/screenshots,"
                                  "videosFolder=/r/raw/x/videos")
        self.assertEqual(argv[-1], "mochaFile=/r/results/run-1/junit-[hash].xml")
        self.assertEqual(env, {"CYPRESS_BASE_URL": APP_URL})


class AutomationV09Tests(_RealWorktree):
    def q8_round(self, outcome: str = "pass") -> str:
        code, payload = self.runner("--phase", "Q8", "--spec", E2E_SPEC)
        self.assertEqual(code, 0, payload)
        self.round_report(payload["results"], ("stores the record @42:S-1 @42:AC-1", outcome))
        return payload["results"]

    def test_round_folder_with_manifest_required(self):
        self.ok("plan", "--title", "Save form")
        self.ok("specs", "--spec", E2E_SPEC)
        self.refused("no Q8 round manifest", "record-run", "--junit", self.report(("stores @42:S-1", "pass")))
        first = self.q8_round()
        self.assertTrue(self.ok("record-run", "--junit", first)["green"])
        copy = self.run_dir / "automation" / "run-9"
        copy.mkdir()
        (copy / "junit-a.xml").write_bytes((self.run_dir / first / "junit-a.xml").read_bytes() + b"\n")
        self.refused("same content", "record-run", "--junit", "automation/run-9/")

    def test_bare_tags_never_credit(self):
        self.ok("plan", "--title", "Save form")
        self.ok("specs", "--spec", E2E_SPEC)
        code, payload = self.runner("--phase", "Q8", "--spec", E2E_SPEC)
        self.round_report(payload["results"], ("stores the record @S-1 @AC-1", "pass"))
        self.refused("tag @42:S-n", "record-run", "--junit", payload["results"])

    def test_worktree_changes_equal_declared_files(self):
        self.ok("plan", "--title", "Save form")
        helper = "cypress/support/commands.ts"
        (self.worktree / "cypress" / "support").mkdir(parents=True)
        self.write_spec("Cypress.Commands.add('x', () => {})\n", helper)
        self.refused(f"worktree changes {helper}, not a declared spec", "specs", "--spec", E2E_SPEC)
        self.ok("specs", "--spec", E2E_SPEC, "--spec", helper)
        (self.worktree / "cypress" / "e2e" / "existing.cy.ts").unlink()
        self.refused("worktree deletes cypress/e2e/existing.cy.ts", "specs", "--spec", E2E_SPEC, "--spec", helper)

    def test_record_mr_refuses_other_run_marker(self):
        self.to_v09_push()
        other = self.run_dir / "other.md"
        other.write_text("<!-- ns-qa:run=42-20261101T0900Z;kind=e2e -->\nold MR\n", encoding="utf-8")
        self.refused("marker of run(s) 42-20261101T0900Z", "record-mr", "--iid", "5", "--url", MR_URL,
                     "--mr-description", str(other))
        other.write_text("no marker\n", encoding="utf-8")
        self.refused("no ns-qa run marker", "record-mr", "--iid", "5", "--url", MR_URL, "--mr-description", str(other))
        self.ok("record-mr", "--iid", "5", "--url", MR_URL, *self.mr_file())

    def to_v09_push(self) -> None:
        self.ok("plan", "--title", "Save form")
        self.ok("specs", "--spec", E2E_SPEC)
        for _ in range(2):
            self.ok("record-run", "--junit", self.q8_round())
        self.ok("record-review", "--verdict", "Approved", "--score", "10")
        self.ok("commit", "--subject", "cover form save")
        self.ok("record-commit", "--sha", "a" * 40)
        self.ok("record-push")


if __name__ == "__main__":
    unittest.main()
