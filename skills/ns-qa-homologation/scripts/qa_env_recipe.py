#!/usr/bin/env python3
"""Environment cache builder: inventory + compose facts + recorded answers -> cache dict. Pure.

What discovery cannot decide goes to `unresolved[]` (one question, candidates, sources); the LLM answers it from
evidence or asks the human once, and the answer is kept in `answers[]`, re-applied on every rediscovery while it
still fits the facts (references/env-discovery.md).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from qa_common import Rejected
from qa_env_compose import ROLES, SERVICE_NAME, ComposeFacts, Service
from qa_env_inventory import SAFE_PATH, Candidate

PROVIDERS = ("compose", "fixed_url", "slot")
ANSWER_KEY = re.compile(r"^(provider|compose\.files|urls\.(app|api)|services\.([A-Za-z0-9][A-Za-z0-9._-]*)\.role|"
                        r"commands\.(seed|reset)|fixed_url|slot)$")
_URL = re.compile(r"^https?://[^\s@/]+(/\S*)?$")
_URL_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_SERVICE_PORT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(:[0-9]{1,5})?$")
_ANSWER_SOURCE = "answer"
_VOLATILE = ("created_at", "validation", "timings", "fingerprint", "sources", "answers")
MAX_DIFF = 20
_DIFF_VALUE_CHARS = 120


@dataclass
class DiscoveryInput:
    compose_files: list[str]
    compose_variants: list[str]
    facts: ComposeFacts | None
    compose_texts: dict[str, str]
    candidates: list[Candidate]
    contexts: dict[str, str]  # service -> repo-relative build context dir
    fingerprint: list[dict]
    tools: str | None
    answers: list[dict] = field(default_factory=list)
    now: str = ""


def _argv(value: object, where: str) -> list[str]:
    if (not isinstance(value, list) or not value or len(value) > 32
            or not all(isinstance(item, str) and item and "\n" not in item and "\x00" not in item for item in value)):
        raise Rejected(f"{where}: argv must be a non-empty JSON array of strings")
    return value


def _command(value: object) -> dict | None:
    if value is None:
        return None
    if not isinstance(value, dict) or set(value) - {"argv", "service"}:
        raise Rejected('commands answer: {"argv": [...], "service": "<compose service>"|null} or null')
    service = value.get("service")
    if service is not None and not (isinstance(service, str) and SERVICE_NAME.match(service)):
        raise Rejected("commands answer: service must be a compose service name or null")
    return {"argv": _argv(value.get("argv"), "commands answer"), "service": service}


def _fixed_url(value: object) -> dict:
    urls = value.get("urls") if isinstance(value, dict) else None
    version = value.get("version_url") if isinstance(value, dict) else None
    if (not isinstance(urls, list) or not urls or not isinstance(version, str) or not _URL.match(version)
            or not all(isinstance(item, dict) and set(item) == {"name", "url"} and isinstance(item["name"], str)
                       and _URL_NAME.match(item["name"]) and isinstance(item["url"], str) and _URL.match(item["url"])
                       for item in urls)):
        raise Rejected('fixed_url answer: {"urls": [{"name": "app", "url": "https://..."}], "version_url": '
                       '"https://..."} (no user:password in URLs)')
    return {"urls": urls, "version_url": version}


def parse_answer(key: str, raw: str) -> object:
    """Validated answer value from JSON text. Rejected with the expected shape."""
    match = ANSWER_KEY.match(key)
    if not match:
        raise Rejected(f"unknown answer key {key!r} (keys: provider, compose.files, urls.app, urls.api, "
                       "services.<name>.role, commands.seed, commands.reset, fixed_url, slot)")
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise Rejected(f"--value must be JSON (strings in double quotes): {exc}") from exc
    if key == "provider" and value not in PROVIDERS:
        raise Rejected(f"provider answer: one of {', '.join(PROVIDERS)} (own qa-env script: profile provider script)")
    if key == "compose.files" and not (isinstance(value, list) and value and all(
            isinstance(item, str) and SAFE_PATH.match(item) for item in value)):
        raise Rejected('compose.files answer: ["<compose file relative to the repo root>", ...]')
    if key.startswith("urls.") and not (isinstance(value, str) and _SERVICE_PORT.match(value)):
        raise Rejected(f'{key} answer: "<service>" or "<service>:<container port>"')
    if key.startswith("services.") and value not in ROLES:
        raise Rejected(f"{key} answer: one of {', '.join(ROLES)}")
    if key.startswith("commands."):
        return _command(value)
    if key == "fixed_url":
        return _fixed_url(value)
    if key == "slot":
        return {"stack": _argv((value or {}).get("stack") if isinstance(value, dict) else None, "slot answer")}
    return value


def _answered(answers: list[dict]) -> dict:
    """Latest answer per key."""
    return {item["key"]: item["value"] for item in answers}


def with_answer(answers: list[dict], key: str, value: object, at: str) -> list[dict]:
    return [*(item for item in answers if item["key"] != key), {"key": key, "value": value, "at": at}]


@dataclass
class _Draft:
    unresolved: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)

    def ask(self, key: str, question: str, candidates: list[str], sources: list[str]) -> None:
        self.unresolved.append({"key": key, "question": question,
                                "candidates": [item[:200] for item in candidates[:10]], "sources": sources[:5]})

    def cite(self, fact: str, source: str) -> None:
        self.sources.append({"fact": fact, "source": source})


def _url_name(name: str) -> str:
    slug = re.sub(r"[^a-z0-9_]+", "_", name.lower()).strip("_") or "service"
    return slug if slug[0].isalpha() else f"s_{slug}"


def _service_port(services: list[Service], value: str) -> tuple[str, int] | None:
    name, _, port = value.partition(":")
    service = next((item for item in services if item.name == name), None)
    if service is None:
        return None
    if port:
        return (name, int(port)) if int(port) in [item.container for item in service.ports] else None
    chosen = service.http_port()
    return (name, chosen) if chosen else None


def _pick(services: list[Service], key: str, wanted: list[Service], fallback: list[Service], answers: dict,
          draft: _Draft, files: list[str]) -> tuple[str, int] | None:
    if key in answers:
        chosen = _service_port(services, answers[key])
        if chosen:
            return chosen
    pool = wanted if wanted else fallback
    if len(pool) == 1 and pool[0].http_port():
        return pool[0].name, pool[0].http_port()
    if len(pool) > 1 or (key == "urls.app" and not pool):
        candidates = [item.name for item in (pool or [s for s in services if s.ports])]
        draft.ask(key, f"Which compose service serves the {key.split('.')[1]} entry point (service or service:port)?",
                  candidates, files)
    return None


def _urls(services: list[Service], answers: dict, draft: _Draft, files: list[str]) -> list[dict]:
    published = [item for item in services if item.ports]
    app = _pick(services, "urls.app", [s for s in published if s.role == "frontend"],
                [s for s in published if s.role in ("api", "other")], answers, draft, files)
    urls = []
    if app:
        urls.append({"name": "app", "service": app[0], "port": app[1]})
    apis = [s for s in published if s.role == "api" and (not app or s.name != app[0])]
    api = _pick(services, "urls.api", apis, [], answers, draft, files)
    if api and (not app or api != app):
        urls.append({"name": "api", "service": api[0], "port": api[1]})
    for item in urls:
        draft.cite(f"urls.{item['name']}", files[0])
    return urls


def _source_line(texts: dict[str, str], needle: str) -> str:
    for name, text in texts.items():
        index = text.find(needle)
        if index >= 0:
            return f"{name}:{text.count(chr(10), 0, index) + 1}"
    return next(iter(texts), "compose")


def _health(services: list[Service], texts: dict[str, str]) -> list[dict]:
    checks = []
    for service in services:
        if not service.health_path or service.health_path[0] not in [port.container for port in service.ports]:
            continue
        port, path = service.health_path
        checks.append({"name": _url_name(service.name), "service": service.name, "port": port, "path": path,
                       "expect": 200, "source": _source_line(texts, path)})
    return checks


def _command_service(candidate: Candidate, services: list[Service], contexts: dict[str, str]) -> list[str]:
    built = [item for item in services if contexts.get(item.name) == candidate.directory]
    if len(built) > 1:
        apis = [item for item in built if item.role == "api"]
        built = apis if len(apis) == 1 else built
    return [item.name for item in built]


def _commands(inp: DiscoveryInput, services: list[Service], answers: dict, draft: _Draft) -> dict:
    commands = {}
    for kind in ("seed", "reset"):
        key = f"commands.{kind}"
        if key in answers:
            value = answers[key]
            commands[kind] = None if value is None else {**value, "source": _ANSWER_SOURCE}
            continue
        found = [item for item in inp.candidates if item.kind == kind]
        distinct = list({item.argv: item for item in found}.values())
        commands[kind] = None
        if len(distinct) > 1:
            draft.ask(key, f"Which command {kind}s the QA database? (JSON: {{\"argv\": [...], \"service\": ...}})",
                      [" ".join(item.argv) for item in distinct], [item.source for item in distinct])
            continue
        if not distinct:
            continue
        candidate = distinct[0]
        runners = _command_service(candidate, services, inp.contexts)
        if len(runners) > 1:
            draft.ask(key, f"Which compose service runs `{' '.join(candidate.argv)}`?", runners, [candidate.source])
            continue
        commands[kind] = {"argv": list(candidate.argv), "service": runners[0] if runners else None,
                          "source": candidate.source}
        draft.cite(key, candidate.source)
    return commands


def _services(facts: ComposeFacts, answers: dict) -> list[Service]:
    for service in facts.services:
        role = answers.get(f"services.{service.name}.role")
        if role in ROLES:
            service.role = role
    return facts.services


def _provider(inp: DiscoveryInput, answers: dict, draft: _Draft) -> str | None:
    if answers.get("provider") in PROVIDERS:
        return answers["provider"]
    if inp.compose_files:
        return "compose"
    if inp.compose_variants:
        draft.ask("compose.files", "Which compose file(s) start this app for QA?", inp.compose_variants,
                  inp.compose_variants)
    else:
        draft.ask("provider", "No compose file at the repo root: how does this app start for QA? (or set profile "
                  "environment.provider script / url)", ["fixed_url", "slot"], [])
    return None


def build(inp: DiscoveryInput) -> dict:
    """Cache dict (schema templates/qa-env-cache.schema.json); `validation` null, `timings` empty."""
    answers = _answered(inp.answers)
    draft = _Draft()
    provider = _provider(inp, answers, draft)
    compose, urls, health = None, [], []
    if provider == "compose" and inp.facts is not None:
        services = _services(inp.facts, answers)
        reasons = inp.facts.override_reasons()
        compose = {"files": list(inp.compose_files), "services": [item.as_dict() for item in services],
                   "override": {"needed": bool(reasons), "reasons": reasons[:20]}, "shared": inp.facts.shared}
        urls = _urls(services, answers, draft, list(inp.compose_files))
        health = _health(services, inp.compose_texts)
    else:
        services = []
    commands = _commands(inp, services, answers, draft)
    fixed_url, slot = answers.get("fixed_url"), answers.get("slot")
    if provider == "fixed_url" and fixed_url is None:
        draft.ask("fixed_url", 'Run environment URLs: {"urls": [{"name": "app", "url": ...}], "version_url": ...}',
                  [], [])
    if provider == "slot" and slot is None:
        draft.ask("slot", 'Stack tool argv: {"stack": ["scripts/stack.sh"]} (subcommands create, urls, health, '
                  "resources, reset, remove, commit)", [], [])
    return {
        "cache_version": 1, "created_at": inp.now, "validation": None,
        "fingerprint": {"files": inp.fingerprint, "tools": {"docker_compose": inp.tools}},
        "provider": provider, "compose": compose, "fixed_url": fixed_url, "slot": slot,
        "urls": urls, "health": health, "commands": commands,
        "unresolved": _dedupe(draft.unresolved), "answers": list(inp.answers), "sources": draft.sources,
        "timings": {"up_seconds_last": None},
    }


def _dedupe(items: list[dict]) -> list[dict]:
    seen, kept = set(), []
    for item in items:
        if item["key"] not in seen:
            seen.add(item["key"])
            kept.append(item)
    return kept


def _flat(cache: dict | None) -> dict[str, str]:
    flat = {}
    for key, value in (cache or {}).items():
        if key in _VOLATILE:
            continue
        if isinstance(value, dict):
            for sub, inner in value.items():
                flat[f"{key}.{sub}"] = json.dumps(inner, sort_keys=True)
        else:
            flat[key] = json.dumps(value, sort_keys=True)
    return flat


def _short(text: str | None) -> str:
    if text is None:
        return "absent"
    return text if len(text) <= _DIFF_VALUE_CHARS else text[: _DIFF_VALUE_CHARS - 1] + "…"


def diff(old: dict | None, new: dict) -> list[dict]:
    """Recipe paths that changed, old -> new (compact JSON, cut), at most MAX_DIFF."""
    before, after = _flat(old), _flat(new)
    changed = sorted(key for key in {*before, *after} if before.get(key) != after.get(key))
    return [{"path": key, "old": _short(before.get(key)), "new": _short(after.get(key))} for key in changed][:MAX_DIFF]
