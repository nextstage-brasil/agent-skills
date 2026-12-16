#!/usr/bin/env python3
"""Generic qa-env driver for environment.provider auto. Stdlib only.

Same contract as a project qa-env script (references/qa-env-contract.md): same CLI, one JSON object on stdout,
diagnostics on stderr, exit 0 ok / 1 failed / 2 usage or refused, run-owned resources only. Reads the local
environment cache (qa_env_discover.py) as data; generates no code. Run from the project root.

  qa_env_auto.py up     --run <run_id> --ref <branch|commit>
  qa_env_auto.py health --run <run_id>
  qa_env_auto.py seed   --run <run_id> --prefix <data.run_prefix>
  qa_env_auto.py reset  --run <run_id> --prefix <data.run_prefix>
  qa_env_auto.py info   --run <run_id>
  qa_env_auto.py down   --run <run_id> --manifest <run.json> [--resource <kind>:<id>]...

Every command but `down` refuses (exit 2) unless the run's run.json pins this cache recipe (env_cache_sha256).
A failed `up` whose cause is the recipe reports error "recipe: <signature>: ..." (qa_env_discover.py rediscover).
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

if sys.version_info < (3, 9):
    print(json.dumps({"contract_version": 1, "ok": False, "error": "python >= 3.9 required"}))
    sys.exit(2)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_common import (  # noqa: E402
    DEFAULT_EVIDENCE_DIR,
    DEFAULT_PROFILE,
    RESOURCE_ID_PATTERN,
    RUN_ID_FORMAT,
    CliError,
    embeds_run_id,
    load_json,
)
from qa_env_cache import load, matches_pin, recipe_sha256, save  # noqa: E402
from qa_env_providers import Call, Context, EnvFailure, EnvRefusal, Outcome, Provider, log, provider_for  # noqa: E402
from qa_env_shell import HttpProbe, Shell  # noqa: E402
from qa_profile_rules import load_valid_profile  # noqa: E402
from qa_run_rules import AUTO_PROVIDER  # noqa: E402
from qa_schema_lite import load_schema  # noqa: E402

COMMANDS = ("up", "health", "seed", "reset", "info", "down")
REMOVAL_ORDER = ("container", "volume", "database", "image", "worktree")
_TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
_VALUED = {"--run": "run_id", "--ref": "ref", "--prefix": "prefix", "--manifest": "manifest", "--resource": None}


class Usage(Exception):
    """Bad arguments: exit 2, nothing changed."""


class Request:
    def __init__(self, argv: list[str]):
        if not argv or argv[0] not in COMMANDS:
            raise Usage("usage: qa_env_auto.py {up|health|seed|reset|info|down} --run <run_id> ...")
        self.command = argv[0]
        self.run_id = self.ref = self.prefix = self.manifest = None
        self.selected: list[dict] = []
        rest = argv[1:]
        while rest:
            flag = rest.pop(0)
            if flag not in _VALUED or not rest or not rest[0] or rest[0].startswith("--"):
                raise Usage(f"usage: {flag} unknown or without a value")
            value = rest.pop(0)
            if flag == "--resource":
                kind, _, resource_id = value.partition(":")
                self.selected.append({"kind": kind, "id": resource_id})
            else:
                setattr(self, _VALUED[flag], value)
        self._check()

    def _check(self) -> None:
        if not self.run_id or not RUN_ID_FORMAT.match(self.run_id):
            raise Usage("usage: --run <iid>-<YYYYMMDD>T<HHMM>Z required")
        if self.command == "up" and not self.ref:
            raise Usage("usage: up needs --ref")
        if self.ref and self.ref.startswith("-"):
            raise Usage("usage: --ref must not start with -")
        if self.command in ("seed", "reset") and not self.prefix:
            raise Usage(f"usage: {self.command} needs --prefix")
        if self.command == "down" and not self.manifest:
            raise Usage("usage: down needs --manifest <run.json>")


def envelope(request: Request | None, out: Outcome | None, error: str | None, removal: dict | None = None) -> dict:
    command = request.command if request else None
    payload = {"contract_version": 1, "command": command, "run_id": request.run_id if request else None,
               "ok": error is None, "error": error}
    out = out or Outcome(run_id="")
    if command == "up":
        payload.update(urls=out.urls, commit=out.commit, created_resources=out.created)
    elif command == "health":
        payload.update(checks=out.checks)
    elif command == "seed":
        payload.update(data=out.data)
    elif command == "reset":
        payload.update(data=out.data, created_resources=out.created)
    elif command == "info":
        payload.update(urls=out.urls, commit=out.commit)
    elif command == "down":
        payload.update(**(removal or {"removed": [], "failed": None, "skipped": []}))
    return payload


def _run_json(repo: Path, run_id: str) -> Path:
    profile = load_valid_profile(repo / DEFAULT_PROFILE, repo, load_schema(_TEMPLATES / "qa-profile.schema.json"))
    evidence = (profile.get("evidence") or {}).get("dir", DEFAULT_EVIDENCE_DIR)
    return repo / evidence.replace("{run_id}", run_id) / "run.json"


def pinned_cache(repo: Path, run_id: str) -> dict:
    """The cache, only when this run's run.json pins its recipe (no mid-run edits). Raises EnvRefusal."""
    try:
        path = _run_json(repo, run_id)
        run = load_json(path)
        cache = load(repo)
    except CliError as exc:
        raise EnvRefusal("; ".join(exc.errors)) from exc
    except ValueError as exc:
        raise EnvRefusal(f"run.json of run {run_id} unreadable ({exc}): the driver runs inside a homologation "
                         "run") from exc
    if cache is None:
        raise EnvRefusal("no environment cache: run qa_env_discover.py check --repo .")
    if not isinstance(run, dict) or (run.get("environment") or {}).get("provider") != AUTO_PROVIDER:
        raise EnvRefusal(f"{path}: run provider is not auto")
    if not matches_pin(cache, run):
        raise EnvRefusal(f"environment cache changed since Q0 (recipe {recipe_sha256(cache)} != run.json "
                         f"env_cache_sha256 {run.get('env_cache_sha256')}): start a new run, or "
                         "qa_env_discover.py rediscover after a failed up")
    if cache["unresolved"] or cache["provider"] is None:
        raise EnvRefusal("environment cache has unresolved items: answer them (qa_env_discover.py answer)")
    return cache


def _manifest_targets(request: Request) -> list[dict]:
    """qa-env resources of this run's manifest to remove, in removal order. Raises EnvRefusal."""
    try:
        run = load_json(Path(request.manifest))
    except ValueError as exc:
        raise EnvRefusal(f"manifest unreadable: {exc}") from exc
    if not isinstance(run, dict) or run.get("run_id") != request.run_id:
        raise EnvRefusal("manifest belongs to another run")
    listed = [{"kind": item.get("kind"), "id": item.get("id")} for item in run.get("created_resources") or []
              if isinstance(item, dict) and item.get("via") == "qa-env" and item.get("kind") in REMOVAL_ORDER]
    for item in listed:
        if not isinstance(item["id"], str) or not re.match(RESOURCE_ID_PATTERN, item["id"]):
            raise EnvRefusal(f"unsafe resource id {item['id']!r} in manifest")
    for wanted in request.selected:
        if wanted not in listed:
            raise EnvRefusal(f"resource {wanted['kind']}:{wanted['id']} is not a qa-env resource in run.json")
    targets = [item for item in listed if not request.selected or item in request.selected]
    for item in targets:
        if not embeds_run_id(item["id"], request.run_id):
            raise EnvRefusal(f"resource {item['kind']}:{item['id']} is not run-owned (no run id {request.run_id})")
    return sorted(targets, key=lambda item: REMOVAL_ORDER.index(item["kind"]))


def down(request: Request, provider: Provider) -> tuple[dict, str | None]:
    targets = _manifest_targets(request)
    removed = []
    for index, item in enumerate(targets):
        if provider.remove(item["kind"], item["id"]):
            removed.append(item)
            continue
        removal = {"removed": removed, "failed": {**item, "reason": "removal failed"}, "skipped": targets[index + 1:]}
        return removal, f"stopped at {item['kind']}:{item['id']}"
    return {"removed": removed, "failed": None, "skipped": []}, None


def _record_timing(repo: Path, provider: Provider, shell: Shell) -> None:
    """up_seconds_last is not part of the recipe: the pin stays valid. Best effort."""
    if provider.elapsed is None:
        return
    try:
        cache = load(repo)
        if cache is not None:
            save(repo, {**cache, "timings": {"up_seconds_last": provider.elapsed}}, shell)
    except (CliError, OSError) as exc:
        log(f"timing not recorded: {exc}")


def _collect_after_failure(provider: Provider, out: Outcome) -> None:
    """A failed up / reset still lists what exists, so the agent registers it for cleanup."""
    try:
        provider.collect(out)
    except (EnvFailure, CliError, OSError) as exc:
        log(f"resource listing after failure incomplete: {exc}")


def execute(request: Request, repo: Path, shell: Shell, http: HttpProbe) -> tuple[dict, int]:
    out = Outcome(run_id=request.run_id)
    call = Call(request.run_id, request.ref, request.prefix)
    provider = None
    try:
        if request.command == "down":
            cache = load(repo) or {"provider": "compose", "commands": {"seed": None, "reset": None}}
            provider = provider_for(Context(repo, cache, call, shell, http))
            removal, error = down(request, provider)
            return envelope(request, out, error, removal), 1 if error else 0
        provider = provider_for(Context(repo, pinned_cache(repo, request.run_id), call, shell, http))
        getattr(provider, request.command)(out)
        if request.command == "health" and (not out.checks or not all(item["ok"] for item in out.checks)):
            return envelope(request, out, "no health check ran" if not out.checks else "health check failed"), 1
        if out.unowned:
            raise EnvFailure(f"resource {out.unowned[0]} is not run-owned (unsafe id or no run id {request.run_id})")
        if request.command == "up":
            _record_timing(repo, provider, shell)
        return envelope(request, out, None), 0
    except EnvRefusal as exc:
        log(f"refused: {exc}")
        return envelope(request, Outcome(run_id=request.run_id), str(exc)), 2
    except (EnvFailure, CliError) as exc:
        if provider is not None and request.command in ("up", "reset"):
            _collect_after_failure(provider, out)
        return envelope(request, out, str(exc)[:500]), 1


def main(argv: list[str] | None = None, shell: Shell | None = None, http: HttpProbe | None = None,
         repo: Path | None = None) -> int:
    try:
        request = Request(list(argv if argv is not None else sys.argv[1:]))
    except Usage as exc:
        log(str(exc))
        print(json.dumps(envelope(None, None, str(exc))))
        return 2
    payload, code = execute(request, (repo or Path.cwd()).resolve(), shell or Shell(), http or HttpProbe())
    print(json.dumps(payload, ensure_ascii=False))
    return code


if __name__ == "__main__":
    sys.exit(main())
