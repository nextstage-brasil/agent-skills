#!/usr/bin/env python3
"""QA profile checks: schema, cross-field rules, effective autonomy. Stdlib only."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

from qa_automation_rules import AUTOMATION_LEVEL, git_profile_problems, normalize_repo_path, repo_path_problem
from qa_common import SKILL_VERSION, InvalidInput
from qa_i18n import DEFAULT_LANGUAGE, languages, resolve_language
from qa_schema_lite import SchemaLite
from qa_yaml_lite import YamlLiteError, extract_yaml_block, parse

_LEVELS = ("L0", "L1", "L2", "L3")
_INFERRED_CAP = "L1"
# Highest level whose phases exist in this skill version (caps a declared level above it).
IMPLEMENTED_MAX_LEVEL = "L3"
_IMPLEMENTED_REASON = f"phases above {IMPLEMENTED_MAX_LEVEL} not implemented in this skill version"
_NO_PROVIDER_LEVEL = "L0"
_NO_PROVIDER_REASON = "environment.provider none: nothing to execute; run is plan + local report"
# Browser tool ids of references/browser-tools.md (capability map), in its order.
KNOWN_BROWSER_TOOLS = ("playwright-mcp", "claude-in-chrome", "claude-browser-pane", "cursor-ide-browser")
_PLACEHOLDER = re.compile(r"^<[^<>]+>$")
# One status entry of tracker.status_source: key, then a quoted or plain label (trailing comment ignored).
_STATUS_KEY_LINE = re.compile(
    r"^[ \t]*(status_[a-z0-9_]+)[ \t]*:[ \t]*(?:\"([^\"\n]*)\"|'([^'\n]*)'|([^#\n]*?))[ \t]*(?:#.*)?$",
    re.MULTILINE,
)
_JUDGE_WEIGHT_TOTAL = 10.0
_WEIGHT_TOLERANCE = 1e-9
_PUBLISHING_LEVELS = ("L2", "L3")
PII_NONE = "none_on_screens"
_NO_EFFECT = object()
# Keys removed in 0.7.0: fixed values (the skill behaves the same whatever the profile says) and keys no script
# reads. Old profiles keep validating: the key is dropped with a warning; a fixed key holding another value is an
# error (no other value ever had a meaning).
DEPRECATED_KEYS = {
    ("tracker", "kind"): "gitlab-mcp",
    ("environment", "isolation"): "slot",
    ("auth", "profile_under_test"): _NO_EFFECT,
    ("execution", "runner_retries_during_verification"): 0,
    ("execution", "budget", "max_scenarios"): _NO_EFFECT,
    ("execution", "budget", "on_checkpoint"): "ask",
    ("execution", "budget", "on_stall"): "ask",
    ("data", "location"): "disposable_env",
    ("evidence", "pii_masking"): "dom",
    ("evidence", "keep_on_upload_failure"): _NO_EFFECT,
    ("cleanup", "scope"): "run_owned_only",
    ("cleanup", "on_failure"): "keep",
    ("verdict", "flaky_on_critical_cap"): "with_reservations",
    ("verdict", "derived_critical_cap"): "with_reservations",
    ("judge", "on_below_min"): "complete",
    ("policy", "verdict_publish"): "final",
    ("policy", "publish_comment"): "on_approval",
    ("policy", "set_status_labels"): "auto",
    ("policy", "open_e2e_mr"): "auto",
    ("policy", "runner_none_critical_cap"): "with_reservations",
    ("policy", "close_issues"): "never",
    ("policy", "log_spent_time"): "never",
}
# Placeholder hints: which `<...>` lines a QA lead may delete. Paths without list indexes.
_REQUIRED_HINT = "required"
_OPTIONAL_HINT = "optional: delete the line"
PLACEHOLDER_HINTS = {
    "tracker.qa_issues.project": "required when qa_issues.mode is separate_project; else delete the line",
    "tracker.qa_issues.signal.title_prefix": _OPTIONAL_HINT,
    "tracker.qa_issues.signal.labels": _OPTIONAL_HINT,
    "tracker.ignore_authors": _OPTIONAL_HINT,
    "auth.credentials_file": _OPTIONAL_HINT,
    "auth.session_check.keys": "optional: delete the session_check line",
    "execution.e2e_root": "required when runner is cypress or playwright",
    "execution.e2e_git.base_branch": "required at L3; below L3 delete the e2e_git block",
    "evidence.pii_fields": f"required at L2+: CSS selectors to mask, or {PII_NONE}; L1: delete the line and every "
                           "screenshot stays unpublishable",
    "data.seed.ref": "required when seed.kind is api or script",
}
# Schema errors that read as a regex get a plain-language hint, keyed by the error's JSON pointer (no indexes).
_PATTERN_HINTS = {
    "/language": "use a BCP 47 tag such as pt-BR or en",
    "/tracker/status_sync": "use the KEY from status_source (e.g. status_in_progress), not the label",
    "/tracker/status_result": "use the KEY from status_source (e.g. status_homologated), not the label",
    "/auth/credentials_env": "environment variable NAME in UPPER_SNAKE_CASE, never its value",
    "/evidence/dir": "keep {run_id} in the path, e.g. docs/qa/{run_id}",
    "/execution/e2e_git/commit_language": "use a BCP 47 tag such as pt-BR or en",
}


@dataclass
class ProfileReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    inferred: list[str] = field(default_factory=list)
    declared_level: str | None = None
    effective_level: str | None = None
    level_caps: list[str] = field(default_factory=list)
    profile_sha256: str | None = None
    provider: str | None = None
    env_cache_sha256: str | None = None  # provider auto: recipe hash run.json pins at Q0

    def add_cap(self, level: str, reason: str) -> None:
        """Extra cap found outside the profile (environment cache): effective = min(effective, level)."""
        if self.effective_level is None:
            return
        if _LEVELS.index(level) < _LEVELS.index(self.effective_level):
            self.effective_level = level
        if _LEVELS.index(level) < _LEVELS.index(self.declared_level):
            self.level_caps.append(reason)

    def as_dict(self) -> dict:
        return {
            "ok": not self.errors,
            "errors": self.errors,
            "warnings": self.warnings,
            "inferred": self.inferred,
            "autonomy_declared": self.declared_level,
            "autonomy_effective": self.effective_level,
            "autonomy_caps": self.level_caps,
            "profile_sha256": self.profile_sha256,
            "env_cache_sha256": self.env_cache_sha256,
            "skill_version": SKILL_VERSION,
        }


def _iter_scalars(node: object, path: str = ""):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from _iter_scalars(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _iter_scalars(value, f"{path}.{index}")
    else:
        yield path, node


def _without_indexes(path: str) -> str:
    return ".".join(part for part in path.split(".") if not part.isdigit())


def _placeholder_errors(data: dict) -> list[str]:
    return [
        f"{path}: unfilled placeholder {value} ({PLACEHOLDER_HINTS.get(_without_indexes(path), _REQUIRED_HINT)})"
        for path, value in _iter_scalars(data)
        if isinstance(value, str) and _PLACEHOLDER.match(value)
    ]


def _with_hint(error: str) -> str:
    """Schema pattern errors read as a regex: append the plain-language hint for that key."""
    pointer, _, detail = error.partition(": ")
    if not detail.startswith("does not match"):
        return error
    key = "/" + "/".join(part for part in pointer.strip("/").split("/") if not part.isdigit())
    hint = next((text for prefix, text in _PATTERN_HINTS.items() if key == prefix or key.startswith(prefix + "/")),
                None)
    return f"{error} (hint: {hint})" if hint else error


def _drop_deprecated(data: dict) -> tuple[list[str], list[str]]:
    """Remove 0.7.0-deprecated keys in place: (errors, warnings)."""
    errors, warnings = [], []
    for path, fixed in DEPRECATED_KEYS.items():
        parent = data
        for part in path[:-1]:
            parent = parent.get(part) if isinstance(parent, dict) else None
        if not isinstance(parent, dict) or path[-1] not in parent:
            continue
        value = parent.pop(path[-1])
        dotted = ".".join(path)
        if fixed is _NO_EFFECT:
            warnings.append(f"{dotted}: removed in 0.7.0 (no script reads it): delete the line")
        elif value == fixed and type(value) is type(fixed):
            warnings.append(f"{dotted}: removed in 0.7.0 (fixed behaviour, always {fixed}): delete the line")
        else:
            errors.append(f"{dotted}: removed in 0.7.0; only {fixed} was ever valid (behaviour fixed): delete the line")
    return errors, warnings


def _pii_problems(data: dict) -> tuple[list[str], list[str]]:
    """L2+ publishes screenshots: evidence.pii_fields must say what to mask, or none_on_screens explicitly."""
    evidence = data.get("evidence")
    if not isinstance(evidence, dict):
        return [], []
    publishing = data.get("autonomy_level") in _PUBLISHING_LEVELS
    if "pii_fields" not in evidence:
        if publishing:
            return [f"evidence.pii_fields: required at {data['autonomy_level']} (CSS selectors to mask, or "
                    f"{PII_NONE} when screens never show personal data)"], []
        return [], []
    if evidence["pii_fields"] == []:
        return [], ["evidence.pii_fields: [] = nothing masked: every screenshot is unpublishable "
                    f"(set selectors, or {PII_NONE})"]
    return [], []


def _language_warnings(data: dict) -> list[str]:
    tag = data.get("language")
    if not isinstance(tag, str) or resolve_language(tag) is not None:
        return []
    return [f"language: no bundled report labels for {tag} ({', '.join(languages())}): report renders in "
            f"{DEFAULT_LANGUAGE}"]


def _judge_weight_errors(data: dict) -> list[str]:
    weights = (data.get("judge") or {}).get("weights")
    if not isinstance(weights, dict) or not weights:
        return []
    numbers = [value for value in weights.values() if isinstance(value, (int, float))]
    if len(numbers) != len(weights):
        return []
    total = sum(numbers)
    if abs(total - _JUDGE_WEIGHT_TOTAL) > _WEIGHT_TOLERANCE:
        return [f"judge.weights: must sum to {_JUDGE_WEIGHT_TOTAL:g}, got {total:g}"]
    return []


def _configured_status_keys(data: dict) -> list[tuple[str, str]]:
    """(profile path, status_source key) of every status key; *_from may be one key or a list."""
    tracker = data.get("tracker") or {}
    keys: list[tuple[str, str]] = []
    for section in ("status_sync", "status_result", "dev_result"):
        for name, value in (tracker.get(section) or {}).items():
            values = value if isinstance(value, list) else [value]
            keys.extend((f"tracker.{section}.{name}", item) for item in values if isinstance(item, str))
    return keys


def status_labels(text: str) -> dict[str, str]:
    """status_* key -> label name from the status_source text (uncommented lines; empty label = absent)."""
    labels = {}
    for match in _STATUS_KEY_LINE.finditer(text):
        label = next((group for group in match.groups()[1:] if group is not None), "").strip()
        if label:
            labels[match.group(1)] = label
    return labels


def _status_key_warnings(data: dict, repo: Path) -> list[str]:
    """Absent status keys are skipped + logged at run time, never an error."""
    source = (data.get("tracker") or {}).get("status_source")
    if not isinstance(source, str) or _PLACEHOLDER.match(source):
        return []
    path = (repo / source).resolve()
    if not path.is_file():
        return [f"tracker.status_source: {source} not found; every status step will be skipped"]
    try:
        defined = set(status_labels(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError) as exc:
        return [f"tracker.status_source: {source} unreadable ({exc}); every status step will be skipped"]
    return [
        f"{where}: key '{key}' absent from {source}; that status step will be skipped"
        for where, key in _configured_status_keys(data)
        if key not in defined
    ]


def _evidence_dir_warnings(data: dict) -> list[str]:
    directory = (data.get("evidence") or {}).get("dir")
    if isinstance(directory, str) and not directory.startswith("docs/qa/"):
        return [f"evidence.dir: {directory} is outside gitignored docs/qa/; evidence may be versioned"]
    return []


def _browser_tool_warnings(data: dict) -> list[str]:
    preference = (data.get("execution") or {}).get("browser_tool_preference") or []
    return [
        f"execution.browser_tool_preference: unknown tool '{tool}' (known: {', '.join(KNOWN_BROWSER_TOOLS)}); skipped"
        for tool in preference
        if isinstance(tool, str) and tool not in KNOWN_BROWSER_TOOLS
    ]


def _e2e_errors(data: dict) -> list[str]:
    """e2e_git names become git argv (Q8); at L3 the run-owned worktree registers repo_root = e2e_root."""
    execution = data.get("execution") or {}
    git = execution.get("e2e_git")
    errors = git_profile_problems(git, _PLACEHOLDER.match) if isinstance(git, dict) else []
    pattern = git.get("branch_pattern") if isinstance(git, dict) else None
    if (data.get("autonomy_level") == AUTOMATION_LEVEL and isinstance(pattern, str) and not _PLACEHOLDER.match(pattern)
            and "{run_id}" not in pattern):
        errors.append("execution.e2e_git.branch_pattern must contain {run_id} at L3: one E2E branch per run, so a "
                      "re-homologation of the same issue never reuses a branch or MR (e.g. qa/{iid}-{run_id})")
    root = execution.get("e2e_root")
    if data.get("autonomy_level") == AUTOMATION_LEVEL and isinstance(root, str) and not _PLACEHOLDER.match(root):
        problem = repo_path_problem(normalize_repo_path(root), "e2e_root")
        if problem:
            errors.append(f"execution.{problem} (L3: worktree repo_root inside the project)")
    return errors


def _min_level(*levels: str) -> str:
    return _LEVELS[min(_LEVELS.index(level) for level in levels)]


def _effective_level(declared: str, inferred: list[str], provider: object) -> tuple[str, list[str]]:
    caps: list[tuple[str, str]] = [(IMPLEMENTED_MAX_LEVEL, _IMPLEMENTED_REASON)]
    if provider == "none":
        caps.append((_NO_PROVIDER_LEVEL, _NO_PROVIDER_REASON))
    if inferred:
        caps.append((_INFERRED_CAP, f"{len(inferred)} inferred field(s) cap autonomy at {_INFERRED_CAP}"))
    effective = _min_level(declared, *(level for level, _ in caps))
    reasons = [reason for level, reason in caps if _LEVELS.index(level) < _LEVELS.index(declared)]
    return effective, reasons


def _checked(raw: bytes, schema: SchemaLite) -> tuple[ProfileReport, dict | None]:
    """Report + profile data without deprecated keys (None when the YAML block is not a mapping)."""
    report = ProfileReport(profile_sha256=hashlib.sha256(raw).hexdigest())
    parsed = parse(extract_yaml_block(raw.decode("utf-8")))
    if not isinstance(parsed.data, dict):
        report.errors.append("/: profile YAML block must be a mapping")
        return report, None
    data = parsed.data
    report.inferred = parsed.inferred
    report.warnings.extend(
        f"{path}: comment mentions 'inferred' but does not start with it; treated as inferred"
        for path in parsed.unclear_inferred
    )
    deprecated_errors, deprecated_warnings = _drop_deprecated(data)
    report.errors.extend(deprecated_errors)
    report.warnings.extend(deprecated_warnings)
    report.errors.extend(_with_hint(error) for error in schema.validate(data))
    report.errors.extend(_placeholder_errors(data))
    pii_errors, pii_warnings = _pii_problems(data)
    report.errors.extend(pii_errors)
    report.warnings.extend(pii_warnings)
    report.warnings.extend(_language_warnings(data))
    report.errors.extend(_judge_weight_errors(data))
    report.errors.extend(_e2e_errors(data))
    report.warnings.extend(_evidence_dir_warnings(data))
    report.warnings.extend(_browser_tool_warnings(data))
    declared = data.get("autonomy_level")
    provider = (data.get("environment") or {}).get("provider")
    report.provider = provider if isinstance(provider, str) else None
    if declared in _LEVELS:
        report.declared_level = declared
        if not report.errors:
            report.effective_level, report.level_caps = _effective_level(declared, report.inferred, provider)
    return report, data


def _auto_script_errors(data: dict, repo: Path) -> list[str]:
    """A project's own qa-env script wins over the generic driver: provider auto must not shadow it."""
    environment = data.get("environment") or {}
    script = environment.get("script")
    if environment.get("provider") != "auto" or not isinstance(script, str) or _PLACEHOLDER.match(script):
        return []
    if (repo / script).is_file():
        return [f"environment.script: {script} exists, and the project's own qa-env script takes priority over "
                "the generic driver: set environment.provider: script (or delete the script line)"]
    return []


def check_profile(profile_path: Path, repo: Path, schema: SchemaLite) -> ProfileReport:
    """Raises OSError / YamlLiteError when the profile cannot be read or parsed."""
    report, data = _checked(profile_path.read_bytes(), schema)
    if data is not None:
        report.errors.extend(_auto_script_errors(data, repo))
        report.warnings.extend(_status_key_warnings(data, repo))
    return report


def load_valid_profile(profile_path: Path, repo: Path, schema: SchemaLite) -> dict:
    """Profile data (deprecated keys dropped) for scripts that act on it; validated with the Q0 rules (any error ->
    InvalidInput)."""
    try:
        report = check_profile(profile_path, repo, schema)
        if report.errors:
            raise InvalidInput(*(f"profile {error}" for error in report.errors))
        _report, data = _checked(profile_path.read_bytes(), schema)
        return data
    except OSError as exc:
        raise InvalidInput(f"profile: {exc.strerror or exc}") from exc
    except (YamlLiteError, UnicodeDecodeError) as exc:
        raise InvalidInput(f"profile: {exc}") from exc
