#!/usr/bin/env python3
"""Bounded, read-only repo inventory for environment discovery. Stdlib only.

Reads only: root compose files, Dockerfiles named by the compose model, and the script tables of a few command
sources (root + each in-repo build context): package.json `scripts`, composer.json `scripts`, Makefile targets,
`artisan`. Never reads `.env` files. Fingerprint = sha256 per source (package.json / composer.json: `scripts` only).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from qa_common import canonical_sha256

# Files `docker compose` picks without -f, in its lookup order; the first found wins, plus its .override sibling.
DEFAULT_COMPOSE = ("compose.yaml", "compose.yml", "docker-compose.yaml", "docker-compose.yml")
_COMPOSE_NAME = re.compile(r"^(?:docker-)?compose[A-Za-z0-9._-]*\.ya?ml$")
_DOCKERFILE = re.compile(r"^Dockerfile[A-Za-z0-9._-]*$")
_SCRIPTS_SUFFIX = "#scripts"
_ROOT_FIXED = ("Makefile", "package.json", "composer.json", "artisan")
_MAKE_TARGET = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*):(?!=)", re.MULTILINE)
_SEED_NAMES = frozenset({"seed", "db:seed", "seed:db", "database:seed"})
_RESET_NAMES = frozenset({"db:reset", "reset:db", "database:reset", "db:fresh", "reset-db"})
SAFE_PATH = re.compile(r"^(?!/)(?!.*(?:^|/)\.\.(?:/|$))[A-Za-z0-9._@+-][A-Za-z0-9._/@+-]*$")
_ABSENT = "absent"


@dataclass(frozen=True)
class Candidate:
    kind: str  # seed | reset
    argv: tuple[str, ...]
    directory: str  # "." or an in-repo build context: where the command belongs
    source: str  # file:line

def compose_files(repo: Path) -> tuple[list[str], list[str]]:
    """(files compose picks by default, other root compose files = variants never used unless answered)."""
    present = sorted(path.name for path in repo.iterdir() if path.is_file() and _COMPOSE_NAME.match(path.name))
    default = next((name for name in DEFAULT_COMPOSE if name in present), None)
    chosen = []
    if default:
        stem = default.rsplit(".", 1)[0]
        overrides = [name for name in (f"{stem}.override.yaml", f"{stem}.override.yml") if name in present]
        chosen = [default, *overrides[:1]]
    return chosen, [name for name in present if name not in chosen]


def relative_dir(repo: Path, directory: Path, context: str | None) -> str | None:
    """Build context as a repo-relative POSIX dir ('.' = root); None when outside the repo or unsafe."""
    if not context or "://" in context:
        return None
    path = (directory / context).resolve()
    try:
        relative = path.relative_to(repo.resolve()).as_posix()
    except ValueError:
        return None
    relative = relative or "."
    return relative if relative == "." or SAFE_PATH.match(relative) else None


def _join(directory: str, name: str) -> str:
    return name if directory == "." else f"{directory}/{name}"


def _line_of(text: str, needle: str) -> int:
    index = text.find(needle)
    return text.count("\n", 0, index) + 1 if index >= 0 else 1


def _package_manager(repo: Path, directory: str) -> str:
    base = repo / directory
    if (base / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (base / "yarn.lock").is_file():
        return "yarn"
    return "npm"


def _scripts(path: Path) -> tuple[dict, str]:
    try:
        text = path.read_text(encoding="utf-8")
        data = json.loads(text)
    except (OSError, UnicodeDecodeError, ValueError):
        return {}, ""
    scripts = data.get("scripts") if isinstance(data, dict) else None
    return (scripts if isinstance(scripts, dict) else {}), text


def _kind(name: str) -> str | None:
    if name in _SEED_NAMES or name.endswith(":seed"):
        return "seed"
    if name in _RESET_NAMES or name.endswith(":reset") and name.startswith(("db", "database")):
        return "reset"
    return None


def _json_candidates(repo: Path, directory: str, file_name: str, runner: tuple[str, ...]) -> list[Candidate]:
    relative = _join(directory, file_name)
    scripts, text = _scripts(repo / relative)
    return [Candidate(kind, (*runner, name), directory, f"{relative}:{_line_of(text, json.dumps(name))}")
            for name in sorted(scripts) if (kind := _kind(name))]


def _make_candidates(repo: Path, directory: str) -> list[Candidate]:
    relative = _join(directory, "Makefile")
    try:
        text = (repo / relative).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    targets = sorted({match.group(1) for match in _MAKE_TARGET.finditer(text)})
    return [Candidate(kind, ("make", name), directory, f"{relative}:{_line_of(text, name + ':')}")
            for name in targets if (kind := _kind(name.replace("-", ":", 1) if name.startswith("db-") else name))]


def _artisan_candidates(repo: Path, directory: str) -> list[Candidate]:
    relative = _join(directory, "artisan")
    if not (repo / relative).is_file():
        return []
    return [Candidate("seed", ("php", "artisan", "db:seed"), directory, f"{relative}:1"),
            Candidate("reset", ("php", "artisan", "migrate:fresh", "--seed"), directory, f"{relative}:1")]


def command_candidates(repo: Path, directories: list[str]) -> list[Candidate]:
    """Seed / reset candidates by script name, root first, then each build context."""
    found = []
    for directory in dict.fromkeys(directories):
        found += _json_candidates(repo, directory, "package.json", (_package_manager(repo, directory), "run"))
        found += _json_candidates(repo, directory, "composer.json", ("composer", "run-script"))
        found += _make_candidates(repo, directory)
        found += _artisan_candidates(repo, directory)
    return found


def _entry_hash(repo: Path, entry: str) -> str:
    """sha256 of a fingerprint entry now (`<file>#scripts` = its scripts table); "absent" when gone."""
    name, _, part = entry.partition("#")
    path = repo / name
    if not path.is_file():
        return _ABSENT
    if part:
        scripts, text = _scripts(path)
        return canonical_sha256(scripts) if text else hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _entries(repo: Path, compose: list[str], directories: list[str], dockerfiles: list[str]) -> list[str]:
    entries = list(compose)
    for directory in dict.fromkeys(directories):
        for name in _ROOT_FIXED:
            relative = _join(directory, name)
            if (repo / relative).is_file():
                entries.append(relative + _SCRIPTS_SUFFIX if name.endswith(".json") else relative)
    entries += [path for path in dockerfiles if (repo / path).is_file()]
    entries += [path.name for path in sorted(repo.iterdir()) if path.is_file() and _DOCKERFILE.match(path.name)]
    return list(dict.fromkeys(entries))


def fingerprint(repo: Path, compose: list[str], directories: list[str], dockerfiles: list[str]) -> list[dict]:
    return [{"path": entry, "sha256": _entry_hash(repo, entry)}
            for entry in _entries(repo, compose, directories, dockerfiles)]


def _root_sources(repo: Path) -> set[str]:
    """Root files that would enter a fresh fingerprint (new one = recipe source added)."""
    default, _variants = compose_files(repo)
    return set(_entries(repo, default, ["."], []))


def changed_sources(repo: Path, recorded: list[dict]) -> list[str]:
    """Fingerprint entries changed, removed or added since `recorded` (empty = recipe sources unchanged)."""
    changed = [item["path"] for item in recorded if _entry_hash(repo, item["path"]) != item["sha256"]]
    known = {item["path"] for item in recorded}
    return sorted({*changed, *(path for path in _root_sources(repo) if path not in known)})


def dockerfile_path(context: str, dockerfile: str | None) -> str | None:
    name = dockerfile or "Dockerfile"
    if PurePosixPath(name).is_absolute():
        return None
    joined = PurePosixPath(_join(context, name)).as_posix()
    return joined if SAFE_PATH.match(joined) else None
