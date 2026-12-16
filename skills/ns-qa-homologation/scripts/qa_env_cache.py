#!/usr/bin/env python3
"""Local environment cache `.nextstage-harness/local/qa-env.json` (environment.provider auto). Stdlib only.

Machine facts, not team policy: excluded from git through `.git/info/exclude` (common git dir: linked worktrees
too), outside every Docker build context (harness `.dockerignore` excludes `/.nextstage-harness/`). Holds no
secret: env var names only, argv arrays with an allowlisted program, secret scan before every write.
Trust: `validation` binds a healthy, commit-verified up to the recipe hash; any recipe change drops it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from qa_common import InvalidInput, Rejected, canonical_sha256, load_json, write_json_atomic, write_text_atomic
from qa_env_inventory import SAFE_PATH, changed_sources
from qa_env_shell import Shell
from qa_schema_lite import load_schema
from qa_secrets import find_secrets

LOCAL_DIR = ".nextstage-harness/local"
CACHE_FILE = f"{LOCAL_DIR}/qa-env.json"
SUMMARY_FILE = f"{LOCAL_DIR}/qa-env.md"
EXCLUDE_ENTRY = "/.nextstage-harness/local/"
_EXCLUDE_COMMENT = "# ns-qa-homologation: local QA environment cache (machine facts, never versioned)"
ALLOWED_PROGRAMS = ("docker", "npm", "pnpm", "yarn", "make", "composer", "php", "python3")
# Not part of the recipe: changing them never invalidates the cache or its run pin.
_VOLATILE = ("created_at", "validation", "timings")
_SCHEMA = Path(__file__).resolve().parent.parent / "templates" / "qa-env-cache.schema.json"
_PROVIDER_SECTION = {"compose": "compose", "fixed_url": "fixed_url", "slot": "slot"}
NOT_VALIDATED = "environment recipe not yet proven by a healthy run at the verified commit (Q5 validates it)"


def _cache_path(repo: Path) -> Path:
    return repo / CACHE_FILE


def recipe_sha256(cache: dict) -> str:
    """Hash of what the driver executes (everything but created_at / validation / timings)."""
    return canonical_sha256({key: value for key, value in cache.items() if key not in _VOLATILE})


def matches_pin(cache: dict | None, run: dict) -> bool:
    """True when the cache is the recipe run.json pinned at Q0 (`env_cache_sha256`)."""
    return cache is not None and recipe_sha256(cache) == run.get("env_cache_sha256")


def is_validated(cache: dict) -> bool:
    validation = cache.get("validation")
    return isinstance(validation, dict) and validation.get("recipe_sha256") == recipe_sha256(cache)


def _program_problem(argv: list[str], where: str) -> str | None:
    """argv[0] = allowlisted program or a script inside the repo (relative path with a folder)."""
    program = argv[0]
    if program in ALLOWED_PROGRAMS:
        return None
    if "/" in program and not program.startswith("-") and SAFE_PATH.match(program.removeprefix("./")):
        return None
    return (f"{where}: program {program!r} not allowed (use one of {', '.join(ALLOWED_PROGRAMS)} or a script "
            "inside the repo, e.g. scripts/seed.sh)")


def _section_problems(cache: dict) -> list[str]:
    provider = cache["provider"]
    errors = []
    for name, section in _PROVIDER_SECTION.items():
        if provider == name and cache[section] is None:
            errors.append(f"provider {name} needs the {section} section")
    services = {item["name"] for item in (cache["compose"] or {}).get("services", [])}
    for where, items in (("urls", cache["urls"]), ("health", cache["health"])):
        errors += [f"{where}: service {item['service']} not in compose services" for item in items
                   if item["service"] not in services]
    names = [item["name"] for item in cache["urls"]]
    errors += [f"urls: duplicate name {name}" for name in sorted({n for n in names if names.count(n) > 1})]
    for kind, command in cache["commands"].items():
        if command is None:
            continue
        problem = _program_problem(command["argv"], f"commands.{kind}")
        errors += [problem] if problem else []
        if command["service"] is not None and command["service"] not in services:
            errors.append(f"commands.{kind}: service {command['service']} not in compose services")
    if cache["slot"] is not None:
        problem = _program_problem(cache["slot"]["stack"], "slot.stack")
        errors += [problem] if problem else []
    return errors


def problems(cache: object) -> list[str]:
    """Schema + cross-field rules + secret scan (empty = usable)."""
    errors = load_schema(_SCHEMA).validate(cache)
    if errors:
        return errors
    errors = _section_problems(cache)
    hits = find_secrets(json.dumps(cache, indent=1, ensure_ascii=False))
    errors += [f"would hold a secret ({hit.kind}, line {hit.line}): never cached" for hit in hits]
    return errors


def load(repo: Path) -> dict | None:
    """Cache dict, None when absent. Unreadable / invalid -> InvalidInput (plain reason)."""
    path = _cache_path(repo)
    if not path.is_file():
        return None
    try:
        cache = load_json(path)
    except ValueError as exc:
        raise InvalidInput(f"environment cache {CACHE_FILE}: {exc}") from exc
    errors = problems(cache)
    if errors:
        raise InvalidInput(*(f"environment cache {CACHE_FILE} {error} (fix it or run qa_env_discover.py discover)"
                             for error in errors))
    return cache


def ensure_ignored(repo: Path, shell: Shell) -> bool:
    """Add EXCLUDE_ENTRY to the common git dir's info/exclude once (True = added). Raises InvalidInput."""
    probe = shell.run(["git", "-C", str(repo), "check-ignore", "-q", CACHE_FILE])
    if probe.code == 0:
        return False
    if probe.code != 1:
        raise InvalidInput(f"not a git repository ({repo}): the environment cache needs git to stay unversioned")
    located = shell.run(["git", "-C", str(repo), "rev-parse", "--git-path", "info/exclude"])
    if not located.ok or not located.stdout.strip():
        raise InvalidInput("git rev-parse --git-path info/exclude failed")
    exclude = repo / located.stdout.strip()
    exclude.parent.mkdir(parents=True, exist_ok=True)
    current = exclude.read_text(encoding="utf-8") if exclude.is_file() else ""
    if EXCLUDE_ENTRY not in current.splitlines():
        prefix = "" if not current or current.endswith("\n") else "\n"
        write_text_atomic(exclude, f"{current}{prefix}{_EXCLUDE_COMMENT}\n{EXCLUDE_ENTRY}\n")
    if shell.run(["git", "-C", str(repo), "check-ignore", "-q", CACHE_FILE]).code != 0:
        raise InvalidInput(f"{CACHE_FILE} still not ignored by git after adding {EXCLUDE_ENTRY} to {exclude}")
    return True


def _summary(cache: dict) -> str:
    validation = cache["validation"]
    lines = [
        "# QA environment cache (generated: do not edit; run qa_env_discover.py)", "",
        f"- Provider: {cache['provider'] or 'unresolved'}",
        f"- Recipe sha256: {recipe_sha256(cache)}",
        f"- Validated: {'yes, run ' + validation['run_id'] if is_validated(cache) else 'no'}",
    ]
    for service in (cache["compose"] or {}).get("services", []):
        lines.append(f"- Service {service['name']}: {service['role']}")
    lines += [f"- URL {item['name']}: {item['service']}:{item['port']}" for item in cache["urls"]]
    for kind, command in cache["commands"].items():
        lines.append(f"- {kind}: {' '.join(command['argv']) if command else 'none'}")
    lines += [f"- Unresolved {item['key']}: {item['question']}" for item in cache["unresolved"]]
    return "\n".join(lines) + "\n"


def save(repo: Path, cache: dict, shell: Shell) -> str:
    """Validate, keep out of git, write atomically (+ human summary). Rejected when a rule breaks."""
    errors = problems(cache)
    if errors:
        raise Rejected(*(f"environment cache: {error}" for error in errors))
    ensure_ignored(repo, shell)
    path = _cache_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json_atomic(path, cache)
    write_text_atomic(repo / SUMMARY_FILE, _summary(cache))
    return str(path)


def validated(cache: dict, run_id: str, commit: str, at: str) -> dict:
    return {**cache, "validation": {"at": at, "run_id": run_id, "commit": commit,
                                    "recipe_sha256": recipe_sha256(cache)}}


@dataclass
class Assessment:
    """What --check-profile adds for provider auto: errors (exit 3), level cap reason, recipe pin."""

    errors: list[str] = field(default_factory=list)
    cap_reason: str | None = None
    recipe_sha256: str | None = None


def assess(repo: Path) -> Assessment:
    report = Assessment()
    try:
        cache = load(repo)
    except InvalidInput as exc:
        report.errors.extend(exc.errors)
        return report
    if cache is None:
        report.errors.append(f"environment.provider auto: no environment cache {CACHE_FILE}: run "
                             "`python3 scripts/qa_env_discover.py check --repo .` first")
        return report
    changed = changed_sources(repo, cache["fingerprint"]["files"])
    if changed:
        report.errors.append(f"environment cache stale (changed: {', '.join(changed[:5])}): run "
                             "`python3 scripts/qa_env_discover.py check --repo .`")
    if cache["unresolved"]:
        keys = ", ".join(item["key"] for item in cache["unresolved"])
        report.errors.append(f"environment cache has unresolved item(s) {keys}: answer each with "
                             "`python3 scripts/qa_env_discover.py answer --key <key> --value <json>`")
    report.recipe_sha256 = recipe_sha256(cache)
    if not is_validated(cache):
        report.cap_reason = NOT_VALIDATED
    return report
