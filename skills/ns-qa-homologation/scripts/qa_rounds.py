#!/usr/bin/env python3
"""Runner rounds: the manifest qa_runner.py writes per round, and what the merge and the gate read from it.
Stdlib only.

A round = one runner invocation. qa_runner.py command writes RUN_DIR/runner/<dir>-<round>.json (schema
templates/qa-round.schema.json) before the agent runs it: target URL, E2E commit, spec files + sha256 (snapshot
under raw/specs/<dir>-<round>/), lint result, argv. Runs created by 0.9.0+: every runner-lane run comes from such
a round; junit_to_ledger.py binds the history run to it (target_url, spec_sha256, spec fix diff) and
--check-ledger re-checks the binding.
"""

from __future__ import annotations

import difflib
from pathlib import Path

from qa_common import InvalidInput, Rejected, canonical_sha256, load_json
from qa_schema_lite import load_schema
from qa_secrets import redact

ROUNDS_SINCE = "0.9.0"
MANIFEST_DIR = "runner"
SNAPSHOT_DIR = "raw/specs"
FIX_DIR = "raw/spec-fix"
PHASE_DIRS = {"Q6": "results", "Q8": "automation"}
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"


def round_key(source: str) -> str:
    """`results/run-3/` -> `results-run-3` (manifest + snapshot name)."""
    directory, name = source.rstrip("/").split("/", 1)
    return f"{directory}-{name[:-4] if name.endswith('.xml') else name}"


def manifest_relative(source: str) -> str:
    return f"{MANIFEST_DIR}/{round_key(source)}.json"


def snapshot_relative(source: str, spec: str) -> str:
    return f"{SNAPSHOT_DIR}/{round_key(source)}/{spec}"


def load_manifest(run_dir: Path, source: str) -> dict | None:
    """Schema-valid manifest of the round whose reports live at `source` (None: no manifest)."""
    path = run_dir / manifest_relative(source)
    if path.is_symlink():
        raise Rejected(f"{manifest_relative(source)}: symlink refused")
    if not path.is_file():
        return None
    try:
        data = load_json(path)
    except ValueError as exc:
        raise InvalidInput(f"{manifest_relative(source)}: {exc}") from exc
    errors = load_schema(TEMPLATES / "qa-round.schema.json").validate(data)
    if errors:
        raise Rejected(*(f"{manifest_relative(source)} {error}" for error in errors))
    if data["results"] != source:
        raise Rejected(f"{manifest_relative(source)} names results {data['results']}, not {source}")
    return data


def _matches(manifest_path: str, junit_path: str) -> bool:
    return manifest_path == junit_path or manifest_path.endswith(f"/{junit_path}") or \
        junit_path.endswith(f"/{manifest_path}")


def scenario_specs(manifest: dict, junit_specs: tuple[str, ...]) -> list[dict]:
    """Manifest spec entries of one scenario (its JUnit `file` paths); every spec of the round when the report
    names none or names one the manifest lacks."""
    found = [entry for entry in manifest["specs"] if any(_matches(entry["path"], spec) for spec in junit_specs)]
    if junit_specs and len(found) >= len(junit_specs):
        return found
    return list(manifest["specs"])


def specs_sha256(entries: list[dict]) -> str:
    """Identity of a set of spec files (path + content hash), order-independent."""
    return canonical_sha256(sorted(({"path": item["path"], "sha256": item["sha256"]} for item in entries),
                                   key=lambda item: item["path"]))


def _snapshot(run_dir: Path, source: str, spec: str) -> list[str]:
    path = run_dir / snapshot_relative(source, spec)
    try:
        return path.read_text(encoding="utf-8").splitlines(keepends=True)
    except (OSError, UnicodeDecodeError):
        return []


def fix_diff(run_dir: Path, before: str, after: str, entries: list[dict]) -> str:
    """Unified diff of a scenario's spec files between two rounds' snapshots (secrets and e-mails redacted)."""
    lines: list[str] = []
    for entry in entries:
        old, new = _snapshot(run_dir, before, entry["path"]), _snapshot(run_dir, after, entry["path"])
        lines += difflib.unified_diff(old, new, fromfile=f"a/{entry['path']}", tofile=f"b/{entry['path']}")
    return "".join(redact(line.rstrip("\n")) + "\n" for line in lines)


def diff_counts(diff: str) -> tuple[int, int]:
    """(added, removed) lines of a unified diff."""
    body = [line for line in diff.split("\n") if not line.startswith(("+++", "---"))]
    return sum(1 for line in body if line.startswith("+")), sum(1 for line in body if line.startswith("-"))


def fix_relative(scenario_id: str, run_number: int) -> str:
    return f"{FIX_DIR}/{scenario_id}-{run_number}.diff"
