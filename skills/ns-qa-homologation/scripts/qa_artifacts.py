#!/usr/bin/env python3
"""Run-dir artifact readers shared by qa_gate.py, qa_judge.py and qa_publish_plan.py. Stdlib only."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from qa_common import InvalidInput, Rejected, created_since, load_json, sha256_file
from qa_issue_lines import ISSUE_LINES_FILE, ISSUE_LINES_SINCE, rederive
from qa_junit_rules import DECLARED_SPECS_SINCE
from qa_ledger_rules import LedgerReport, check_ledger
from qa_plan_rules import PlanReport, check_plan
from qa_schema_lite import load_schema
from qa_yaml_lite import YamlLiteError, parse

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"
CARD_FIELDS_SINCE = "0.7.0"  # plan entry/steps/expect + ledger failure required from this run version on
ACCEPTANCE_FILE = "acceptance.yml"
PLAN_FILE = "plan.yml"
RUN_FILE = "run.json"
LEDGER_FILE = "qa-ledger.json"
VERDICT_FILE = "verdict.json"
JUDGMENT_FILE = "qa-judgment.json"
ENV_FILE = "env.json"
CLEANUP_PLAN_FILE = "cleanup-plan.json"
PREVIEW_FILE = "preview.md"  # Q9: the one file the human approves (shown verbatim)


def read_yaml(path: Path) -> object:
    try:
        return parse(path.read_text(encoding="utf-8")).data
    except OSError as exc:
        raise InvalidInput(f"{path.name}: {exc.strerror or exc}") from exc
    except (YamlLiteError, UnicodeDecodeError) as exc:
        raise InvalidInput(f"{path.name}: {exc}") from exc


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise InvalidInput(f"{path.name}: {exc.strerror or exc}") from exc
    except UnicodeDecodeError as exc:
        raise InvalidInput(f"{path.name}: not UTF-8: {exc}") from exc


def read_json(path: Path, label: str) -> object:
    try:
        return load_json(path)
    except ValueError as exc:
        raise InvalidInput(f"{label}: {exc}") from exc


def _plan_gate_passed(run_dir: Path) -> bool:
    """run.json of the run records Q4 passed (plan.yml then must exist)."""
    path = run_dir / RUN_FILE
    if not path.exists():
        return False
    run = read_json(path, RUN_FILE)
    phases = run.get("phases") if isinstance(run, dict) else None
    return isinstance(phases, list) and any(
        isinstance(item, dict) and item.get("phase") == "Q4" and item.get("state") == "passed" for item in phases
    )


def _q4_artifact(run_dir: Path, name: str, schema: str) -> tuple[dict | None, list[str]]:
    """Schema-valid Q2/Q4 artifact of the run (None when absent) + its errors; required once run.json shows Q4
    passed."""
    path = run_dir / name
    if not path.exists():
        missing = _plan_gate_passed(run_dir)
        return None, ([f"{name} missing but {RUN_FILE} shows Q4 passed"] if missing else [])
    data = read_yaml(path)
    errors = load_schema(TEMPLATES / schema).validate(data)
    return (None, [f"{name} {error}" for error in errors]) if errors else (data, [])


def run_plan_for_ledger(run_dir: Path) -> tuple[dict | None, list[str]]:
    """plan.yml of the run (None when absent) + its errors; required once run.json shows Q4 passed."""
    return _q4_artifact(run_dir, PLAN_FILE, "qa-plan.schema.json")


def _run_acceptance_for_ledger(run_dir: Path) -> tuple[dict | None, list[str]]:
    """acceptance.yml of the run (None when absent) + its errors; required once run.json shows Q4 passed."""
    return _q4_artifact(run_dir, ACCEPTANCE_FILE, "qa-acceptance.schema.json")


@dataclass(frozen=True)
class CheckedLedger:
    ledger: object
    plan: dict | None
    report: LedgerReport


def evidence_folder(run: dict) -> str | None:
    """`<evidence_dir>/evidence` of the run's registered evidence_dir (None: none registered)."""
    folders = [item["id"] for item in run["created_resources"] if item["kind"] == "evidence_dir"]
    return f"{folders[0]}/evidence" if folders else None


def _run_skill_version(run_dir: Path) -> str | None:
    """run.json skill_version of the run (None: no run.json, or a run created before 0.7.0)."""
    path = run_dir / RUN_FILE
    run = read_json(path, RUN_FILE) if path.is_file() else None
    version = run.get("skill_version") if isinstance(run, dict) else None
    return version if isinstance(version, str) else None


def run_created_since(run_dir: Path, version: str) -> bool:
    """run.json of the run records skill_version `version` or later (absent run.json / older run: False)."""
    return created_since({"skill_version": _run_skill_version(run_dir)}, version)


def checked_ledger(path: Path, run_dir: Path) -> CheckedLedger:
    """Ledger with the Q6 gate rules (--check-ledger), plan.yml + acceptance.yml included when present/required."""
    ledger = read_json(path, "ledger")
    plan, plan_errors = run_plan_for_ledger(run_dir)
    acceptance, acceptance_errors = _run_acceptance_for_ledger(run_dir)
    report = check_ledger(ledger, run_dir, load_schema(TEMPLATES / "qa-ledger.schema.json"), plan,
                          acceptance=acceptance, run_version=_run_skill_version(run_dir))
    report.errors[:0] = plan_errors + acceptance_errors
    return CheckedLedger(ledger=ledger, plan=plan, report=report)


def _issue_lines(run_dir: Path) -> tuple[dict | None, list[str]]:
    """issue-lines.json re-derived from its description (required for runs created by 0.8.0+; optional before)."""
    path = run_dir / ISSUE_LINES_FILE
    if not path.exists():
        required = run_created_since(run_dir, ISSUE_LINES_SINCE)
        return None, ([f"{ISSUE_LINES_FILE} missing: run qa_issue_lines.py at Q1 (issue criteria lines)"]
                      if required else [])
    data = read_json(path, ISSUE_LINES_FILE)
    errors = [f"{ISSUE_LINES_FILE} {error}" for error in load_schema(TEMPLATES / "qa-issue-lines.schema.json").validate(data)]
    errors = errors or rederive(run_dir, data)
    return (None, errors) if errors else (data, [])


def issue_lines_errors(run_dir: Path) -> list[str]:
    """Q1 exit gate part: issue-lines.json present when required and equal to its re-extraction."""
    return _issue_lines(run_dir)[1]


def checked_plan(run_dir: Path) -> PlanReport:
    """--check-plan: acceptance.yml + plan.yml (+ issue-lines.json completeness from 0.8.0, runner specs from 0.13.0)
    of the run dir."""
    issue_lines, line_errors = _issue_lines(run_dir)
    report = check_plan(
        read_yaml(run_dir / ACCEPTANCE_FILE),
        read_yaml(run_dir / PLAN_FILE),
        load_schema(TEMPLATES / "qa-acceptance.schema.json"),
        load_schema(TEMPLATES / "qa-plan.schema.json"),
        require_card_fields=run_created_since(run_dir, CARD_FIELDS_SINCE),
        issue_lines=issue_lines,
        require_specs=run_created_since(run_dir, DECLARED_SPECS_SINCE),
    )
    report.errors[:0] = line_errors
    return report


def require_profile_pin(run: dict, profile: Path) -> None:
    """The profile in force must be the one hashed at Q0 (run.json profile_sha256): no mid-run policy edits."""
    try:
        actual = sha256_file(profile)
    except OSError as exc:
        raise InvalidInput(f"profile: {exc.strerror or exc}") from exc
    if actual != run["profile_sha256"]:
        raise Rejected(f"profile changed since Q0: sha256 {actual} != run.json profile_sha256 {run['profile_sha256']}")
