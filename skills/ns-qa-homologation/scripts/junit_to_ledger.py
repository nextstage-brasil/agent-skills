#!/usr/bin/env python3
"""Merge one runner round (one JUnit file or a round folder of files) into qa-ledger.json. Stdlib only.

One round = one explicit runner invocation (retries forced to 0): Cypress writes one JUnit file per spec, so the
round folder results/<round>/ is merged whole (several --junit files = the files of one round folder). Test cases
map to runner-lane scenarios by exact tokens in the test case name, classname or enclosing testsuite names.
Runs created by 0.13.0+: bare ``@S-n`` credits only from a spec file the scenario declares (ledger ``specs``, copied
from plan.yml), or the exact test title listed in that file's ``cases``; unknown spec file, undeclared file or an
issue-prefixed tag = unmapped hint, never credit. Runs created by 0.9.0-0.12.x: ``@<iid>:S-n`` / ``@<iid>:AC-n``
(bare = route hint). Older runs: bare tags. Outside 0.13.0+ ``@AC-n`` alone must resolve to exactly one runner
scenario. Other tokens (``@smoke``) are ignored. Per mapped scenario: one history run appended (outcome, change,
health unknown, source; failure = first message line of a failed case, secrets and e-mails redacted; spec = the
case's or nearest suite's `file`), a junit evidence entry per report file (sha256), and the triage replay applied
when terminal (references/execution-lanes.md, references/runner-rounds.md, references/test-design.md).

Runs created by 0.9.0+ also bind the run to its round manifest (qa_runner.py command): the round folder needs
runner/results-<round>.json, the target URL must be the ledger environment.url, every run records target_url and
spec_sha256 (spec_fix = changed spec files, none = unchanged; a spec fix writes raw/spec-fix/S-<n>-<k>.diff), the
ledger records the E2E commit, and a report whose content already backs another report is refused.

Usage:
  junit_to_ledger.py --ledger RUN_DIR/qa-ledger.json --junit results/<round>/ | results/<name>.xml
                     [--junit results/<round>/<name>.xml]... [--change S-<n>=<none|env_reset|reseed|spec_fix>]...
                     [--dry-run] [--verbose]

Exit codes (same contract as qa_gate.py; 1 never returned by design):
  0  merged (at least one scenario got a run); ledger written unless --dry-run.
     "stall": true = a closed fail/flaky/blocked scenario passed in this round
     ("ignored_terminal" entry with "contradicts": true): stop and ask the human
  2  rejected: unsafe path, DOCTYPE/ENTITY, malformed or non-JUnit XML, no test case maps to a runner scenario,
     round already merged or partly listed, copied report, round without manifest / other target URL / moved E2E
     commit (0.9.0+), spec_fix without a spec change or a spec change declared none, triage protocol break,
     ledger schema invalid; nothing written
  3  invalid input: unreadable file, invalid JSON, bad usage
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

MIN_PYTHON = (3, 9)
if sys.version_info < MIN_PYTHON:
    print(json.dumps({"mode": "junit_to_ledger", "ok": False, "errors": ["python >= 3.9 required"]}))
    sys.exit(3)

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_artifacts import run_created_since  # noqa: E402
from qa_common import ID_DIGITS, JUNIT_KIND, InvalidInput, Rejected, canonical_sha256, id_key  # noqa: E402
from qa_common import write_text_atomic  # noqa: E402
from qa_junit_rules import RESULTS_DIR, JunitCase, ScenarioResult, TagScope, map_cases, parse_reports  # noqa: E402
from qa_junit_rules import scenario_result  # noqa: E402
from qa_junit_sets import (  # noqa: E402
    ReportSet,
    check_listed,
    copies,
    fingerprints,
    read_set,
    resolve_set,
    source_from_args,
)
from qa_ledger_rules import load_valid_ledger  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402
from qa_rounds import ROUNDS_SINCE, diff_counts, fix_diff, fix_relative, load_manifest, manifest_relative  # noqa: E402
from qa_rounds import scenario_specs, specs_sha256  # noqa: E402
from qa_schema_lite import SchemaLiteError, load_schema  # noqa: E402
from qa_triage_rules import RUN_CHANGES, TriageError, replay  # noqa: E402

EXIT_OK = 0
EXIT_REJECTED = 2
EXIT_INVALID = 3
TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
_CHANGE_ARG = re.compile(rf"S-{ID_DIGITS}")
MODE = "junit_to_ledger"
_REASON_KEYS = {"not_run": "not_run_reason", "blocked": "blocked_reason"}


@dataclass
class _MergeReport:
    junit_path: str
    junit_sha256: str
    testcases: int = 0
    files: dict = field(default_factory=dict)
    scenarios: list[dict] = field(default_factory=list)
    unmapped: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    ignored_terminal: list[dict] = field(default_factory=list)

    def as_dict(self, written: bool) -> dict:
        return {
            "ok": True,
            "errors": [],
            "junit": {"path": self.junit_path, "sha256": self.junit_sha256, "testcases": self.testcases,
                      "files": self.files},
            "scenarios": self.scenarios,
            "unmapped": self.unmapped,
            "skipped": self.skipped,
            "ignored_terminal": self.ignored_terminal,
            "stall": any(entry["contradicts"] for entry in self.ignored_terminal),
            "written": written,
        }


@dataclass
class _Round:
    """The round being merged: its reports, its manifest (0.9.0+ runs) and the files a spec fix writes."""

    report_set: ReportSet
    digests: dict[str, str]  # sha256 of the bytes per report file
    run_dir: Path
    strict: bool
    manifest: dict | None = None
    diffs: dict[str, str] = field(default_factory=dict)  # run-dir path -> diff text, written with the ledger

    def since(self, version: str) -> bool:
        """Run created by skill `version` or later (run.json skill_version)."""
        return run_created_since(self.run_dir, version)


def _parse_changes(values: list[str]) -> dict[str, str]:
    changes: dict[str, str] = {}
    for value in values:
        scenario_id, _, change = value.partition("=")
        if not _CHANGE_ARG.fullmatch(scenario_id) or change not in RUN_CHANGES:
            raise InvalidInput(f"--change {value!r} must be S-<n>=<{'|'.join(RUN_CHANGES)}>")
        if scenario_id in changes:
            raise InvalidInput(f"--change {scenario_id} given twice")
        changes[scenario_id] = change
    return changes


def _set_status(scenario: dict, status: str, triage: str | None, reason: str | None = None) -> None:
    scenario["status"], scenario["triage"] = status, triage
    for owner, key in _REASON_KEYS.items():
        if owner != status:
            scenario.pop(key, None)
        elif reason is not None:
            scenario[key] = reason


def _attempt(result: ScenarioResult, change: str, path: str) -> dict:
    """History entry of one runner run; failure (fail only) + spec come from the report (failure card)."""
    attempt = {"outcome": result.outcome, "change": change, "health": "unknown", "signals": [],
               "suggested_class": None, "source": path}
    if result.failure is not None:
        attempt["failure"] = result.failure
    if result.spec is not None:
        attempt["spec"] = result.spec
    return attempt


def _previous_spec(scenario: dict) -> tuple[str, str] | None:
    """(source, spec_sha256) of the scenario's last runner run that recorded its spec files."""
    for attempt in reversed(scenario["history"]):
        if "spec_sha256" in attempt:
            return attempt["source"], attempt["spec_sha256"]
    return None


def _bind_round(scenario: dict, attempt: dict, result: ScenarioResult, current: _Round) -> None:
    """0.9.0+ runs: target URL + spec identity on the run; spec_fix proven by a changed spec (diff kept)."""
    manifest = current.manifest
    entries = scenario_specs(manifest, result.specs)
    attempt["target_url"] = manifest["base_url"]
    attempt["spec_sha256"] = specs_sha256(entries)
    previous = _previous_spec(scenario)
    if previous is None:
        return
    changed = previous[1] != attempt["spec_sha256"]
    if attempt["change"] == "spec_fix" and not changed:
        raise Rejected(f"{scenario['id']}: --change spec_fix but its spec files are unchanged since {previous[0]} "
                       "(a fix changes the spec; an unchanged re-run is change none)")
    if attempt["change"] == "none" and changed:
        raise Rejected(f"{scenario['id']}: spec files changed since {previous[0]} but --change is none (declare "
                       f"--change {scenario['id']}=spec_fix, or run the same spec files)")
    if attempt["change"] == "spec_fix":
        diff = fix_diff(current.run_dir, previous[0], current.report_set.source, entries)
        relative = fix_relative(scenario["id"], len(scenario["history"]) + 1)
        current.diffs[relative] = diff
        added, removed = diff_counts(diff)
        attempt["fix_diff"] = {"path": relative, "sha256": hashlib.sha256(diff.encode("utf-8")).hexdigest(),
                               "added": added, "removed": removed}


def _apply_run(scenario: dict, result: ScenarioResult, change: str, current: _Round, resets: int) -> dict:
    path = current.report_set.source
    attempt = _attempt(result, change, path)
    if current.manifest is not None:
        _bind_round(scenario, attempt, result, current)
    scenario["history"].append(attempt)
    scenario["attempts"] = len(scenario["history"])
    cited = {entry["path"] for entry in scenario["evidence"] if entry["kind"] == JUNIT_KIND}
    scenario["evidence"].extend({"kind": JUNIT_KIND, "path": relative, "sha256": current.digests[relative]}
                                for relative in current.report_set.files if relative not in cited)
    try:
        decision = replay(scenario["history"], resets, strict=current.strict)
    except TriageError as exc:
        raise Rejected(f"/scenarios/{scenario['id']}/history: {exc}") from exc
    if decision.terminal:
        _set_status(scenario, decision.status, decision.triage)
    else:  # in progress: never leave an earlier terminal status (e.g. pass) standing
        _set_status(scenario, "not_run", decision.triage, f"triage in progress: next action {decision.action}")
    return {"next_action": decision.action, "status": scenario["status"], "triage": scenario["triage"]}


def _closed_status(scenario: dict, resets: int, strict: bool) -> str | None:
    """Terminal non-pass status of the recorded history (None: open, passed, or protocol break left to _apply_run)."""
    if not scenario["history"]:
        return None
    try:
        decision = replay(scenario["history"], resets, strict=strict)
    except TriageError:
        return None
    return decision.status if decision.terminal and decision.status != "pass" else None


def _merge(ledger: dict, cases: list[JunitCase], changes: dict[str, str], report: _MergeReport,
           current: _Round) -> None:
    already = sorted(
        item["id"] for item in ledger["scenarios"]
        if any(attempt.get("source") == report.junit_path for attempt in item["history"])
    )
    if already:
        raise Rejected(f"{report.junit_path} already merged into {', '.join(already)}")
    scope = TagScope.for_run(ledger["issue"]["dev"], current.since)
    per_scenario, unmapped = map_cases(cases, ledger["scenarios"], scope)
    report.unmapped.extend(unmapped)
    unknown = sorted(set(changes) - set(per_scenario), key=id_key)
    if unknown:
        raise Rejected(f"--change {', '.join(unknown)}: scenario not mapped by this report")
    by_id = {item["id"]: item for item in ledger["scenarios"]}
    resets = ledger["environment"]["resets"]
    for scenario_id in sorted(per_scenario, key=id_key):
        labels = [case.label for case in per_scenario[scenario_id]]
        observed = scenario_result(per_scenario[scenario_id])
        outcome = observed.outcome
        if outcome == "skipped":
            report.skipped.append({"scenario": scenario_id, "testcases": labels})
            continue
        closed = _closed_status(by_id[scenario_id], resets, current.strict)
        if closed is not None:  # shared spec re-run: a closed fail/flaky/blocked scenario takes no more runs
            report.ignored_terminal.append({
                "scenario": scenario_id, "status": closed, "outcome": outcome, "testcases": labels,
                # a closed fail/flaky/blocked scenario passing unchanged: never ignored, stall for the human
                "contradicts": outcome == "pass",
            })
            continue
        result = _apply_run(by_id[scenario_id], observed, changes.get(scenario_id, "none"), current, resets)
        report.scenarios.append({"id": scenario_id, "outcome": outcome, "testcases": labels, **result})
    if not report.scenarios:
        raise Rejected(f"{report.junit_path}: no test case recorded a run for a runner scenario",
                       *(f"{item['testcase']}: {item['reason']}" for item in report.unmapped))


def _cited_fingerprints(ledger: dict, run_dir: Path) -> dict[str, str]:
    """Content identity of every JUnit file the ledger already cites (unreadable ones are the gate's concern)."""
    paths = sorted({entry["path"] for item in ledger["scenarios"] for entry in item["evidence"]
                    if entry["kind"] == JUNIT_KIND})
    found: dict[str, str] = {}
    for relative in paths:
        try:
            found.update(fingerprints(read_set(run_dir, ReportSet(relative, (relative,)))))
        except (Rejected, InvalidInput):
            continue
    return found


def _bind_manifest(ledger: dict, current: _Round, prints: dict[str, str]) -> None:
    """0.9.0+ runs: round folder with its manifest, aimed at the run environment, same E2E commit, no copies."""
    source = current.report_set.source
    if not current.report_set.is_folder:
        raise Rejected(f"{source}: runs created by {ROUNDS_SINCE}+ merge the round folder results/<round>/ that "
                       "qa_runner.py command prepared (one runner invocation = one round)")
    manifest = load_manifest(current.run_dir, source)
    if manifest is None or manifest["phase"] != "Q6":
        raise Rejected(f"{source}: no Q6 round manifest {manifest_relative(source)}: build the runner command with "
                       "qa_runner.py command, run it, then merge its round folder")
    url = ledger["environment"]["url"]
    if manifest["base_url"] != url:
        raise Rejected(f"{source}: the runner targeted {manifest['base_url']}, but the run environment is {url}: "
                       "these results describe another build")
    recorded = ledger.get("e2e_commit")
    if recorded is not None and recorded != manifest["e2e_commit"]:
        raise Rejected(f"{source}: E2E commit {manifest['e2e_commit'][:12]} differs from the ledger e2e_commit "
                       f"{recorded[:12]}: one run, one E2E commit")
    problems = copies(prints, _cited_fingerprints(ledger, current.run_dir))
    if problems:
        raise Rejected(*problems)
    ledger["e2e_commit"] = manifest["e2e_commit"]
    current.manifest = manifest


def _run(args: argparse.Namespace) -> dict:
    ledger_path = Path(args.ledger)
    run_dir = ledger_path.resolve().parent
    changes = _parse_changes(args.change)
    ledger = load_valid_ledger(ledger_path, load_schema(TEMPLATES / "qa-ledger.schema.json"))
    source, listed = source_from_args(args.junit, RESULTS_DIR)
    report_set = resolve_set(run_dir, source, RESULTS_DIR)
    check_listed(report_set, listed)
    raws = read_set(run_dir, report_set)
    digests = {relative: hashlib.sha256(raw).hexdigest() for relative, raw in raws}
    current = _Round(report_set, digests, run_dir, strict=run_created_since(run_dir, ROUNDS_SINCE))
    if current.strict:
        _bind_manifest(ledger, current, fingerprints(raws))
    scope = TagScope.for_run(ledger["issue"]["dev"], current.since)
    cases = parse_reports(raws, scope)
    set_digest = digests[source] if not report_set.is_folder else canonical_sha256(sorted(digests.values()))
    report = _MergeReport(junit_path=source, junit_sha256=set_digest, testcases=len(cases), files=digests)
    _merge(ledger, cases, changes, report, current)
    if not args.dry_run:
        for relative, text in current.diffs.items():
            target = run_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            write_text_atomic(target, text)
        write_text_atomic(ledger_path, json.dumps(ledger, indent=2) + "\n")
    return report.as_dict(written=not args.dry_run)


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):
        Output(MODE).emit({"ok": False, "errors": [f"usage: {message}"]})
        sys.exit(EXIT_INVALID)


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = _Parser(description="ns-qa-homologation: merge one JUnit report into qa-ledger.json")
    parser.add_argument("--ledger", required=True, metavar="QA_LEDGER_JSON")
    parser.add_argument("--junit", required=True, action="append", metavar="results/ROUND/",
                        help="round folder or one report file, relative to the ledger's run dir; repeat for the "
                             "files of one round folder")
    parser.add_argument("--change", action="append", default=[], metavar="S-N=CHANGE",
                        help="what changed before this run for that scenario (default none)")
    parser.add_argument("--dry-run", action="store_true", help="print the merge; do not write the ledger")
    add_verbose(parser)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv if argv is not None else sys.argv[1:])
    output = Output(MODE, verbose=args.verbose, errors_dir=Path(args.ledger).resolve().parent)
    try:
        payload, code = _run(args), EXIT_OK
    except Rejected as exc:
        payload, code = {"ok": False, "errors": exc.errors}, EXIT_REJECTED
    except InvalidInput as exc:
        payload, code = {"ok": False, "errors": exc.errors}, EXIT_INVALID
    except SchemaLiteError as exc:
        payload, code = {"ok": False, "errors": [f"bundled schema unsupported: {exc}"]}, EXIT_INVALID
    if payload.get("written"):
        output.wrote = [args.ledger]
    output.emit(payload)
    return code


if __name__ == "__main__":
    sys.exit(main())
