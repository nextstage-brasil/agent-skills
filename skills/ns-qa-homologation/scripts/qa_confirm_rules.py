#!/usr/bin/env python3
"""Ledger checks on what proves an outcome (runs created by 0.9.0+). Stdlib only.

Each check takes the ledger context of qa_ledger_rules (duck-typed: ledger, run_dir, scenarios, strict) and
returns error strings:
  - browser lane: a pass shows an assertion record with match true, a fail one with match false; no record read
    through a capability the tool lacks (scripts/qa_assertions.py);
  - runner lane: a confirmed defect (fail + PRODUCT) on a critical/high AC was cross-checked in the browser lane
    (cross_check confirmed, backed by an assertion record with match false) or states no_tool
    (references/failure-triage.md).
"""

from __future__ import annotations

from typing import Callable

from qa_assertions import capability_problems, outcome_problems, scenario_records, unmet

_CROSS_CHECK_CRITICALITY = ("critical", "high")
_ACCEPTED_CROSS_CHECKS = ("confirmed", "no_tool")


def assertion_records(ctx) -> list[str]:
    """Assertion evidence is readable, read through a capability the tool has, and backs the browser outcome."""
    if not ctx.strict:
        return []
    errors = []
    for scenario in ctx.scenarios:
        records, problems = scenario_records(ctx.run_dir, scenario)
        if "tool" in scenario:
            problems += capability_problems(scenario, records)
        if scenario["lane"] == "browser" and scenario["tool"]["name"] != "none":
            problems += outcome_problems(scenario, records)
        errors.extend(f"/scenarios/{scenario['id']}: {problem}" for problem in problems)
    return errors


def _needs_cross_check(ctx, scenario: dict) -> bool:
    criticality = {item["id"]: item["criticality"] for item in ctx.ledger["criteria"]}
    return (scenario["lane"] == "runner" and (scenario["status"], scenario["triage"]) == ("fail", "PRODUCT")
            and any(criticality.get(ac) in _CROSS_CHECK_CRITICALITY for ac in scenario["covers"]))


def cross_check(ctx) -> list[str]:
    """A runner-confirmed defect on a critical/high AC is seen in the browser too, or the tool gap is stated."""
    if not ctx.strict:
        return []
    errors = []
    for scenario in ctx.scenarios:
        if not _needs_cross_check(ctx, scenario):
            continue
        where = f"/scenarios/{scenario['id']}"
        value = scenario["history"][-1].get("cross_check") if scenario["history"] else None
        if value not in _ACCEPTED_CROSS_CHECKS:
            errors.append(f"{where}: confirmed defect on a critical/high AC needs cross_check confirmed (scenario "
                          f"steps repeated in the browser lane) or no_tool on its last run; got {value}")
            continue
        records, _problems = scenario_records(ctx.run_dir, scenario)
        if value == "confirmed" and not unmet(records):
            errors.append(f"{where}: cross_check confirmed needs an assertion record with match false (what the "
                          "browser showed instead of the expected result)")
    return errors


CONFIRM_CHECKS: tuple[Callable, ...] = (assertion_records, cross_check)
