#!/usr/bin/env python3
"""Tests for environment discovery (provider auto): compose facts, inventory, recipe, cache, CLI, Q0 cap.
Offline: temp git repos, fake `docker` on PATH (fake_docker.py), no network. Every rejection asserts its reason.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from env_fixtures import DB_SECRET, EnvRepo, git
from qa_common import InvalidInput, Rejected
from qa_env_cache import ensure_ignored, is_validated, problems, recipe_sha256, validated
from qa_env_compose import EPHEMERAL, ENV, FIXED, classify_role, failure_signature, override_yaml, parse_config
from qa_env_inventory import changed_sources, command_candidates, compose_files
from qa_env_recipe import DiscoveryInput, build, diff, parse_answer
from qa_env_shell import Shell
from qa_fixtures import RUN_ID, run_gate

STAMP = "2026-12-10T12:00:00Z"


class ReasonCase(unittest.TestCase):
    def assertReason(self, errors: list[str], expected: str):
        self.assertTrue(any(expected in error for error in errors), f"{expected!r} not in {errors}")


class ComposeFactsTests(ReasonCase):
    def test_port_modes(self):
        facts = parse_config({"services": {"web": {"ports": [
            "3000", "${API_PORT:-8080}:8080", "127.0.0.1:5432:5432/tcp", 9000,
            {"target": 4000, "published": "4000", "protocol": "udp"}, {"target": 5000}]}}})
        ports = [(port.container, port.mode, port.protocol, port.variable) for port in facts.services[0].ports]
        self.assertEqual(ports, [(3000, EPHEMERAL, "tcp", None), (8080, ENV, "tcp", "API_PORT"),
                                 (5432, FIXED, "tcp", None), (9000, EPHEMERAL, "tcp", None),
                                 (4000, FIXED, "udp", None), (5000, EPHEMERAL, "tcp", None)])

    def test_unusable_port_is_a_problem_not_a_guess(self):
        facts = parse_config({"services": {"web": {"ports": ["${WEB_PORT}"]}}})
        self.assertEqual(facts.services[0].ports, [])
        self.assertReason(facts.problems, "container port '${WEB_PORT}' is not a number")

    def test_roles(self):
        cases = {("db", "postgres:16", False, False): "database", ("cache", None, False, False): "cache",
                 ("store", "redis:7", True, False): "cache", ("queue-worker", None, False, True): "worker",
                 ("backend", None, True, True): "api", ("web", None, True, True): "frontend",
                 ("mail", "mailpit/mailpit", True, False): "other", ("thing", None, True, True): "other"}
        for (name, image, ports, build_), role in cases.items():
            with self.subTest(name=name):
                self.assertEqual(classify_role(name, image, ports, build_), role)

    def test_environment_values_never_kept(self):
        facts = parse_config({"services": {"db": {"image": "postgres", "environment": {"PASS": DB_SECRET},
                                                  "env_file": [".env"]}}})
        self.assertNotIn(DB_SECRET, json.dumps([item.as_dict() for item in facts.services]))

    def test_shared_externals(self):
        facts = parse_config({"services": {}, "volumes": {"a": {"external": True}, "b": {}},
                              "networks": {"n": {"external": True, "name": "corp"}}})
        self.assertEqual(facts.shared, [{"kind": "volume", "name": "a"}, {"kind": "network", "name": "corp"}])

    def test_override_isolates_fixed_ports_and_names(self):
        facts = parse_config({"services": {
            "web": {"ports": ["3000:3000", "${X_PORT}:9229"], "container_name": "shop-web"},
            "api": {"ports": ["8080"]}}})
        text = override_yaml(facts)
        self.assertIn('    ports: !override\n      - "3000/tcp"\n      - "${X_PORT}:9229/tcp"', text)
        self.assertIn("    container_name: !reset null", text)
        self.assertNotIn("api:", text)
        self.assertIsNone(override_yaml(parse_config({"services": {"api": {"ports": ["8080"]}}})))

    def test_failure_signatures(self):
        cases = {"Bind for 0.0.0.0:3000 failed: port is already allocated": "port_in_use",
                 "no such service: web": "unknown_service",
                 "unable to prepare context: path \"./front\" not found": "missing_file",
                 "yaml: unknown tag !override": "override_refused",
                 "services.web Additional property foo is not allowed": "invalid_compose",
                 "npm ERR! test failed in app code": None}
        for stderr, expected in cases.items():
            with self.subTest(stderr=stderr):
                self.assertEqual(failure_signature(stderr), expected)


class InventoryTests(ReasonCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name: str, text: str) -> None:
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_compose_default_override_and_variants(self):
        for name in ("docker-compose.yml", "docker-compose.override.yml", "docker-compose.prod.yml"):
            self.write(name, "services: {}\n")
        self.assertEqual(compose_files(self.repo), (["docker-compose.yml", "docker-compose.override.yml"],
                                                    ["docker-compose.prod.yml"]))

    def test_command_candidates(self):
        self.write("package.json", '{"scripts": {"db:seed": "x", "dev": "y", "db:reset": "z"}}')
        self.write("pnpm-lock.yaml", "")
        self.write("api/Makefile", "seed:\n\techo\nbuild:\n\techo\n")
        self.write("api/artisan", "#!/usr/bin/env php\n")
        found = {(item.kind, " ".join(item.argv), item.directory)
                 for item in command_candidates(self.repo, [".", "api"])}
        self.assertEqual(found, {("seed", "pnpm run db:seed", "."), ("reset", "pnpm run db:reset", "."),
                                 ("seed", "make seed", "api"), ("seed", "php artisan db:seed", "api"),
                                 ("reset", "php artisan migrate:fresh --seed", "api")})

    def test_changed_sources(self):
        self.write("docker-compose.yml", "services: {}\n")
        self.write("package.json", '{"name": "a", "scripts": {"db:seed": "x"}}')
        from qa_env_inventory import fingerprint
        recorded = fingerprint(self.repo, ["docker-compose.yml"], ["."], [])
        self.assertEqual(changed_sources(self.repo, recorded), [])
        self.write("package.json", '{"name": "b", "scripts": {"db:seed": "x"}}')
        self.assertEqual(changed_sources(self.repo, recorded), [], "only the scripts table counts")
        self.write("package.json", '{"scripts": {"db:seed": "y"}}')
        self.write("Makefile", "seed:\n")
        self.assertEqual(changed_sources(self.repo, recorded), ["Makefile", "package.json#scripts"])


def _inputs(model: dict, **changes) -> DiscoveryInput:
    base = dict(compose_files=["docker-compose.yml"], compose_variants=[], facts=parse_config(model),
                compose_texts={"docker-compose.yml": "services:\n  api:\n    test: /health\n"}, candidates=[],
                contexts={}, fingerprint=[], tools="2.29.1", answers=[], now=STAMP)
    base.update(changes)
    return DiscoveryInput(**base)


class RecipeTests(ReasonCase):
    TWO_FRONTENDS = {"services": {"web": {"ports": ["3000"]}, "admin-ui": {"ports": ["3001"]}}}

    def test_ambiguous_entry_point_is_unresolved_then_answered(self):
        cache = build(_inputs(self.TWO_FRONTENDS))
        self.assertEqual([(item["key"], item["candidates"]) for item in cache["unresolved"]],
                         [("urls.app", ["admin-ui", "web"])])
        answer = {"key": "urls.app", "value": parse_answer("urls.app", '"web"'), "at": STAMP}
        cache = build(_inputs(self.TWO_FRONTENDS, answers=[answer]))
        self.assertEqual(cache["unresolved"], [])
        self.assertEqual(cache["urls"], [{"name": "app", "service": "web", "port": 3000}])

    def test_stale_answer_asks_again(self):
        answer = {"key": "urls.app", "value": "gone-service", "at": STAMP}
        cache = build(_inputs(self.TWO_FRONTENDS, answers=[answer]))
        self.assertEqual(cache["unresolved"][0]["key"], "urls.app")

    def test_no_compose_asks_provider(self):
        cache = build(_inputs({}, compose_files=[], facts=None))
        self.assertEqual((cache["provider"], cache["unresolved"][0]["key"]), (None, "provider"))
        cache = build(_inputs({}, compose_files=[], compose_variants=["compose.prod.yml"], facts=None))
        self.assertEqual(cache["unresolved"][0]["key"], "compose.files")

    def test_several_seed_candidates_unresolved(self):
        from qa_env_inventory import Candidate
        candidates = [Candidate("seed", ("npm", "run", "db:seed"), ".", "package.json:3"),
                      Candidate("seed", ("make", "seed"), ".", "Makefile:1")]
        cache = build(_inputs(self.TWO_FRONTENDS, candidates=candidates))
        item = next(item for item in cache["unresolved"] if item["key"] == "commands.seed")
        self.assertEqual(item["candidates"], ["npm run db:seed", "make seed"])

    def test_answer_shapes_refused(self):
        cases = {("provider", '"docker"'): "provider answer", ("urls.app", "web"): "--value must be JSON",
                 ("commands.seed", '{"argv": "npm run x"}'): "argv must be a non-empty JSON array",
                 ("fixed_url", '{"urls": [{"name": "app", "url": "https://u:p@host"}], "version_url": "https://h"}'):
                     "no user:password", ("secret", '"x"'): "unknown answer key"}
        for (key, value), reason in cases.items():
            with self.subTest(key=key), self.assertRaises(Rejected) as caught:
                parse_answer(key, value)
            self.assertReason(caught.exception.errors, reason)

    def test_diff_lists_recipe_changes_only(self):
        old = build(_inputs(self.TWO_FRONTENDS))
        new = build(_inputs({"services": {"web": {"ports": ["3000"]}}}, now="2026-12-11T00:00:00Z"))
        paths = [item["path"] for item in diff(old, new)]
        self.assertIn("compose.services", paths)
        self.assertNotIn("created_at", paths)


class CacheRuleTests(ReasonCase):
    def cache(self) -> dict:
        return build(_inputs({"services": {"web": {"ports": ["3000"]}}}))

    def test_valid_cache(self):
        self.assertEqual(problems(self.cache()), [])

    def test_program_allowlist_and_service(self):
        cache = self.cache()
        cache["commands"]["seed"] = {"argv": ["bash", "-c", "x"], "service": None, "source": "answer"}
        cache["commands"]["reset"] = {"argv": ["npm", "run", "x"], "service": "ghost", "source": "answer"}
        errors = problems(cache)
        self.assertReason(errors, "commands.seed: program 'bash' not allowed")
        self.assertReason(errors, "commands.reset: service ghost not in compose services")
        cache["commands"] = {"seed": {"argv": ["scripts/seed.sh"], "service": None, "source": "answer"}, "reset": None}
        self.assertEqual(problems(cache), [])

    def test_secret_never_cached(self):
        cache = self.cache()
        cache["commands"]["seed"] = {"argv": ["npm", "run", "seed", "--", "password=hunter2hunter2"],
                                     "service": None, "source": "answer"}
        self.assertReason(problems(cache), "would hold a secret (credential assignment")

    def test_recipe_hash_and_validation(self):
        cache = self.cache()
        proven = validated(cache, RUN_ID, "abc1234", STAMP)
        self.assertEqual(recipe_sha256(proven), recipe_sha256(cache))
        self.assertTrue(is_validated(proven))
        proven["timings"] = {"up_seconds_last": 99}
        self.assertTrue(is_validated(proven), "timings are not part of the recipe")
        proven["urls"] = []
        self.assertFalse(is_validated(proven), "a recipe edit drops the proof")


class IgnoreTests(ReasonCase):
    def test_exclude_added_once_and_seen_from_linked_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            git(repo, "init", "-q")
            git(repo, "-c", "user.email=a@b.c", "-c", "user.name=a", "commit", "-q", "--allow-empty", "-m", "i")
            self.assertTrue(ensure_ignored(repo, Shell()))
            self.assertFalse(ensure_ignored(repo, Shell()))
            exclude = (repo / ".git/info/exclude").read_text()
            self.assertEqual(exclude.count("/.nextstage-harness/local/"), 1)
            git(repo, "worktree", "add", "-q", "--detach", str(Path(tmp) / "wt"))
            self.assertFalse(ensure_ignored(Path(tmp) / "wt", Shell()), "common git dir rule applies to worktrees")
            self.assertEqual(git(repo, "status", "--porcelain"), "")

    def test_not_a_git_repo(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(InvalidInput) as caught:
            ensure_ignored(Path(tmp), Shell())
        self.assertReason(caught.exception.errors, "not a git repository")


class DiscoverCliTests(ReasonCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = EnvRepo(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def test_first_check_discovers_then_fresh(self):
        code, payload = self.env.discover("check")
        self.assertEqual((code, payload["status"], payload["provider"], payload["unresolved"]),
                         (0, "discovered", "compose", []), payload)
        cache = self.env.cache()
        self.assertEqual(cache["urls"], [{"name": "app", "service": "web", "port": 3000},
                                         {"name": "api", "service": "api", "port": 8080}])
        self.assertEqual(cache["commands"]["seed"]["service"], "api")
        self.assertEqual(cache["compose"]["shared"], [{"kind": "volume", "name": "team-shared"}])
        self.assertTrue(cache["compose"]["override"]["needed"])
        self.assertNotIn(DB_SECRET, json.dumps(cache))
        self.assertEqual(git(self.env.repo, "status", "--porcelain"), "", "cache never shows up in git")
        argv = [call["argv"] for call in self.env.calls()]
        self.assertTrue(all(item[:2] == ["compose", "version"] or "config" in item for item in argv),
                        f"read-only docker calls only: {argv}")
        self.assertIn("--no-interpolate", next(item for item in argv if "config" in item))
        code, payload = self.env.discover("check")
        self.assertEqual((code, payload["status"]), (0, "fresh"))

    def test_changed_source_rediscovers_keeping_answers(self):
        self.env.discover("check")
        code, payload = self.env.discover("answer", "--key", "services.db.role", "--value", '"other"')
        self.assertEqual(code, 0, payload)
        (self.env.repo / "package.json").write_text('{"scripts": {"seed": "x"}}', encoding="utf-8")
        code, payload = self.env.discover("check")
        self.assertEqual((code, payload["status"], payload["sources_changed"]),
                         (0, "rediscovered", ["package.json#scripts"]))
        cache = self.env.cache()
        self.assertEqual(cache["commands"]["seed"]["argv"], ["npm", "run", "seed"])
        self.assertIsNone(cache["commands"]["reset"])
        self.assertEqual(next(s["role"] for s in cache["compose"]["services"] if s["name"] == "db"), "other")

    def test_compose_version_change_is_stale(self):
        self.env.discover("check")
        code, payload = self.env.discover("check", FAKE_COMPOSE_VERSION="2.30.0")
        self.assertEqual((code, payload["sources_changed"]), (0, ["docker compose version"]))

    def test_old_compose_refused_when_override_needed(self):
        code, payload = self.env.discover("check", FAKE_COMPOSE_VERSION="2.20.0")
        self.assertEqual(code, 2)
        self.assertReason(payload["errors"], "update Docker Compose to 2.24.4+")

    def test_plain_errors_for_docker_problems(self):
        code, payload = self.env.discover("check", FAKE_CONFIG_FAIL="env file /x/.env not found")
        self.assertEqual(code, 3)
        self.assertReason(payload["errors"], "docker compose config failed: env file /x/.env not found")
        code, payload = self.env.discover("check", PATH="/nonexistent")
        self.assertEqual(code, 3)
        self.assertReason(payload["errors"], "docker not found")

    def test_bad_answer_refused(self):
        self.env.discover("check")
        code, payload = self.env.discover("answer", "--key", "commands.seed", "--value",
                                          '{"argv": ["curl", "http://x"], "service": null}')
        self.assertEqual(code, 2)
        self.assertReason(payload["errors"], "program 'curl' not allowed")


class ProfileCapTests(ReasonCase):
    """--check-profile, provider auto: cache missing / stale / unresolved -> exit 3; not validated -> L1 cap."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = EnvRepo(Path(self._tmp.name))

    def tearDown(self):
        self._tmp.cleanup()

    def check(self, level: str = "L2") -> tuple[int, dict]:
        profile = self.env.profile(level, {'pii_fields: ["filled-': 'pii_fields: ["#x-'})
        return run_gate(["--check-profile", str(profile), "--repo", str(self.env.repo)])

    def test_cache_missing(self):
        code, payload = self.check()
        self.assertEqual(code, 3)
        self.assertReason(payload["errors"], "no environment cache .nextstage-harness/local/qa-env.json")

    def test_unvalidated_caps_then_validated_lifts(self):
        self.env.discover("check")
        code, payload = self.check()
        self.assertEqual((code, payload["autonomy_effective"]), (0, "L1"), payload)
        self.assertReason(payload["autonomy_caps"], "environment recipe not yet proven")
        self.assertEqual(payload["env_cache_sha256"], recipe_sha256(self.env.cache()))
        self.env.write_cache(validated(self.env.cache(), RUN_ID, "abc1234", STAMP))
        code, payload = self.check()
        self.assertEqual((code, payload["autonomy_effective"], payload["autonomy_caps"]), (0, "L2", []))

    def test_stale_and_unresolved_refused(self):
        self.env.discover("check")
        (self.env.repo / "docker-compose.yml").write_text("services: {}\n", encoding="utf-8")
        code, payload = self.check()
        self.assertEqual(code, 3)
        self.assertReason(payload["errors"], "environment cache stale (changed: docker-compose.yml)")
        cache = self.env.cache()
        cache["unresolved"] = [{"key": "urls.app", "question": "q", "candidates": [], "sources": []}]
        cache["fingerprint"]["files"] = []
        self.env.write_cache(cache)
        code, payload = self.check()
        self.assertReason(payload["errors"], "unresolved item(s) urls.app")

    def test_own_script_takes_priority(self):
        self.env.discover("check")
        (self.env.repo / "scripts").mkdir()
        (self.env.repo / "scripts/qa-env.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        profile = self.env.profile("L1", {"  # script: none": "  script: scripts/qa-env.sh"})
        code, payload = run_gate(["--check-profile", str(profile), "--repo", str(self.env.repo)])
        self.assertEqual(code, 3)
        self.assertReason(payload["errors"], "takes priority over the generic driver")


def _failed_up(error: str) -> dict:
    return {"contract_version": 1, "command": "up", "run_id": RUN_ID, "ok": False, "error": error, "urls": [],
            "commit": None, "created_resources": []}


class RediscoverTests(ReasonCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.env = EnvRepo(Path(self._tmp.name))
        self.env.discover("check")
        self.env.profile()
        from test_qa_run_cli import _run_at
        run = _run_at("Q4", provider="auto", version="0.11.0")
        run["env_cache_sha256"] = recipe_sha256(self.env.cache())
        self.env.write_run(run)

    def tearDown(self):
        self._tmp.cleanup()

    def rediscover(self, error: str) -> tuple[int, dict]:
        output = self.env.run_dir / "env" / "up-1.json"
        output.parent.mkdir(exist_ok=True)
        output.write_text(json.dumps(_failed_up(error)), encoding="utf-8")
        return self.env.discover("rediscover", "--run-dir", str(self.env.run_dir), "--up-output", str(output))

    def test_product_failure_goes_to_env_triage(self):
        code, payload = self.rediscover("docker compose up failed: npm ERR!")
        self.assertEqual((code, payload["action"]), (0, "env_failure"))
        self.assertNotIn("rediscover", self.env.read_run()["environment"])

    def test_recipe_failure_rediscovers_once(self):
        model = json.loads(self.env.model_file.read_text())
        del model["services"]["web"]["ports"]
        model["services"]["web"]["ports"] = ["3000"]
        self.env.set_model(model)
        code, payload = self.rediscover("recipe: port_in_use: docker compose up failed: port is already allocated")
        self.assertEqual((code, payload["action"]), (0, "retry_up"), payload)
        run = self.env.read_run()
        self.assertEqual(run["env_cache_sha256"], recipe_sha256(self.env.cache()), "run re-pinned to the new recipe")
        self.assertEqual(run["environment"]["rediscover"]["signature"], "port_in_use")
        self.assertIn("compose.services", [item["path"] for item in run["environment"]["rediscover"]["changed"]])
        code, payload = self.rediscover("recipe: port_in_use: again")
        self.assertEqual((code, payload["action"]), (0, "blocked"))
        self.assertReason([payload["reason"]], "environment recipe needs review")

    def test_only_failed_up_output(self):
        output = self.env.run_dir / "ok.json"
        output.write_text(json.dumps({**_failed_up("x"), "ok": True}), encoding="utf-8")
        code, payload = self.env.discover("rediscover", "--run-dir", str(self.env.run_dir), "--up-output", str(output))
        self.assertEqual(code, 2)
        self.assertReason(payload["errors"], "saved stdout of a failed")


if __name__ == "__main__":
    unittest.main()
