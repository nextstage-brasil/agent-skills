#!/usr/bin/env python3
"""Adherence citations (ledger adherence[].cites): what proves that a scenario shows an AC. Stdlib only.

An `adherent: true` decision must cite proof that belongs to its scenario (references/homologation-judge.md):
  junit_case  JUnit file or round folder of the scenario, with a test case mapped to it and tagged @S-<n> and
              @AC-<n> (runs created by 0.9.0-0.12.x: @<iid>:S-<n> and @<iid>:AC-<n>); runs created by 0.13.0+: the
              case comes from a spec the scenario declares (mapping), or its title is listed in that spec's cases
  spec_line   <spec>:<line>, spec = a file this scenario ran (ledger history `spec`); the line must assert
  evidence    a capture of this scenario (not junit: cite junit_case instead)
  assertion   an assertion record of this scenario whose expectation was met (match true)
Belonging is checked by --check-ledger (run dir only); the assertion on a spec line by qa_judge.py, which knows
where the run's E2E worktree is.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from qa_common import ASSERTION_KIND, JUNIT_KIND
from qa_junit_rules import JunitCase, listed_case

# Assertion call on a spec line: expect(...), .should(...), assert..., .toHave...(...), .toBe...(...).
_ASSERTION = re.compile(r"\bexpect\s*\(|\.should\s*\(|\bassert\w*\s*[.(]|\.toHave\w*\s*\(|\.toBe\w*\s*\(")
_SPEC_LINE = re.compile(r"^(?P<path>[^:]+):(?P<line>[1-9][0-9]{0,6})$")

# Test cases a JUnit file maps to each scenario ({scenario id: cases}), or why the file is unreadable.
CasesOf = Callable[[str], "dict[str, list[JunitCase]] | str"]


@dataclass(frozen=True)
class Proofs:
    """What the ledger gate can read to judge a citation: JUnit cases per report/round, the tag text the run
    expects, assertion records by evidence path (record dict, or why it is unusable)."""

    cases_of: CasesOf
    tag: Callable[[str], str] = lambda identifier: f"@{identifier}"
    assertion_of: Callable[[str], "dict | str"] = lambda ref: f"{ref} not readable"


def _split_spec_line(ref: str) -> tuple[str, int] | None:
    match = _SPEC_LINE.match(ref)
    return (match.group("path"), int(match.group("line"))) if match else None


def _junit_case_problem(scenario: dict, ac: str, ref: str, proofs: Proofs) -> str | None:
    cited = {entry["path"] for entry in scenario["evidence"] if entry["kind"] == JUNIT_KIND}
    cited |= {attempt["source"] for attempt in scenario["history"] if "source" in attempt}
    if ref not in cited:
        return f"junit_case {ref} is not a junit evidence of {scenario['id']}"
    cases = proofs.cases_of(ref)
    if isinstance(cases, str):
        return f"junit_case {ref} unreadable: {cases}"
    tagged = [case for case in cases.get(scenario["id"], [])
              if (scenario["id"] in case.scenarios and ac in case.criteria) or listed_case(scenario, case)]
    if tagged:
        return None
    tags = f"{proofs.tag(scenario['id'])} {proofs.tag(ac)}"
    if scenario.get("specs"):
        return (f"junit_case {ref}: no test case of a spec {scenario['id']} declares tagged {tags} or listed in its "
                "cases")
    return f"junit_case {ref}: no test case tagged {tags}"


def _spec_line_problem(scenario: dict, ref: str) -> str | None:
    parsed = _split_spec_line(ref)
    if parsed is None:
        return f"spec_line {ref} must be <spec path>:<line number>"
    specs = {attempt["spec"] for attempt in scenario["history"] if "spec" in attempt}
    if parsed[0] not in specs:
        return f"spec_line {ref}: {parsed[0]} is not a spec this scenario ran (ledger history spec)"
    return None


def _evidence_problem(scenario: dict, ref: str) -> str | None:
    captures = {entry["path"] for entry in scenario["evidence"] if entry["kind"] not in (JUNIT_KIND, ASSERTION_KIND)}
    if ref in captures:
        return None
    return (f"evidence {ref} is not a capture of {scenario['id']} (a JUnit file is cited as junit_case, an assertion "
            "record as assertion)")


def _assertion_problem(scenario: dict, ref: str, proofs: Proofs) -> str | None:
    records = {entry["path"] for entry in scenario["evidence"] if entry["kind"] == ASSERTION_KIND}
    if ref not in records:
        return f"assertion {ref} is not an assertion record of {scenario['id']}"
    record = proofs.assertion_of(ref)
    if isinstance(record, str):
        return f"assertion {record}"
    return None if record["match"] is True else f"assertion {ref} has match false: it shows the AC unmet"


def _cite_problem(scenario: dict, ac: str, cite: dict, proofs: Proofs) -> str | None:
    """Why one citation does not belong to (scenario, ac); None = it does."""
    kind, ref = cite["kind"], cite["ref"]
    if kind == "junit_case":
        return _junit_case_problem(scenario, ac, ref, proofs)
    if kind == "spec_line":
        return _spec_line_problem(scenario, ref)
    if kind == "assertion":
        return _assertion_problem(scenario, ref, proofs)
    return _evidence_problem(scenario, ref)


def decision_problems(decision: dict, scenario: dict, proofs: Proofs) -> list[str]:
    """Every cited proof belongs to the scenario; an adherent decision cites at least one."""
    problems = [problem for cite in decision.get("cites", [])
                for problem in [_cite_problem(scenario, decision["ac"], cite, proofs)] if problem]
    if decision["adherent"] and not decision.get("cites"):
        problems.append(f"{decision['scenario']}/{decision['ac']} adherent without cites: cite the proof "
                        "(junit_case, spec_line, evidence or assertion of this scenario)")
    return problems


def spec_line_problems(adherence: Iterable[dict], roots: list[Path]) -> list[str]:
    """Each cited spec line exists in the first root holding the spec and calls an assertion."""
    problems = []
    for decision in adherence:
        for cite in decision.get("cites", []):
            parsed = _split_spec_line(cite["ref"]) if cite["kind"] == "spec_line" else None
            if parsed is None:
                continue
            problem = _line_problem(parsed[0], parsed[1], roots)
            if problem:
                problems.append(f"adherence {decision['scenario']}/{decision['ac']} spec_line {cite['ref']}: {problem}")
    return problems


def _line_problem(spec: str, number: int, roots: list[Path]) -> str | None:
    if Path(spec).is_absolute() or ".." in Path(spec).parts:
        return "spec path must be relative to the E2E root (no '..')"
    path = next((root / spec for root in roots if (root / spec).is_file() and not (root / spec).is_symlink()), None)
    if path is None:
        return "spec file not found in the run's E2E worktree"
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as exc:
        return f"spec file unreadable ({exc})"
    if number > len(lines):
        return f"line {number} past the end of the file ({len(lines)} lines)"
    if not _ASSERTION.search(lines[number - 1]):
        return "line has no assertion (expect(, .should(, assert, .toHave…, .toBe…)"
    return None
