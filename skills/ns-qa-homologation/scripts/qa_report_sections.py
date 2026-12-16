#!/usr/bin/env python3
"""Section builders of the rendered report.md (qa_report_rules.render). Stdlib only. Pure.

Tree (references/report-rendering.md): §1 summary, §2 failure cards first, §3 criteria, §4 what was tested,
§5 evidence, §6 affected screens/APIs, §7 technical details (raw ids), §8 completeness and next steps.
§1 and §8 never state a score, percentage or verdict label at L2+ (the published summary block does).
"""

from __future__ import annotations

from typing import Callable

from qa_artifacts import evidence_folder
from qa_i18n import Labels
from qa_markdown import blocks, cell, code, details, slot, table, text
from qa_report_rounds import commit_rows, cross_check_value, fix_diff_blocks, got_value, issue_scope_lines
from qa_report_rounds import rerun_tag, rounds_block
from qa_summary import Summary, summary_block

STATUS_ORDER = ("pass", "fail", "flaky", "blocked", "not_run")
CARD_STATUSES = ("fail", "blocked", "flaky")
_PRODUCT = "PRODUCT"
_ENVIRONMENT = ("ENV", "DATA")
_DEV_STATUSES = ("fail", "flaky")
_SHA_PREFIX = 12
_RERUN = {  # (command for one spec file, tag filter appended when the scenario is found by its tag)
    "cypress": ("npx cypress run --spec {spec}", " --env grepTags={tag}"),
    "playwright": ("npx playwright test {spec}", ' -g "{tag}"'),
}


def _ids(values) -> str:
    return ", ".join(values)


def _item_table(labels: Labels, rows: list[list[str]]) -> list[str]:
    """Two-column Item | Value table (rows already rendered)."""
    return table([labels.text("col_item"), labels.text("col_value")], rows)


class ReportView:
    """Run artifacts indexed for rendering + the labels of the report language."""

    def __init__(self, inputs, labels: Labels):
        self.inputs = inputs
        self.labels = labels
        self.criteria = {item["id"]: item for item in inputs.acceptance["criteria"]}
        self.planned = {item["id"]: item for item in inputs.plan["scenarios"]}
        ledger = inputs.ledger if inputs.executed else None
        self.scenarios = list(ledger["scenarios"]) if ledger else []
        self.results = {item["id"]: item for item in (inputs.verdict or {}).get("criteria", [])}

    @property
    def executed(self) -> bool:
        return self.inputs.executed

    def card_scenarios(self) -> list[dict]:
        return [item for item in self.scenarios if item["status"] in CARD_STATUSES]

    def title_of(self, scenario_id: str) -> str:
        return (self.planned.get(scenario_id) or {}).get("title", scenario_id)

    def count(self, status: str) -> int:
        return sum(1 for item in self.scenarios if item["status"] == status)

    def screenshots(self) -> list[tuple[str, dict]]:
        return [(scenario["id"], entry) for scenario in self.scenarios for entry in scenario["evidence"]
                if entry["kind"] == "screenshot"]

    def evidence_folder(self) -> str:
        return evidence_folder(self.inputs.run) or "evidence"

    def label(self, prefix: str, raw: object) -> str:
        return self.labels.value(prefix, raw)


# --- §1 -------------------------------------------------------------------------------------------------------


def _actions(view: ReportView) -> str:
    labels = view.labels
    dev = [item["id"] for item in view.scenarios if item["triage"] == _PRODUCT and item["status"] in _DEV_STATUSES]
    qa = [item["id"] for item in view.scenarios
          if item["status"] in ("blocked", "not_run", "flaky") and item["id"] not in dev]
    nothing = labels.text("action_nothing")
    return labels.text("next_action",
                       dev=labels.text("action_fix", ids=_ids(dev)) if dev else nothing,
                       qa=labels.text("action_recheck", ids=_ids(qa)) if qa else nothing)


def _level_lines(view: ReportView) -> list[str]:
    level = view.inputs.run["level"]
    if level["declared"] == level["effective"]:
        return []
    head = view.labels.text("level_downgrade", declared=level["declared"], effective=level["effective"])
    return [f"- {head}", *(f"  - {text(cap)}" for cap in level["caps"])]


def _section_summary(view: ReportView, slots: dict[str, str]) -> list[str]:
    labels = view.labels
    heading = [f"## 1. {labels.text('s1')}"]
    conclusion = slot("conclusion", slots.get("conclusion", ""))
    if not view.executed:
        plan = view.inputs.plan
        derived = sum(1 for item in view.criteria.values() if item["source"] == "derived")
        counts = labels.text("plan_counts", criteria=len(view.criteria), derived=derived,
                             scenarios=len(plan["scenarios"]), areas=len(plan["areas"]))
        return blocks(heading, [f"- {counts}", f"- {labels.text('plan_only')}", *issue_scope_lines(view),
                                *_level_lines(view)], conclusion)
    results = view.results.values()
    proven = sum(1 for item in results if item["status"] == "pass")
    failing = [item for item in view.scenarios if item["status"] != "pass"]
    counts = labels.text("counts", proven=proven, total=len(view.results),
                         product=sum(1 for item in failing if item["triage"] == _PRODUCT),
                         environment=sum(1 for item in failing if item["triage"] in _ENVIRONMENT))
    local = []
    if view.inputs.run["level"]["effective"] == "L1":  # nothing is published at L1: the report states results
        local = summary_block(Summary.from_results(view.inputs.verdict, view.inputs.judgment), labels)
    return blocks(heading, local, [f"- {counts}", f"- {_actions(view)}", *issue_scope_lines(view),
                                   *_level_lines(view)], conclusion)


# --- §2 failure cards -----------------------------------------------------------------------------------------


def _covers(view: ReportView, ids: list[str]) -> str:
    return ", ".join(f"{ac} ({view.label('criticality', view.criteria[ac]['criticality'])})"
                     if ac in view.criteria else ac for ac in ids)


def _seeded_for(item: object, scenario_id: str) -> bool:
    """env.json data[] entry used by the scenario: no `scenarios` list = seeded for every scenario."""
    if not isinstance(item, dict) or not isinstance(item.get("ref"), str):
        return False
    scenarios = item.get("scenarios")
    return not isinstance(scenarios, list) or scenario_id in scenarios


def _test_data(view: ReportView, scenario_id: str) -> str:
    entries = [item for item in (view.inputs.env or {}).get("data", []) if _seeded_for(item, scenario_id)]
    return ", ".join(f"{cell(item.get('entity', ''))} {code(item['ref'])}" for item in entries)


def _steps(planned: dict) -> str:
    return " · ".join(f"{number}. {cell(step)}" for number, step in enumerate(planned.get("steps", []), start=1))


def _expected(view: ReportView, scenario: dict, planned: dict) -> str:
    parts = [f"{ac}: {cell(view.criteria[ac]['text'])}" for ac in scenario["covers"] if ac in view.criteria]
    if planned.get("expect"):
        parts.append(cell(planned["expect"]))
    return " · ".join(parts)


def _rerun(view: ReportView, scenario: dict) -> str:
    template = _RERUN.get(view.inputs.runner)
    specs = [item["spec"] for item in scenario["history"] if item.get("spec")]
    if scenario["lane"] != "runner" or template is None or not specs:
        return ""
    command, tag_filter = template
    tag = rerun_tag(view, scenario, specs[-1])
    return code(command.format(spec=specs[-1]) + (tag_filter.format(tag=tag) if tag else ""))


def _reproduced(view: ReportView, scenario: dict) -> str:
    fails = [item for item in scenario["history"] if item["outcome"] == "fail"]
    if not fails:
        return ""
    key = "reproduced_healthy" if all(item["health"] == "ok" for item in fails) else "reproduced_runs"
    return view.labels.text(key, fails=len(fails), runs=len(scenario["history"]))


def _cause(view: ReportView, scenario: dict) -> str:
    if scenario["triage"]:
        return view.label("triage", scenario["triage"])
    return view.labels.text("cause_unclassified")


def _evidence_rows(view: ReportView, scenario: dict) -> list[list[str]]:
    labels = view.labels
    rows = []
    for entry in scenario["evidence"]:
        masked = "—"
        if entry["kind"] == "screenshot":
            masked = labels.text("yes") if entry.get("pii_scrubbed") is True else labels.text("no")
        rows.append([cell(view.label("evidence", entry["kind"])), code(entry["path"]),
                     code(entry["sha256"][:_SHA_PREFIX]), masked])
    return rows


def _evidence_table(view: ReportView, scenario: dict) -> list[str]:
    labels = view.labels
    headers = [labels.text("col_kind"), labels.text("col_file"), "sha256", labels.text("col_masked")]
    return table(headers, _evidence_rows(view, scenario))


def _history(scenario: dict) -> str:
    return " → ".join(f"{item['outcome']}/{item['change']}/{item['health']}" for item in scenario["history"]) or "—"


def _technical(view: ReportView, scenario: dict) -> list[str]:
    rows = [["lane", code(scenario["lane"])], ["status", code(scenario["status"])],
            ["triage", code(scenario["triage"] or "null")], ["data_source", code(scenario["data_source"])],
            ["attempts", str(scenario["attempts"])], ["history", cell(_history(scenario))]]
    sources = sorted({item["source"] for item in scenario["history"] if item.get("source")})
    if sources:
        rows.append(["source", ", ".join(code(item) for item in sources)])
    if scenario.get("tool"):
        tool = scenario["tool"]
        rows.append(["tool", f"{code(tool['name'])} (missing: {_ids(tool.get('missing', [])) or '—'})"])
    labels = view.labels
    return details(text(labels.text("technical")), _item_table(labels, rows))


def _card(view: ReportView, scenario: dict, slots: dict[str, str]) -> list[str]:
    labels = view.labels
    planned = view.planned.get(scenario["id"], {})
    rows = [
        ("card_criteria", cell(_covers(view, scenario["covers"]))),
        ("card_where", cell(planned.get("entry", ""))),
        ("card_data", _test_data(view, scenario["id"])),
        ("card_steps", _steps(planned)),
        ("card_expected", _expected(view, scenario, planned)),
        ("card_got", got_value(view, scenario)),
        ("card_rerun", _rerun(view, scenario)),
        ("card_reproduced", _reproduced(view, scenario)),
        ("card_cause", cell(_cause(view, scenario))),
    ]
    cross_check = cross_check_value(view, scenario)
    if cross_check:
        rows.append(("card_cross_check", cross_check))
    if scenario.get("blocked_reason"):
        rows.insert(6, ("card_reason", cell(scenario["blocked_reason"])))
    body_rows = [[cell(labels.text(key)), value or "—"] for key, value in rows]
    summary = (f"<b>{text(scenario['id'])} · {text(view.title_of(scenario['id']))}</b> — "
               f"{text(view.label('status', scenario['status']))} · {text(_covers(view, scenario['covers']))}")
    note = f"card-note:{scenario['id']}"
    evidence = details(text(labels.text("evidence_count", count=len(scenario["evidence"]))),
                       _evidence_table(view, scenario)) if scenario["evidence"] else []
    body = blocks(table(["", ""], body_rows), slot(note, slots.get(note, "")), fix_diff_blocks(view, scenario),
                  evidence, _technical(view, scenario))
    return details(summary, body, is_open=True)


def _section_failures(view: ReportView, slots: dict[str, str]) -> list[str]:
    labels = view.labels
    if not view.executed:
        return blocks([f"## 2. {labels.text('s2', count=0)}"], [labels.text("plan_only")])
    cards = view.card_scenarios()
    heading = [f"## 2. {labels.text('s2', count=len(cards))}"]
    blocked = [f"- {labels.text('run_blocked', reason=text(reason))}"
               for reason in (view.inputs.judgment or {}).get("blocked_reasons", [])]
    if not cards and not blocked:
        return blocks(heading, [labels.text("none")])
    return blocks(heading, blocked, *(_card(view, scenario, slots) for scenario in cards))


# --- §3 criteria ----------------------------------------------------------------------------------------------


def _criterion_block(view: ReportView, criterion: dict) -> list[str]:
    labels = view.labels
    covering = [item for item in view.inputs.plan["scenarios"] if criterion["id"] in item["covers"]]
    status = {item["id"]: item["status"] for item in view.scenarios}
    lines = []
    for planned in covering:
        result = f" — {text(view.label('status', status[planned['id']]))}" if planned["id"] in status else ""
        lines.append(f"- {text(planned['id'])} · {text(planned['title'])}{result}")
    if not lines:
        lines.append(labels.text("ac_uncovered"))
    if criterion.get("assumption"):
        lines += ["", f"{labels.text('assumption')}: {text(criterion['assumption'])}"]
    return details(text(labels.text("ac_covered_by", ac=criterion["id"], count=len(covering))), lines)


def _section_criteria(view: ReportView) -> list[str]:
    labels = view.labels
    criteria = list(view.criteria.values())
    proven = sum(1 for item in view.results.values() if item["status"] == "pass")
    if view.executed:
        title = labels.text("s3", total=len(criteria), proven=proven)
    else:
        title = labels.text("s3_plan", total=len(criteria))
    headers = [labels.text(key) for key in ("col_ac", "col_criterion", "col_result", "col_criticality", "col_source")]
    rows = []
    for item in criteria:
        result = view.results.get(item["id"])
        rows.append([item["id"], cell(item["text"]),
                     cell(view.label("criterion", result["status"])) if result else "—",
                     cell(view.label("criticality", item["criticality"])), cell(view.label("source", item["source"]))])
    return blocks([f"## 3. {title}"], table(headers, rows), *(_criterion_block(view, item) for item in criteria))


# --- §4 what was tested ---------------------------------------------------------------------------------------


def _scenario_row(view: ReportView, planned: dict, extra: list[str]) -> list[str]:
    return [planned["id"], cell(planned["title"]), _ids(planned["covers"]) or "—",
            cell(view.label("type", planned["type"])), cell(view.label("lane", planned["lane"])), *extra]


def _section_tested(view: ReportView) -> list[str]:
    labels = view.labels
    planned = view.inputs.plan["scenarios"]
    base = [labels.text(key) for key in ("col_scenario", "col_title", "col_covers", "col_type", "col_lane")]
    if not view.executed:
        rows = [_scenario_row(view, item, [cell(item["data"]), cell(_ids(item["existing"])),
                                           labels.text("yes") if item["automate"] else labels.text("no")])
                for item in planned]
        headers = base + [labels.text(key) for key in ("col_data", "col_existing", "col_automate")]
        return blocks([f"## 4. {labels.text('s4_plan', count=len(planned))}"],
                      details(text(labels.text("planned_details", count=len(planned))), table(headers, rows)))
    counts = " · ".join(labels.text("status_count", label=view.label("status", status), count=view.count(status))
                        for status in STATUS_ORDER)
    by_id = {item["id"]: item for item in planned}
    passed = [item for item in view.scenarios if item["status"] == "pass"]
    skipped = [item for item in view.scenarios if item["status"] == "not_run"]
    passed_rows = [_scenario_row(view, by_id[item["id"]], [cell(view.label("data", item["data_source"]))])
                   for item in passed if item["id"] in by_id]
    skipped_rows = [_scenario_row(view, by_id[item["id"]], [cell(item.get("not_run_reason", ""))])
                    for item in skipped if item["id"] in by_id]
    parts = [details(text(labels.text("passed_details", count=len(passed))),
                     table(base + [labels.text("col_data")], passed_rows))] if passed else []
    if skipped:
        parts.append(details(text(labels.text("not_executed_details", count=len(skipped))),
                             table(base + [labels.text("col_reason")], skipped_rows)))
    return blocks([f"## 4. {labels.text('s4', count=len(view.scenarios))}"], [counts], *parts)


# --- §5 evidence ----------------------------------------------------------------------------------------------


def _section_evidence(view: ReportView) -> list[str]:
    labels = view.labels
    screenshots = view.screenshots()
    heading = [f"## 5. {labels.text('s5', count=len(screenshots))}"]
    if not view.executed:
        return blocks(heading, [labels.text("plan_only")])
    hidden = [code(entry["path"]) for _scenario, entry in screenshots if entry.get("pii_scrubbed") is not True]
    lines = [f"- {labels.text('evidence_folder', folder=code(view.evidence_folder()))}"]
    if hidden:
        lines.append(f"- {labels.text('not_publishable', files=', '.join(hidden))}")
    per_scenario = [details(text(labels.text("scenario_files", scenario=item["id"], count=len(item["evidence"]))),
                            _evidence_table(view, item)) for item in view.scenarios if item["evidence"]]
    return blocks(heading, lines, *per_scenario)


# --- §6 affected screens / APIs -------------------------------------------------------------------------------


def _verified_by(view: ReportView, area_id: str) -> str:
    covering = [item for item in view.inputs.plan["scenarios"] if area_id in item["areas"]]
    if not view.executed:
        return _ids(item["id"] for item in covering) or view.labels.text("not_verified")
    status = {item["id"]: item["status"] for item in view.scenarios}
    verified = [f"{item['id']} ({view.label('status', status[item['id']])})" for item in covering if item["id"] in status]
    return cell(", ".join(verified)) if verified else view.labels.text("not_verified")


def _section_impact(view: ReportView) -> list[str]:
    labels = view.labels
    areas = view.inputs.plan["areas"]
    rows = [[cell(item["summary"]), cell(view.label("area", item["kind"])), _verified_by(view, item["id"])]
            for item in areas]
    raw = details(text(labels.text("raw_ids")),
                  [*table(["id", "kind", labels.text("col_area")],
                          [[item["id"], code(item["kind"]), cell(item["summary"])] for item in areas]),
                   "", labels.text("impact_files")])
    headers = [labels.text(key) for key in ("col_area", "col_change", "col_verified")]
    return blocks([f"## 6. {labels.text('s6', count=len(areas))}"], table(headers, rows), raw)


# --- §7 technical details -------------------------------------------------------------------------------------


def _rows_block(view: ReportView, key: str, rows: list[tuple[str, str]]) -> list[str]:
    labels = view.labels
    body = _item_table(labels, [[cell(labels.text(name)), value or "—"] for name, value in rows])
    return details(text(labels.text(key)), body)


def _environment_block(view: ReportView) -> list[str]:
    ledger = view.inputs.ledger
    environment, mr = ledger["environment"], ledger["mr"] or {}
    ancestry = view.inputs.ancestry
    proof = ""
    if ancestry:
        proof = f"{code(ancestry['mr_commit'])} → {code(ancestry['env_commit'])} ({cell(ancestry['verified_with'])})"
    return _rows_block(view, "tech_environment", [
        ("row_url", code(environment["url"]) if environment.get("url") else ""),
        ("row_commit", code(environment["commit"]) if environment.get("commit") else ""),
        ("row_health", code(environment["health"])),
        ("row_resets", str(environment["resets"])),
        ("row_mr_commit", code(mr["commit"]) if mr.get("commit") else ""),
        ("row_ancestry", proof),
        ("row_env_recipe", _env_recipe(view)),
        *commit_rows(view),
    ])


def _env_recipe(view: ReportView) -> str:
    """provider auto: the run's one rediscovery and the recipe diff; still failing -> needs review."""
    run = view.inputs.run
    rediscover = run["environment"].get("rediscover")
    if not rediscover:
        return ""
    changed = "; ".join(f"{item['path']}: {item['old']} → {item['new']}" for item in rediscover["changed"]) or "—"
    failed = any(item["phase"] == "Q5" and item["state"] == "failed" for item in run["phases"])
    key = "env_recipe_review" if failed else "env_recipe_rediscovered"
    return cell(view.labels.text(key, signature=rediscover["signature"], changed=changed))


def _run_block(view: ReportView) -> list[str]:
    run = view.inputs.run
    tools = sorted({f"{item['tool']['name']} (missing: {_ids(item['tool'].get('missing', [])) or '—'})"
                    for item in view.scenarios if item.get("tool")})
    level = run["level"]
    return _rows_block(view, "tech_run", [
        ("row_run_id", code(run["run_id"])),
        ("row_level", f"{level['declared']} → {level['effective']}"),
        ("row_level_caps", cell("; ".join(level["caps"]))),
        ("row_profile", code(run["profile_sha256"])),
        ("row_skill_version", code(run["skill_version"]) if run.get("skill_version") else ""),
        ("row_env_cache", code(run["env_cache_sha256"]) if run.get("env_cache_sha256") else ""),
        ("row_browser_tools", cell("; ".join(tools))),
    ])


def _plan_block(view: ReportView) -> list[str]:
    plan = view.inputs.plan
    waivers = "; ".join(f"{item['ac']} {item['type']}: {item['reason']}" for item in plan["waivers"])
    existing = "; ".join(f"{item['id']}: {_ids(item['existing'])}" for item in plan["scenarios"] if item["existing"])
    return _rows_block(view, "tech_plan", [("row_waivers", cell(waivers)), ("col_existing", cell(existing))])


def _verdict_block(view: ReportView) -> list[str]:
    verdict, judgment = view.inputs.verdict, view.inputs.judgment
    missing = "; ".join(f"{item['ac'] or '—'}/{item['scenario'] or '—'}: {item['reason']}"
                        for item in verdict["missing_for_100"])
    mocked = "; ".join(f"{item['scenario']} ({_ids(item['covers'])}): {item['data_source']}"
                       + (f" — {item['mock_reason']}" if item.get("mock_reason") else "") for item in verdict["mocked"])
    gaps = "; ".join(f"{item['dimension']} {item['ref'] or '—'}: {item['reason']}" for item in judgment["missing_for_10"])
    return _rows_block(view, "tech_verdict", [
        ("row_reasons", cell("; ".join(verdict["reasons"]))),
        ("row_caps", cell("; ".join(verdict["caps"]))),
        ("row_missing_100", cell(missing)),
        ("row_blocked_ratio", view.labels.number(verdict["blocked_scenario_ratio"])),
        ("row_mocked", cell(mocked)),
        ("row_judge", cell(f"{judgment['loop']['state']}: {judgment['loop']['reason']}")),
        ("missing_for_10", cell(gaps)),
    ])


def _history_block(view: ReportView) -> list[str]:
    labels = view.labels
    rows = [[item["id"], code(item["status"]), code(item["triage"] or "null"), code(item["data_source"]),
             cell(_history(item))] for item in view.scenarios]
    headers = [labels.text(key) for key in ("col_scenario", "col_status", "col_triage", "col_data", "col_history")]
    return details(text(labels.text("tech_history")), table(headers, rows))


def _findings_block(view: ReportView) -> list[str]:
    labels = view.labels
    findings = view.inputs.ledger["findings"]
    if not findings:
        return []
    rows = [[item["id"], item["scenario"], cell(view.label("severity", item["severity"])), code(item["class"]),
             str(item["reproduced"])] for item in findings]
    headers = ["id", labels.text("col_scenario"), labels.text("col_severity"), labels.text("col_class"),
               labels.text("col_reproduced")]
    return details(text(labels.text("tech_findings")), table(headers, rows))


_GLOSSARY: tuple[tuple[str, str, Callable[[dict], object]], ...] = (
    ("triage", "triage", lambda item: item["triage"]),
    ("lane", "lane", lambda item: item["lane"]),
    ("data", "data_source", lambda item: item["data_source"]),
)


def _glossary_block(view: ReportView) -> list[str]:
    labels = view.labels
    rows = []
    for prefix, name, value_of in _GLOSSARY:
        for value in sorted({value_of(item) for item in view.scenarios if value_of(item)}):
            rows.append([f"{name} {code(value)}", cell(view.label(prefix, value))])
    if not rows:
        return []
    return details(text(labels.text("tech_glossary")), table([labels.text("col_raw"), labels.text("col_meaning")], rows))


def _section_technical(view: ReportView) -> list[str]:
    labels = view.labels
    issue = view.inputs.run["issue"]
    mr = (view.inputs.ledger or {}).get("mr") or {}
    issues = _rows_block(view, "tech_issues", [("row_dev_issue", code(issue["dev"])),
                                               ("row_qa_issue", code(issue["qa"]) if issue["qa"] else ""),
                                               ("row_mr", code(mr["ref"]) if mr.get("ref") else "")])
    parts = [issues, _run_block(view), _plan_block(view)]
    if view.executed:
        parts = [_environment_block(view), *parts, _verdict_block(view), _history_block(view), rounds_block(view),
                 _findings_block(view), _glossary_block(view)]
    return blocks([f"## 7. {labels.text('s7')}"], *parts)


# --- §8 completeness and next steps ---------------------------------------------------------------------------


def _gap_items(view: ReportView, gaps: list[dict]) -> list[str]:
    return [f"- {text(view.label('dimension', item['dimension']))} · {item['ref'] or '—'}" for item in gaps]


def _kept_lines(view: ReportView) -> list[str]:
    kept = view.inputs.kept
    if kept is None:
        return []
    labels = view.labels
    lines = [f"**{labels.text('kept_resources')}**", "", labels.text("kept_after_cleanup", outcome=kept.outcome), ""]
    lines += [f"- {item.kind} {code(item.id)} — {cell(item.detail)}" for item in kept.items] or [labels.text("none")]
    return lines


def _section_completeness(view: ReportView) -> list[str]:
    labels = view.labels
    heading = [f"## 8. {labels.text('s8')}"]
    if not view.executed:
        return blocks(heading, [labels.text("not_scored")], _kept_lines(view))
    judgment = view.inputs.judgment
    actionable = [item for item in judgment["missing_for_10"] if item["actionable"]]
    passive = [item for item in judgment["missing_for_10"] if not item["actionable"]]
    if not judgment["missing_for_10"]:
        upcoming = [labels.text("next_steps_complete")]
    else:
        upcoming = _gap_items(view, actionable) or [labels.text("next_steps_none")]
    steps = [f"**{labels.text('next_steps')}**", "", *upcoming]
    rows = [[cell(view.label("dimension", name)), labels.number(value["weight"]), labels.number(value["ratio"]),
             labels.number(value["points"])] for name, value in judgment["dimensions"].items()]
    breakdown = details(text(labels.text("score_breakdown")),
                        table([labels.text(key) for key in ("col_dimension", "col_weight", "col_ratio", "col_points")],
                              rows))
    missing = details(text(labels.text("missing_for_10")), blocks(
        [f"{labels.text('actionable')}:", "", *(_gap_items(view, actionable) or [labels.text("none")])],
        [f"{labels.text('not_actionable')}:", "", *(_gap_items(view, passive) or [labels.text("none")])]))
    rounds = view.inputs.ledger["judge_rounds"]
    round_lines = ["- " + labels.text("round_line", round=item["round"], before=labels.number(item["score_before"]),
                                       after=labels.number(item["score_after"]), added=_ids(item["added"]) or "—")
                   for item in rounds]
    rounds_block = details(text(labels.text("rounds")), round_lines) if rounds else []
    return blocks(heading, steps, breakdown, missing, rounds_block, _kept_lines(view))


def render_sections(view: ReportView, slots: dict[str, str]) -> list[str]:
    labels = view.labels
    title = [f"# {labels.text('title')} — {text(view.inputs.run['issue']['dev'])}"]
    footer = ["---", "", labels.text("footer", version=view.inputs.skill_version, run_id=view.inputs.run["run_id"])]
    return blocks(title, _section_summary(view, slots), _section_failures(view, slots), _section_criteria(view),
                  _section_tested(view), _section_evidence(view), _section_impact(view), _section_technical(view),
                  _section_completeness(view), footer)
