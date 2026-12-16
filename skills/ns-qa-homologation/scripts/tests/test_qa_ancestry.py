#!/usr/bin/env python3
"""Tests for qa_commit_ancestry.py and the ledger rule that accepts an ancestry proof (monorepo imports).

Real git, offline: a temp repository with two commits. Stdlib only.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from qa_fixtures import SCRIPTS, base_ledger, run_gate, write_ledger
from qa_fixtures import _run_script

ANCESTRY = SCRIPTS / "qa_commit_ancestry.py"


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          capture_output=True, text=True, check=True)
    return done.stdout.strip()


def _repo(root: Path) -> tuple[Path, str, str]:
    repo = root / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "a.txt").write_text("1", encoding="utf-8")
    _git(repo, "add", "a.txt")
    _git(repo, "commit", "-q", "-m", "one")
    first = _git(repo, "rev-parse", "HEAD")
    (repo / "a.txt").write_text("2", encoding="utf-8")
    _git(repo, "commit", "-q", "-am", "two")
    return repo, first, _git(repo, "rev-parse", "HEAD")


class AncestryTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.repo, self.first, self.second = _repo(self.root)
        self.run_dir = self.root / "run"
        self.run_dir.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def prove(self, mr: str, env: str, *files: str) -> tuple[int, dict]:
        extra = [arg for name in files for arg in ("--mr-file", name)]
        return _run_script(ANCESTRY, ["--run-dir", str(self.run_dir), "--repo", str(self.repo),
                                      "--mr-commit", mr, "--env-commit", env, *extra], None)

    def _proof(self) -> dict:
        return json.loads((self.run_dir / "commit-ancestry.json").read_text(encoding="utf-8"))

    def test_ancestor_writes_proof(self):
        code, payload = self.prove(self.first, self.second, "b.txt")
        self.assertEqual(code, 0, payload)
        proof = self._proof()
        self.assertEqual((proof["mr_commit"], proof["env_commit"], proof["is_ancestor"]), (self.first, self.second, True))
        self.assertEqual((proof["commits_ahead"], proof["retouched_files"]), (1, []))

    def test_ahead_needs_mr_files(self):
        code, payload = self.prove(self.first, self.second)
        self.assertEqual(code, 3, payload)
        self.assertIn("pass --mr-file", payload["errors"][0])
        self.assertFalse((self.run_dir / "commit-ancestry.json").exists())

    def test_mr_file_changed_again_is_recorded(self):
        code, payload = self.prove(self.first, self.second, "a.txt", "b.txt")
        self.assertEqual(code, 0, payload)
        self.assertEqual((self._proof()["commits_ahead"], self._proof()["retouched_files"]), (1, ["a.txt"]))

    def test_same_commit_is_accepted(self):
        self.assertEqual(self.prove(self.second, self.second)[0], 0)

    def test_descendant_is_refused_without_proof(self):
        code, payload = self.prove(self.second, self.first)
        self.assertEqual(code, 2, payload)
        self.assertIn("not an ancestor", payload["errors"][0])
        self.assertFalse((self.run_dir / "commit-ancestry.json").exists())

    def test_unknown_commit_and_bad_input(self):
        code, payload = self.prove("1" * 40, self.second)
        self.assertEqual(code, 2, payload)
        self.assertIn("is not a commit", payload["errors"][0])
        code, payload = self.prove("--option", self.second)
        self.assertEqual(code, 3)


class LedgerAncestryTests(unittest.TestCase):
    def check(self, mr: str, env: str, proof: dict | None) -> dict:
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "run"
            ledger = base_ledger(run_dir)
            ledger["mr"]["commit"], ledger["environment"]["commit"] = mr, env
            path = write_ledger(run_dir, ledger)
            if proof is not None:
                (run_dir / "commit-ancestry.json").write_text(json.dumps(proof), encoding="utf-8")
            code, payload = run_gate(["--check-ledger", str(path)])
            self.assertEqual(code, 0, payload)
            return payload

    PROOF = {"verified_with": "git merge-base --is-ancestor", "mr_commit": "aaa1111", "env_commit": "bbb2222",
             "is_ancestor": True, "at": "2026-11-26T12:00:00Z"}

    def test_proof_unblocks_mismatch(self):
        self.assertFalse(self.check("aaa1111", "bbb2222", self.PROOF)["blocked"])

    def test_mismatch_without_proof_stays_blocked(self):
        self.assertTrue(self.check("aaa1111", "bbb2222", None)["blocked"])

    def test_commit_match_visible(self):
        self.assertEqual(self.check("abc1234", "abc1234", None)["commit"],
                         {"match": "exact", "commits_ahead": 0, "retouched_files": []})
        self.assertEqual(self.check("aaa1111", "bbb2222", dict(self.PROOF, commits_ahead=30))["commit"],
                         {"match": "ancestor", "commits_ahead": 30, "retouched_files": []})
        self.assertEqual(self.check("aaa1111", "bbb2222", None)["commit"]["match"], None)

    def test_retouched_mr_files_cap_the_verdict(self):
        from qa_ledger_rules import CommitMatch
        from qa_policy import QaPolicy
        from qa_verdict_rules import evaluate
        with tempfile.TemporaryDirectory() as tmp:
            ledger = base_ledger(Path(tmp))
        commit = CommitMatch(match="ancestor", commits_ahead=3, retouched_files=("src/save.py",))
        verdict = evaluate(ledger, [], QaPolicy(), commit)
        cap = "deployed build changes MR files again after the MR commit (src/save.py): reworked MR files cap"
        self.assertIn(cap, verdict["caps"])
        self.assertEqual(verdict["commit"], {"match": "ancestor", "commits_ahead": 3, "retouched_files": ["src/save.py"]})
        self.assertNotIn(cap, evaluate(ledger, [], QaPolicy(), CommitMatch(match="ancestor", commits_ahead=3))["caps"])

    def test_proof_for_other_commits_or_not_ancestor_is_ignored(self):
        self.assertTrue(self.check("aaa1111", "ccc3333", self.PROOF)["blocked"])
        self.assertTrue(self.check("aaa1111", "bbb2222", dict(self.PROOF, is_ancestor=False))["blocked"])
        self.assertTrue(self.check("aaa1111", "bbb2222", dict(self.PROOF, verified_with="by hand"))["blocked"])


if __name__ == "__main__":
    unittest.main()
