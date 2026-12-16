#!/usr/bin/env python3
"""Tests for the generic qa-env driver qa_env_auto.py (provider auto) and its run wiring: contract outputs pass
--check-env, run ownership, cache pin, recipe failure signature, down, Q5 validation, cleanup argv, report row.
Offline: temp git repos, fake `docker` on PATH, no network. Every rejection asserts its reason.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from env_fixtures import EnvRepo, git
from qa_common import embeds_run_id
from qa_env_cache import is_validated, recipe_sha256
from qa_env_providers import Call, Context, EnvFailure, Outcome, parse_seed_lines, provider_for
from qa_env_shell import Result
from qa_fixtures import RUN_ID, RUN_NS, run_cleanup_plan, run_gate, write_json
from test_qa_run_cli import _run_at, run_qa

PREFIX = "qa-bot-"


class _AutoCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = EnvRepo(Path(self._tmp.name))
        code, payload = self.env.discover("check")
        self.assertEqual(code, 0, payload)
        self.env.profile()
        self.run = _run_at("Q4", provider="auto", version="0.11.0")
        self.run["env_cache_sha256"] = recipe_sha256(self.env.cache())
        self.env.write_run(self.run)
        self.head = git(self.env.repo, "rev-parse", "HEAD")
        self.outputs = 0

    def tearDown(self):
        self._tmp.cleanup()

    def assertReason(self, text: str, expected: str):
        self.assertIn(expected, text or "")

    def call(self, *args: str, expect: int = 0, **knobs: str) -> dict:
        code, output = self.env.auto(*args, **knobs)
        self.assertEqual(code, expect, output)
        self.outputs += 1
        path = self.env.root / f"{args[0]}-{self.outputs}.json"
        path.write_text(json.dumps(output), encoding="utf-8")
        if expect != 2:
            check, payload = run_gate(["--check-env", str(path), "--run-id", RUN_ID])
            self.assertEqual(check, 0, payload)
        return output

    def up(self, **knobs: str) -> dict:
        return self.call("up", "--run", RUN_ID, "--ref", self.head, **knobs)


class DriverContractTests(_AutoCase):
    def test_up_health_seed_reset_info(self):
        up = self.up()
        ids = [item["id"] for item in up["created_resources"]]
        self.assertIn(f".worktrees/{RUN_NS}", ids)
        self.assertIn(f"{RUN_NS}-web-1", ids)
        self.assertTrue(all(embeds_run_id(item, RUN_ID) for item in ids))
        self.assertEqual([item["name"] for item in up["urls"]], ["app", "api"])
        self.assertTrue(up["urls"][0]["url"].startswith("http://localhost:4"))
        self.assertEqual(up["commit"], self.head)
        worktree = self.env.repo / ".worktrees" / RUN_NS
        override = (worktree / ".nextstage-harness/local/qa-env-override.yml").read_text()
        self.assertIn("container_name: !reset null", override)
        self.assertEqual(git(worktree, "status", "--porcelain"), "", "override + ports file stay git-ignored")
        compose_up = next(call for call in self.env.calls() if "up" in call["argv"])
        self.assertIn("-p", compose_up["argv"])
        self.assertIn(RUN_NS, compose_up["argv"])
        self.assertTrue(compose_up["env"]["API_PORT"].isdigit(), "env-mode port reserved per run")
        self.assertIsNotNone(self.env.cache()["timings"]["up_seconds_last"])
        self.assertEqual(self.env.read_run()["env_cache_sha256"], recipe_sha256(self.env.cache()), "pin intact")

        health = self.call("health", "--run", RUN_ID, expect=1)  # cache http check: nothing listens offline
        self.assertEqual(health["error"], "health check failed")
        self.assertTrue(all(item["ok"] for item in health["checks"] if item["name"].startswith(RUN_NS)))
        seed = self.call("seed", "--run", RUN_ID, "--prefix", PREFIX,
                         FAKE_EXEC_STDOUT=f"user\t{PREFIX}{RUN_ID}\treal\nmigrated 3 tables")
        self.assertEqual(seed["data"], [{"entity": "user", "ref": f"{PREFIX}{RUN_ID}", "data_source": "real"}])
        exec_call = next(call for call in self.env.calls() if "exec" in call["argv"])
        self.assertIn(f"QA_RUN_ID={RUN_ID}", exec_call["argv"])
        self.assertEqual(exec_call["argv"][-4:], ["api", "npm", "run", "db:seed"])
        self.call("reset", "--run", RUN_ID, "--prefix", PREFIX, FAKE_EXEC_STDOUT=f"user\t{PREFIX}{RUN_ID}\treal")
        info = self.call("info", "--run", RUN_ID)
        self.assertEqual(info["commit"], self.head)

    def test_unhealthy_container(self):
        self.up()
        health = self.call("health", "--run", RUN_ID, expect=1, FAKE_HEALTH="starting")
        self.assertTrue(any(not item["ok"] and item["detail"] == "starting" for item in health["checks"]))

    def test_recipe_failure_signature_and_partial_state(self):
        up = self.up(expect=1, FAKE_UP_EXIT="1",
                     FAKE_UP_STDERR="Bind for 0.0.0.0:3000 failed: port is already allocated")
        self.assertTrue(up["error"].startswith("recipe: port_in_use: "), up["error"])
        self.assertIn({"kind": "worktree", "id": f".worktrees/{RUN_NS}"}, up["created_resources"])

    def test_product_failure_has_no_signature(self):
        up = self.up(expect=1, FAKE_UP_EXIT="1", FAKE_UP_STDERR="npm ERR! build script failed")
        self.assertFalse(up["error"].startswith("recipe: "))

    def test_usage(self):
        for args in (("up", "--run", RUN_ID), ("seed", "--run", RUN_ID), ("info", "--run", "bad"),
                     ("up", "--run", RUN_ID, "--ref", "--x"), ("bogus",)):
            with self.subTest(args=args):
                code, output = self.env.auto(*args)
                self.assertEqual((code, output["ok"]), (2, False))

    def test_seed_line_parser(self):
        data, other = parse_seed_lines("a\tqa-1\treal\nb\tqa-2\tmock\nplain log")
        self.assertEqual((len(data), other), (1, ["b\tqa-2\tmock", "plain log"]))


class PinTests(_AutoCase):
    def test_cache_edit_after_q0_refused(self):
        cache = self.env.cache()
        cache["commands"]["seed"]["argv"] = ["npm", "run", "other"]
        self.env.write_cache(cache)
        output = self.up(expect=2)
        self.assertReason(output["error"], "environment cache changed since Q0")
        self.assertFalse(any("up" in call["argv"] for call in self.env.calls()), "nothing started")

    def test_no_run_json_refused(self):
        (self.env.run_dir / "run.json").unlink()
        self.assertReason(self.up(expect=2)["error"], "unreadable")

    def test_old_compose_refused_at_up(self):
        self.assertReason(self.up(expect=2, FAKE_COMPOSE_VERSION="2.20.0")["error"], "2.24.4+ needed")


class DownTests(_AutoCase):
    def manifest(self, up: dict, extra: list[dict] = ()) -> Path:
        run = self.env.read_run()
        run["created_resources"] += [{**item, "created_at": "2026-11-24T12:00:00Z", "created_by_phase": "Q5",
                                      "via": "qa-env"} for item in [*up["created_resources"], *extra]]
        return self.env.write_run(run)

    def test_down_removes_registered_only(self):
        up = self.up()
        manifest = self.manifest(up)
        down = self.call("down", "--run", RUN_ID, "--manifest", str(manifest))
        self.assertEqual(down["failed"], None)
        self.assertEqual(down["removed"][-1], {"kind": "worktree", "id": f".worktrees/{RUN_NS}"})
        self.assertEqual([item["kind"] for item in down["removed"]][0], "container")
        self.assertFalse((self.env.repo / ".worktrees" / RUN_NS).exists())
        state = json.loads((self.env.state / "state.json").read_text())
        self.assertEqual((state["containers"], state["volumes"]), ({}, {}))

    def test_down_refuses_foreign_resource(self):
        up = self.up()
        manifest = self.manifest(up)
        output = self.call("down", "--run", RUN_ID, "--manifest", str(manifest), "--resource", "container:daily-db-1",
                           expect=2)
        self.assertReason(output["error"], "not a qa-env resource in run.json")


class RunWiringTests(_AutoCase):
    def qa(self, *args: str) -> tuple[int, dict]:
        return run_qa([args[0], "--run-dir", str(self.env.run_dir), "--repo", str(self.env.repo), *args[1:]],
                      cwd=self.env.repo)

    def env_json(self, **changes) -> None:
        env = {"provider": "auto", "urls": [{"name": "app", "url": "http://localhost:40000"}], "commit": self.head,
               "mr_commit": self.head, "commit_verified": True, "health": "ok", "checks": [], "data": [],
               "attempts": {"env_reset": 0, "reseed": 0, "rediscover": 0}}
        env.update(changes)
        write_json(self.env.run_dir / "env.json", env)

    def test_q5_passed_validates_cache(self):
        self.env_json()
        self.assertFalse(is_validated(self.env.cache()))
        code, payload = self.qa("phase", "--set", "Q5", "--state", "passed")
        self.assertEqual((code, payload["env_cache"]), (0, "validated"), payload)
        cache = self.env.cache()
        self.assertTrue(is_validated(cache))
        self.assertEqual((cache["validation"]["run_id"], cache["validation"]["commit"]), (RUN_ID, self.head))

    def test_q5_gate_refuses_cache_change_and_count_mismatch(self):
        self.env_json(attempts={"env_reset": 0, "reseed": 0, "rediscover": 1})
        code, payload = self.qa("phase", "--set", "Q5", "--state", "passed")
        self.assertEqual(code, 2)
        self.assertTrue(any("attempts.rediscover 1 != 0" in error for error in payload["errors"]), payload)
        self.env_json()
        cache = self.env.cache()
        cache["urls"] = cache["urls"][:1]
        self.env.write_cache(cache)
        code, payload = self.qa("phase", "--set", "Q5", "--state", "passed")
        self.assertTrue(any("environment cache changed since Q0" in error for error in payload["errors"]), payload)

    def test_run_rules(self):
        run = self.env.read_run()
        del run["env_cache_sha256"]
        path = write_json(self.env.root / "run.json", run)
        code, payload = run_gate(["--check-run", str(path)])
        self.assertEqual(code, 2)
        self.assertTrue(any("/env_cache_sha256: required for provider auto" in e for e in payload["errors"]))
        run = self.env.read_run()
        run["environment"]["provider"] = "script"
        code, payload = run_gate(["--check-run", str(write_json(self.env.root / "run.json", run))])
        self.assertTrue(any("only provider auto pins" in e for e in payload["errors"]))

    def test_cleanup_uses_driver(self):
        run = self.env.read_run()
        run["created_resources"].append({"kind": "container", "id": f"{RUN_NS}-web-1", "created_at":
                                         "2026-11-24T12:00:00Z", "created_by_phase": "Q5", "via": "qa-env"})
        path = self.env.write_run(run)
        code, payload = run_cleanup_plan(["--run", str(path), "--outcome", "leftover"])
        self.assertEqual(code, 0, payload)
        argv = payload["steps"][0]["argv"]
        self.assertEqual((argv[0], Path(argv[1]).name, argv[2]), ("python3", "qa_env_auto.py", "down"))


class _FakeShell:
    def __init__(self, answers: dict):
        self.answers, self.calls = answers, []

    def run(self, argv, cwd=None, env=None, timeout=None):
        self.calls.append(argv)
        return self.answers.get(tuple(argv[1:3]), Result(0, "", ""))


class _FakeHttp:
    def __init__(self, codes: dict, body: str | None = None):
        self.codes, self.text = codes, body

    def status(self, url, timeout=10.0):
        return self.codes.get(url)

    def body(self, url, timeout=20.0):
        return self.text


def _cache(provider: str, **sections) -> dict:
    return {"provider": provider, "compose": None, "fixed_url": None, "slot": None, "urls": [], "health": [],
            "commands": {"seed": None, "reset": None}, **sections}


class OtherProviderTests(unittest.TestCase):
    """fixed_url and slot read only cache data; nothing outside the run namespace is registered."""

    def test_fixed_url(self):
        cache = _cache("fixed_url", fixed_url={"urls": [{"name": "app", "url": "https://qa-1.example.test"}],
                                               "version_url": "https://qa-1.example.test/version"})
        http = _FakeHttp({"https://qa-1.example.test": 200}, body='{ "commit": "abc1234def" }')
        provider = provider_for(Context(Path("."), cache, Call(RUN_ID, "main"), _FakeShell({}), http))
        out = Outcome(RUN_ID)
        provider.health(out)
        provider.info(out)
        self.assertEqual((out.checks[0]["ok"], out.commit, out.created), (True, "abc1234def", []))
        self.assertFalse(provider.remove("container", "x"))
        provider.ctx.http = _FakeHttp({}, body="no commit here")
        with self.assertRaises(EnvFailure):
            provider.info(Outcome(RUN_ID))

    def test_slot(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "scripts").mkdir()
            (repo / "scripts/stack.sh").write_text("#!/bin/sh\n", encoding="utf-8")
            shell = _FakeShell({
                ("resources", RUN_NS): Result(0, f"container\t{RUN_NS}-app\ncontainer\tdaily-db\n", ""),
                ("urls", RUN_NS): Result(0, "app\thttp://localhost:41000\n", ""),
                ("commit", RUN_NS): Result(0, "abc1234\n", ""),
            })
            cache = _cache("slot", slot={"stack": ["scripts/stack.sh"]})
            provider = provider_for(Context(repo, cache, Call(RUN_ID, "main"), shell, _FakeHttp({})))
            out = Outcome(RUN_ID)
            provider.up(out)
        self.assertEqual(out.created, [{"kind": "container", "id": f"{RUN_NS}-app"}])
        self.assertEqual(out.unowned, ["container:daily-db"], "a foreign resource fails the call (driver)")
        self.assertEqual(shell.calls[0][1:], ["create", RUN_NS, "--ref", "main"])
        self.assertTrue(shell.calls[0][0].endswith("scripts/stack.sh"))


if __name__ == "__main__":
    unittest.main()
