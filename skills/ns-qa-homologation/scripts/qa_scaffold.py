#!/usr/bin/env python3
"""Deterministic scaffolds of ns-qa-homologation artifacts (qa_run.py). Pure functions on parsed data; stdlib only.

The agent writes only judgment content (ACs, scenarios, adherence, triage signals). What can be copied from other
artifacts is built here, so its shape is right by construction and no schema has to be read on the normal path:
  ledger_skeleton  Q6 start: qa-ledger.json from run.json + env.json + acceptance.yml + plan.yml
  with_resource    run.json created_resources entry, at creation
  with_phase       run.json phases[] entry + phase (last gate passed)
Callers validate the result (schema, --check-run rules) before writing it.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

from qa_common import Rejected
from qa_judge_rules import DATA_REALISM
from qa_ledger_rules import PENDING_EXECUTION

_CRITERION_KEYS = ("id", "text", "source", "criticality")
_SCENARIO_KEYS = ("id", "covers", "type", "lane", "specs")  # specs: declared spec files (runner lane, optional)
_EXTERNAL_PROVIDER = "url"


@dataclass(frozen=True)
class BrowserTool:
    """Q6 browser tool chosen by the capability probe (references/browser-tools.md); name none = no tool."""

    name: str
    missing: tuple[str, ...] = ()

    def as_dict(self) -> dict:
        return {"name": self.name, "missing": list(self.missing)}


def _env_url(env: dict, name: str) -> str:
    found = [item.get("url") for item in env.get("urls") or [] if isinstance(item, dict) and item.get("name") == name]
    if len(found) != 1 or not isinstance(found[0], str) or not found[0]:
        raise Rejected(f"env.json has no single url named {name!r} (Q5 records the run environment urls)")
    return found[0]


def _ledger_mr(run: dict) -> dict | None:
    if "mr" not in run:
        raise Rejected("run.json has no mr pin (run created before 0.9.0, or Q1 not passed): Q1 pins it first")
    pinned = run["mr"]
    return None if pinned is None else {"ref": pinned["ref"], "commit": pinned["head_sha"]}


def _environment(env: dict, url_name: str) -> dict:
    commit = env.get("commit")
    if not isinstance(commit, str) or not commit:
        raise Rejected("env.json has no observed commit (qa-env info / environment.version_url, Q5 step 5)")
    health = env.get("health")
    if health not in ("ok", "failed"):
        raise Rejected(f"env.json health {health!r} must be ok or failed")
    resets = (env.get("attempts") or {}).get("env_reset", 0)
    return {"commit": commit, "url": _env_url(env, url_name), "health": health, "resets": resets}


def _data_source(env: dict, scenario_id: str) -> str:
    """Least real data_source seeded for the scenario (env.json data[]; no scenarios list = every scenario)."""
    sources = [item.get("data_source") for item in env.get("data") or [] if isinstance(item, dict)
               and (not item.get("scenarios") or scenario_id in item["scenarios"])]
    known = [source for source in sources if source in DATA_REALISM]
    return min(known, key=DATA_REALISM.__getitem__) if known else "real"


def _residual_state(run: dict, env: dict) -> list[dict]:
    """provider url: every seeded entity stays behind (nothing is run-owned); script: removed with the env."""
    if run["environment"]["provider"] != _EXTERNAL_PROVIDER:
        return []
    return [{"entity": item["entity"], "ref": item["ref"],
             "reason": "seeded in an environment the run does not own (provider url): never removed by the run"}
            for item in env.get("data") or [] if isinstance(item, dict) and item.get("entity") and item.get("ref")]


def _scenario(item: dict, env: dict, tool: BrowserTool | None) -> dict:
    scenario = {key: copy.deepcopy(item[key]) for key in _SCENARIO_KEYS if key in item}
    scenario.update(status="not_run", not_run_reason=PENDING_EXECUTION, attempts=0, triage=None,
                    data_source=_data_source(env, item["id"]), evidence=[], history=[])
    if item["lane"] == "browser":
        if tool is None:
            raise Rejected(f"{item['id']} is a browser scenario: probe the browser tool first "
                           "(references/browser-tools.md) and pass --browser-tool <id|none>")
        scenario["tool"] = tool.as_dict()
    return scenario


def ledger_skeleton(run: dict, env: dict, acceptance: dict, plan: dict, url_name: str,
                    tool: BrowserTool | None) -> dict:
    """qa-ledger.json at Q6 start: every planned scenario not_run "pending execution", in plan order."""
    if not isinstance(env, dict):
        raise Rejected("env.json must be a JSON object")
    return {
        "ledger_version": 1,
        "run_id": run["run_id"],
        "issue": copy.deepcopy(run["issue"]),
        "mr": _ledger_mr(run),
        "environment": _environment(env, url_name),
        "criteria": [{key: item[key] for key in _CRITERION_KEYS} for item in acceptance["criteria"]],
        "scenarios": [_scenario(item, env, tool) for item in plan["scenarios"]],
        "findings": [],
        "residual_state": _residual_state(run, env),
        "judge_rounds": [],
    }


def with_resource(run: dict, resource: dict) -> dict:
    """run.json copy with `resource` appended to created_resources (registration at creation)."""
    updated = copy.deepcopy(run)
    updated["created_resources"].append(resource)
    return updated


def with_phase(run: dict, phase: str, state: str, at: str, note: str | None) -> dict:
    """run.json copy with the phases[] entry of `phase` replaced; `passed` also moves `phase` (last gate passed:
    a complement round passing Q4 again resumes at Q5)."""
    updated = copy.deepcopy(run)
    entry = {"phase": phase, "state": state, "updated_at": at, **({"note": note} if note else {})}
    index = next((i for i, item in enumerate(updated["phases"]) if item["phase"] == phase), None)
    if index is None:
        updated["phases"].append(entry)
    else:
        updated["phases"][index] = entry
    if state == "passed":
        updated["phase"] = phase
    return updated
