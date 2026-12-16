#!/usr/bin/env python3
"""Environment discovery for environment.provider auto: writes the local cache, never starts anything. Stdlib only.

Subcommands (all: [--repo .]):
  check       Q0: cache fresh (fingerprinted sources + Compose version unchanged) -> nothing written; missing ->
              discover; stale -> rediscover (answers kept). Prints status, recipe_sha256, validated, unresolved[]
  discover    forced full rediscovery ("rediscover the QA environment"); answers kept while they fit
  answer      --key KEY --value JSON: records one answer to an unresolved item, then rediscovers
  rediscover  --run-dir RUN_DIR --up-output FILE: Q5, after `qa_env_auto.py up` failed. Recipe signature + first
              time in the run -> rediscover, re-pin run.json env_cache_sha256, action retry_up; else env_failure
              (ENV triage) or blocked (environment recipe needs review)
Only read-only Docker calls: `docker compose version`, `docker compose config --no-interpolate --format json`.

Exit codes (1 never returned by design):
  0  done (unresolved items may remain: --check-profile refuses them)
  2  refused: cache rule (secret, program), Compose too old for the needed override, run.json rule, bad answer
  3  invalid input: docker missing, compose config failed, not a git repo, unreadable file, bad usage
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "env-discover", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import RUN_FILE, TEMPLATES, read_json  # noqa: E402
from qa_common import InvalidInput, Rejected, utc_timestamp, write_json_atomic  # noqa: E402
from qa_env_cache import is_validated, load, recipe_sha256, save  # noqa: E402
from qa_env_compose import MIN_OVERRIDE_VERSION, RECIPE_PREFIX, parse_config, version_tuple  # noqa: E402
from qa_env_inventory import (  # noqa: E402
    changed_sources,
    command_candidates,
    compose_files,
    dockerfile_path,
    fingerprint,
    relative_dir,
)
from qa_env_recipe import DiscoveryInput, build, diff, parse_answer, with_answer  # noqa: E402
from qa_env_shell import Compose, Shell, compose_version  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_run_rules import AUTO_PROVIDER, check_run  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
RETRY_UP, ENV_FAILURE, BLOCKED = "retry_up", "env_failure", "blocked"
NEEDS_REVIEW = "environment recipe needs review"


class Discovery:
    """Inventory + read-only compose resolution + recipe build for one repo."""

    def __init__(self, repo: Path, shell: Shell):
        self.repo = repo
        self.shell = shell
        self.notes: list[str] = []

    def _files(self, answers: list[dict]) -> tuple[list[str], list[str]]:
        default, variants = compose_files(self.repo)
        chosen = next((item["value"] for item in reversed(answers) if item["key"] == "compose.files"), None)
        if chosen is None:
            return default, variants
        missing = [name for name in chosen if not (self.repo / name).is_file()]
        if missing:
            raise Rejected(f"compose.files answer names missing file(s) {', '.join(missing)}: answer again")
        return list(chosen), [name for name in [*default, *variants] if name not in chosen]

    def run(self, answers: list[dict]) -> dict:
        files, variants = self._files(answers)
        facts, texts, tools = None, {}, None
        if files:
            tools = compose_version(self.shell)
            try:
                facts = parse_config(Compose(self.shell, self.repo, tuple(files)).model())
            except ValueError as exc:
                raise InvalidInput(str(exc)) from exc
            texts = {name: (self.repo / name).read_text(encoding="utf-8", errors="replace") for name in files}
            self.notes += facts.problems
        contexts, dockerfiles = {}, []
        for service in (facts.services if facts else []):
            context = relative_dir(self.repo, self.repo, service.build_context)
            if context is None:
                continue
            contexts[service.name] = context
            path = dockerfile_path(context, service.dockerfile)
            dockerfiles += [path] if path else []
        directories = [".", *contexts.values()]
        return build(DiscoveryInput(
            compose_files=files, compose_variants=variants, facts=facts, compose_texts=texts,
            candidates=command_candidates(self.repo, directories), contexts=contexts,
            fingerprint=fingerprint(self.repo, files, directories, dockerfiles), tools=tools, answers=answers,
            now=utc_timestamp(),
        ))

    def stale(self, cache: dict) -> list[str]:
        changed = changed_sources(self.repo, cache["fingerprint"]["files"])
        recorded = cache["fingerprint"]["tools"]["docker_compose"]
        if cache["provider"] == "compose" and compose_version(self.shell) != recorded:
            changed.append("docker compose version")
        return changed


def _keep_validation(old: dict | None, new: dict) -> dict:
    """Same recipe again -> the earlier proof still holds (validation is bound to the recipe hash)."""
    if old and is_validated(old) and recipe_sha256(old) == recipe_sha256(new):
        return {**new, "validation": old["validation"], "timings": old["timings"]}
    return new


def _compose_too_old(cache: dict) -> str | None:
    if not (cache.get("compose") or {}).get("override", {}).get("needed"):
        return None
    version = version_tuple(cache["fingerprint"]["tools"]["docker_compose"])
    if version is not None and version >= MIN_OVERRIDE_VERSION:
        return None
    minimum = ".".join(map(str, MIN_OVERRIDE_VERSION))
    return (f"Docker Compose {cache['fingerprint']['tools']['docker_compose'] or 'unknown'} cannot isolate this run "
            f"({'; '.join(cache['compose']['override']['reasons'][:3])}): update Docker Compose to {minimum}+, or "
            "publish ports without a fixed host port, or use environment.provider script")


def _summary(cache: dict, status: str, notes: list[str], changed: list) -> dict:
    return {
        "status": status, "provider": cache["provider"], "recipe_sha256": recipe_sha256(cache),
        "validated": is_validated(cache), "unresolved": cache["unresolved"],
        "shared": (cache["compose"] or {}).get("shared", []), "changed": changed, "notes": notes[:10],
    }


def _store(discovery: Discovery, old: dict | None, answers: list[dict], status: str) -> dict:
    cache = _keep_validation(old, discovery.run(answers))
    wrote = save(discovery.repo, cache, discovery.shell)
    too_old = _compose_too_old(cache)
    if too_old:
        raise Rejected(too_old)
    changed = [item["path"] for item in diff(old, cache)] if old else []
    return {"wrote": wrote, **_summary(cache, status, discovery.notes, changed)}


def cmd_check(discovery: Discovery, _args: argparse.Namespace) -> dict:
    old = load(discovery.repo)
    if old is None:
        return _store(discovery, None, [], "discovered")
    changed = discovery.stale(old)
    if not changed:
        too_old = _compose_too_old(old)
        if too_old:
            raise Rejected(too_old)
        return _summary(old, "fresh", [], [])
    result = _store(discovery, old, old["answers"], "rediscovered")
    return {**result, "sources_changed": changed}


def cmd_discover(discovery: Discovery, _args: argparse.Namespace) -> dict:
    try:
        old = load(discovery.repo)
    except InvalidInput:
        old = None
        discovery.notes.append("previous cache unreadable or invalid: answers dropped")
    return _store(discovery, old, old["answers"] if old else [], "rediscovered")


def cmd_answer(discovery: Discovery, args: argparse.Namespace) -> dict:
    old = load(discovery.repo)
    value = parse_answer(args.key, args.value)
    answers = with_answer(old["answers"] if old else [], args.key, value, utc_timestamp())
    return _store(discovery, old, answers, "answered")


def _run(run_dir: Path) -> dict:
    run = read_json(run_dir / RUN_FILE, RUN_FILE)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    if run["environment"]["provider"] != AUTO_PROVIDER:
        raise Rejected(f"run provider {run['environment']['provider']}: rediscovery applies to provider auto only")
    return run


def _signature(up_output: object) -> str | None:
    if not isinstance(up_output, dict) or up_output.get("command") != "up" or up_output.get("ok") is not False:
        raise Rejected("--up-output must be the saved stdout of a failed `qa_env_auto.py up` (ok false)")
    error = up_output.get("error") or ""
    return error[len(RECIPE_PREFIX):].split(":", 1)[0] if error.startswith(RECIPE_PREFIX) else None


def cmd_rediscover(discovery: Discovery, args: argparse.Namespace) -> dict:
    run_dir = Path(args.run_dir)
    run = _run(run_dir)
    signature = _signature(read_json(Path(args.up_output), "--up-output"))
    if signature is None:
        return {"action": ENV_FAILURE, "reason": "up failed without a recipe signature: ENV triage (reset <= 2)"}
    if "rediscover" in run["environment"]:
        return {"action": BLOCKED, "reason": f"{NEEDS_REVIEW}: rediscovery already used once in this run"}
    old = load(discovery.repo)
    result = _store(discovery, old, old["answers"] if old else [], "rediscovered")
    new = load(discovery.repo)
    run["environment"]["rediscover"] = {
        "at": utc_timestamp(), "signature": signature, "old_recipe_sha256": recipe_sha256(old) if old else None,
        "new_recipe_sha256": recipe_sha256(new), "changed": diff(old, new),
    }
    run["env_cache_sha256"] = recipe_sha256(new)
    report = check_run(run, load_schema(TEMPLATES / "qa-run.schema.json"))
    if report.errors:
        raise Rejected(*(f"{RUN_FILE} {error}" for error in report.errors))
    write_json_atomic(run_dir / RUN_FILE, run)
    if new["unresolved"]:
        action, reason = BLOCKED, f"{NEEDS_REVIEW}: rediscovery left unresolved items (answer them before a new run)"
    else:
        action, reason = RETRY_UP, f"recipe signature {signature}: rediscovered once, re-run up (last try)"
    return {**result, "action": action, "reason": reason, "run_json": str(run_dir / RUN_FILE)}


_COMMANDS = {"check": cmd_check, "discover": cmd_discover, "answer": cmd_answer, "rediscover": cmd_rediscover}
_SUMMARY_KEYS = ("action", "reason", "status", "provider", "recipe_sha256", "validated", "unresolved", "shared",
                 "changed", "sources_changed", "notes")


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output("env-discover").emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation environment discovery (provider auto)", allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)

    def sub(name: str) -> argparse.ArgumentParser:
        child = commands.add_parser(name, allow_abbrev=False)
        child.add_argument("--repo", default=".", help="project root")
        add_verbose(child)
        return child

    sub("check")
    sub("discover")
    answer = sub("answer")
    answer.add_argument("--key", required=True)
    answer.add_argument("--value", required=True, help="JSON value")
    rediscover = sub("rediscover")
    rediscover.add_argument("--run-dir", required=True, metavar="RUN_DIR")
    rediscover.add_argument("--up-output", required=True, metavar="FILE")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, shell: Shell | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    output = Output("env-discover", verbose=args.verbose)
    discovery = Discovery(Path(args.repo).resolve(), shell or Shell())
    try:
        code, payload = EXIT_OK, {"command": args.command, "ok": True, "errors": [],
                                  **_COMMANDS[args.command](discovery, args)}
    except Rejected as exc:
        code, payload = EXIT_REJECTED, {"command": args.command, "ok": False, "errors": exc.errors}
    except InvalidInput as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False, "errors": exc.errors}
    except SchemaLiteError as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False, "errors": [str(exc)]}
    except OSError as exc:
        code, payload = EXIT_INVALID, {"command": args.command, "ok": False,
                                       "errors": [f"file access failed: {exc.strerror or exc}"]}
    if payload["ok"]:
        output.wrote = [path for path in (payload.get("wrote"), payload.get("run_json")) if path]
        output.summary = {key: payload[key] for key in _SUMMARY_KEYS if key in payload}
    output.emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
