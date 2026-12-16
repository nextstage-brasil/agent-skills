#!/usr/bin/env python3
"""Ledger checks binding runner runs to their rounds (runs created by 0.9.0+). Stdlib only.

Each check takes the ledger context of qa_ledger_rules (duck-typed: ledger, run_dir, scenarios, strict,
junit_results) and returns error strings. What they hold (references/runner-rounds.md):
  - a runner run comes from a round folder with its Q6 manifest (qa_runner.py command);
  - the run's target_url = manifest base_url = ledger environment.url (no results from another build);
  - spec_sha256 = the manifest hashes of the scenario's spec files; spec_fix changes it, none keeps it;
  - a spec_fix after a recorded spec carries its diff (file present, hash matching);
  - one E2E commit per run (ledger e2e_commit = every manifest's);
  - no JUnit file has the content of another (a copied report is never a new round).
"""

from __future__ import annotations

import hashlib
from typing import Callable

from qa_common import JUNIT_KIND, InvalidInput, Rejected, find_duplicates
from qa_junit_sets import ReportSet, fingerprints, read_set
from qa_rounds import load_manifest, manifest_relative, scenario_specs, specs_sha256


def _manifest(ctx, source: str, cache: dict) -> dict | str:
    if source not in cache:
        try:
            manifest = load_manifest(ctx.run_dir, source)
        except (Rejected, InvalidInput) as exc:
            manifest = "; ".join(exc.errors)
        if manifest is None or (isinstance(manifest, dict) and manifest["phase"] != "Q6"):
            manifest = f"no Q6 round manifest {manifest_relative(source)} (qa_runner.py command)"
        cache[source] = manifest
    return cache[source]


def _fix_problem(ctx, attempt: dict) -> str | None:
    diff = attempt.get("fix_diff")
    if diff is None:
        return "spec_fix after a recorded spec without fix_diff (merge with junit_to_ledger.py)"
    path = ctx.run_dir / diff["path"]
    if path.is_symlink() or not path.is_file():
        return f"fix_diff {diff['path']} missing"
    if hashlib.sha256(path.read_bytes()).hexdigest() != diff["sha256"]:
        return f"fix_diff {diff['path']} sha256 mismatch (never edit a spec fix diff)"
    return None


def _spec_problems(ctx, scenario: dict, index: int, manifest: dict, previous: str | None) -> list[str]:
    attempt = scenario["history"][index]
    source = attempt["source"]
    problems = []
    url = ctx.ledger["environment"]["url"]
    if manifest["base_url"] != url or attempt.get("target_url") != manifest["base_url"]:
        problems.append(f"target_url {attempt.get('target_url')!r}, round manifest {manifest['base_url']}, "
                        f"environment.url {url}: all three must be the run environment")
    results = ctx.junit_results.get(source)
    observed = results.get(scenario["id"]) if isinstance(results, dict) else None
    expected = specs_sha256(scenario_specs(manifest, observed.specs if observed else ()))
    if attempt.get("spec_sha256") != expected:
        problems.append(f"spec_sha256 differs from the spec files in {manifest_relative(source)} (re-merge with "
                        "junit_to_ledger.py; never hand-edit it)")
        return problems
    if previous is None:
        return problems
    changed = previous != expected
    if attempt["change"] == "spec_fix" and not changed:
        problems.append("change spec_fix but the spec files are unchanged since the previous run")
    elif attempt["change"] == "none" and changed:
        problems.append("spec files changed since the previous run but change is none")
    elif attempt["change"] == "spec_fix":
        problem = _fix_problem(ctx, attempt)
        if problem:
            problems.append(problem)
    return problems


def round_binding(ctx) -> list[str]:
    """Every runner run of a 0.9.0+ run: round folder + manifest, run environment, spec identity, fix diff."""
    if not ctx.strict:
        return []
    cache: dict = {}
    errors = []
    for scenario in ctx.scenarios:
        previous = None
        for index, attempt in enumerate(scenario["history"]):
            if "source" not in attempt:
                continue
            where = f"/scenarios/{scenario['id']}: history run {index + 1}"
            if not attempt["source"].endswith("/"):
                errors.append(f"{where}: source {attempt['source']} must be a round folder results/<round>/")
                continue
            manifest = _manifest(ctx, attempt["source"], cache)
            if isinstance(manifest, str):
                errors.append(f"{where}: {manifest}")
                continue
            errors.extend(f"{where}: {problem}" for problem in _spec_problems(ctx, scenario, index, manifest, previous))
            previous = attempt.get("spec_sha256")
    return errors


def e2e_commit(ctx) -> list[str]:
    """One E2E commit per run: the ledger records the commit every round manifest ran on."""
    if not ctx.strict:
        return []
    sources = sorted({attempt["source"] for scenario in ctx.scenarios for attempt in scenario["history"]
                      if attempt.get("source", "").endswith("/")})
    if not sources:
        return []
    recorded = ctx.ledger.get("e2e_commit")
    if recorded is None:
        return ["/e2e_commit: required once a runner round is merged (junit_to_ledger.py records it)"]
    cache: dict = {}
    return [f"/e2e_commit: {source} ran on {manifest['e2e_commit'][:12]}, ledger says {recorded[:12]}"
            for source in sources for manifest in [_manifest(ctx, source, cache)]
            if isinstance(manifest, dict) and manifest["e2e_commit"] != recorded]


def copied_reports(ctx) -> list[str]:
    """Two cited JUnit files with the same content: one is a copy, never a separate round."""
    if not ctx.strict:
        return []
    paths = sorted({entry["path"] for scenario in ctx.scenarios for entry in scenario["evidence"]
                    if entry["kind"] == JUNIT_KIND})
    prints: dict[str, str] = {}
    for path in paths:
        try:
            prints.update(fingerprints(read_set(ctx.run_dir, ReportSet(path, (path,)))))
        except (Rejected, InvalidInput):
            continue  # unreadable evidence is reported by the evidence file check
    by_print: dict[str, list[str]] = {}
    for path, value in prints.items():
        by_print.setdefault(value, []).append(path)
    return [f"/scenarios: {', '.join(group)} have the same content: a copied report is never a new round"
            for value in find_duplicates(list(prints.values())) for group in [by_print[value]]]


ROUND_CHECKS: tuple[Callable, ...] = (round_binding, e2e_commit, copied_reports)
