#!/usr/bin/env python3
"""JUnit reading + test case to scenario mapping for ns-qa-homologation. Stdlib only.

Single source for junit_to_ledger.py (merge) and qa_ledger_rules.py (--check-ledger
re-reads every cited report: a recorded runner outcome must match the file).

Safety: UTF-8 only, no NUL, no DOCTYPE/ENTITY declaration (blocks XXE and entity
expansion), size cap, suite nesting cap. Path confinement + round sets: qa_junit_sets.py.

Credit by run version (run.json skill_version, TagScope): runs created by 0.13.0+ credit bare `@S-n` / `@AC-n` only
from a spec file the scenario declares (plan `specs`), or a test title listed in that file's `cases`; an
issue-prefixed tag is a hint. Runs created by 0.9.0-0.12.x credit `@<iid>:S-n` / `@<iid>:AC-n` (bare = route hint).
Runs created before 0.9.0 credit bare tags.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from qa_common import ID_DIGITS, InvalidInput, Rejected, canonical_sha256, find_duplicates, id_key
from qa_secrets import redact

MAX_JUNIT_BYTES = 32 * 1024 * 1024
MAX_SUITE_DEPTH = 256
RESULTS_DIR = "results"
ISSUE_DIGITS = "[0-9]{1,9}"
_TAG = re.compile(rf"(?<![A-Za-z0-9_@:-])@(?:({ISSUE_DIGITS}):)?(AC|S)-({ID_DIGITS})(?![A-Za-z0-9_:-])")
_FORBIDDEN_DECLARATIONS = ("<!doctype", "<!entity")
_SUITE_TAGS = ("testsuites", "testsuite")
_FAILURE_TAGS = ("failure", "error")
FAILURE_MAX_CHARS = 300
NO_FAILURE_MESSAGE = "(no failure message in the runner report)"
# Spec path recorded for the rerun command: relative, no `..` (ledger schema attempt.spec).
SPEC_PATH = re.compile(r"^(?!.*\.\.)[A-Za-z0-9_@+][A-Za-z0-9._/@+-]*$")
_SCOPED_TAGS_SINCE = "0.9.0"  # runs created by 0.9.0-0.12.x credit issue-scoped tags
DECLARED_SPECS_SINCE = "0.13.0"  # runs created by this version or later credit bare tags from declared specs only
BARE, SCOPED, DECLARED = "bare", "scoped", "declared"


@dataclass(frozen=True)
class TagScope:
    """Which title tags credit a scenario; mode = version that created the run, iid = homologated dev issue number.
    bare (before 0.9.0): bare tags credit. scoped (0.9.0-0.12.x): only `@<iid>:S-n` / `@<iid>:AC-n` credit, bare
    tags are hints. declared (0.13.0+): bare tags credit from declared spec files only (ScenarioMapper), any
    issue-prefixed tag is a hint. Outside declared mode a tag naming another issue never credits (foreign)."""

    iid: str | None = None
    mode: str = BARE

    @classmethod
    def for_run(cls, dev_issue: str, since: Callable[[str], bool]) -> "TagScope":
        """since(version) = run created by that skill version or later."""
        mode = DECLARED if since(DECLARED_SPECS_SINCE) else SCOPED if since(_SCOPED_TAGS_SINCE) else BARE
        return cls(iid=dev_issue.rsplit("#", 1)[1], mode=mode)

    @property
    def declared(self) -> bool:
        return self.mode == DECLARED

    def tag(self, identifier: str) -> str:
        """Tag text the run expects for S-n / AC-n."""
        return f"@{self.iid}:{identifier}" if self.mode == SCOPED and self.iid else f"@{identifier}"

    def classify(self, issue: str) -> str:
        """credit | hint | foreign for a tag carrying `issue` ("" = bare tag)."""
        if self.mode == DECLARED:
            return "hint" if issue else "credit"
        if not issue:
            return "hint" if self.mode == SCOPED else "credit"
        if self.iid is None:
            return "credit"
        return "credit" if issue == self.iid else "foreign"

    def credit_rule(self) -> str:
        """What a test case needs to credit a scenario, for refusal messages."""
        if self.declared:
            return "tag @S-n in a spec file the scenario declares, or list the exact title in that file's cases"
        return f"tag {self.tag('S-n')} / {self.tag('AC-n')}"


@dataclass(frozen=True)
class JunitCase:
    label: str
    outcome: str  # pass | fail | skipped
    scenarios: tuple[str, ...]
    criteria: tuple[str, ...]
    failure: str | None = None  # first message line of the first <failure>/<error> (secrets redacted)
    spec: str | None = None  # `file` attribute of the test case or its nearest suite, when a safe relative path
    hints: tuple[str, ...] = ()  # never credit in this mode: bare tags (scoped), issue-prefixed tags (declared)
    foreign: tuple[str, ...] = ()  # tags of another issue
    title: str = ""  # `name` attribute: what a declared spec's `cases` lists


@dataclass(frozen=True)
class ScenarioResult:
    """What one round (one or several JUnit files) says about one scenario."""

    outcome: str
    failure: str | None
    spec: str | None
    specs: tuple[str, ...] = ()  # every spec file of the scenario's test cases, in document order


def read_safe_xml(path: Path, label: str) -> bytes:
    try:
        if path.stat().st_size > MAX_JUNIT_BYTES:
            raise Rejected(f"{label}: larger than {MAX_JUNIT_BYTES} bytes")
        raw = path.read_bytes()
    except OSError as exc:
        raise InvalidInput(f"{label}: {exc.strerror or exc}") from exc
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Rejected(f"{label}: not UTF-8 ({exc.reason})") from exc
    if "\x00" in text:
        raise Rejected(f"{label}: NUL byte (UTF-16/32 or binary input refused)")
    lowered = text.lower()
    for declaration in _FORBIDDEN_DECLARATIONS:
        if declaration in lowered:
            raise Rejected(f"{label}: {declaration.upper()} declaration refused")
    return raw


def _parse_root(raw: bytes, label: str) -> ElementTree.Element:
    parser = ElementTree.XMLParser(encoding="utf-8")
    try:
        parser.feed(raw)
        root = parser.close()
    except ElementTree.ParseError as exc:
        raise Rejected(f"{label}: not well-formed XML ({exc})") from exc
    if root.tag not in _SUITE_TAGS:
        raise Rejected(f"{label}: root <{root.tag}> is not <testsuites>/<testsuite>")
    return root


def report_fingerprint(raw: bytes, label: str) -> str:
    """Identity of one report's content: elements, attributes and text in document order, whitespace and
    comments ignored. A re-saved or comment-padded copy of a report has the same fingerprint."""
    root = _parse_root(raw, label)
    nodes = [[node.tag, sorted(node.attrib.items()), " ".join((node.text or "").split())] for node in root.iter()
             if isinstance(node.tag, str)]
    return canonical_sha256(nodes)


def _outcome(case: ElementTree.Element) -> str:
    if any(case.find(tag) is not None for tag in _FAILURE_TAGS):
        return "fail"
    return "skipped" if case.find("skipped") is not None else "pass"


def failure_line(text: str) -> str:
    """First non-blank line, secrets/e-mails redacted, at most FAILURE_MAX_CHARS characters."""
    line = next((item.strip() for item in text.splitlines() if item.strip()), "")
    line = redact(" ".join(line.split())) or NO_FAILURE_MESSAGE
    return line if len(line) <= FAILURE_MAX_CHARS else line[:FAILURE_MAX_CHARS - 1] + "…"


def _failure(case: ElementTree.Element) -> str | None:
    node = next((found for found in (case.find(tag) for tag in _FAILURE_TAGS) if found is not None), None)
    if node is None:
        return None
    return failure_line(node.get("message") or node.text or "")


def _spec(value: str | None) -> str | None:
    if not value:
        return None
    value = value[2:] if value.startswith("./") else value
    return value if SPEC_PATH.match(value) else None


def _tags(text: str) -> frozenset[tuple[str, str, str]]:
    """(issue or "", kind, number) per tag."""
    return frozenset(_TAG.findall(text))


def _tag_text(issue: str, kind: str, number: str) -> str:
    return f"@{issue}:{kind}-{number}" if issue else f"@{kind}-{number}"


def _case(element: ElementTree.Element, suite_tags: frozenset, suite_file: str | None, scope: TagScope) -> JunitCase:
    name, classname = element.get("name", ""), element.get("classname", "")
    tags = suite_tags | _tags(f"{classname} {name}")
    kept = {(kind, number) for issue, kind, number in tags if scope.classify(issue) == "credit"}
    return JunitCase(
        label=f"{classname} :: {name}" if classname else name,
        outcome=_outcome(element),
        scenarios=tuple(sorted((f"S-{n}" for kind, n in kept if kind == "S"), key=id_key)),
        criteria=tuple(sorted((f"AC-{n}" for kind, n in kept if kind == "AC"), key=id_key)),
        failure=_failure(element),
        spec=_spec(element.get("file") or suite_file),
        hints=tuple(sorted(_tag_text(*tag) for tag in tags if scope.classify(tag[0]) == "hint")),
        foreign=tuple(sorted(_tag_text(*tag) for tag in tags if scope.classify(tag[0]) == "foreign")),
        title=name,
    )


def _collect(root: ElementTree.Element, label: str, scope: TagScope) -> list[JunitCase]:
    """Document-order walk without recursion; one merged tag set (+ nearest `file`) per suite level; depth capped."""
    found: list[JunitCase] = []
    is_suite = root.tag == "testsuite"
    top_tags = _tags(root.get("name", "")) if is_suite else frozenset()
    stack = [(iter(root), top_tags, root.get("file") if is_suite else None, int(is_suite))]
    while stack:
        children, tags, suite_file, depth = stack[-1]
        child = next(children, None)
        if child is None:
            stack.pop()
        elif child.tag == "testsuite":
            if depth + 1 > MAX_SUITE_DEPTH:  # depth = <testsuite> elements on the path (<testsuites> not counted)
                raise Rejected(f"{label}: testsuite nesting deeper than {MAX_SUITE_DEPTH}")
            stack.append((iter(child), tags | _tags(child.get("name", "")), child.get("file") or suite_file,
                          depth + 1))
        elif child.tag == "testcase":
            found.append(_case(child, tags, suite_file, scope))
    return found


def parse_junit(raw: bytes, label: str, scope: TagScope = TagScope()) -> list[JunitCase]:
    return _collect(_parse_root(raw, label), label, scope)


def parse_reports(raws: list[tuple[str, bytes]], scope: TagScope) -> list[JunitCase]:
    """Test cases of every report file of one round, in file then document order."""
    return [case for label, raw in raws for case in parse_junit(raw, label, scope)]


def _spec_path_problem(path: str) -> str | None:
    """Declared spec path (plan `specs[].path`): relative to the E2E root, no `..`, `.` or empty segment."""
    if not SPEC_PATH.match(path) or any(part in ("", ".") for part in path.split("/")):
        return f"spec path {path!r} must be relative to the E2E root (no leading '/' or './', no '..' or empty segment)"
    return None


def declared_specs_problems(scenario: dict, required: bool) -> list[str]:
    """One scenario's `specs` (plan.yml and its ledger copy): runner lane only, safe paths listed once; required =
    run created by DECLARED_SPECS_SINCE or later, where a runner scenario must declare them."""
    specs = scenario.get("specs")
    if specs is None:
        return [f"runner scenario {scenario['id']} declares no specs (spec files that may credit it; required for "
                f"runs created by {DECLARED_SPECS_SINCE}+)"] if required and scenario["lane"] == "runner" else []
    problems = [f"specs on a {scenario['lane']} scenario (only runner scenarios are credited by spec files)"] \
        if scenario["lane"] != "runner" else []
    paths = [item["path"] for item in specs]
    problems.extend(problem for problem in map(_spec_path_problem, paths) if problem)
    problems.extend(f"spec {path} declared twice" for path in find_duplicates(paths))
    return problems


def declared_spec(scenario: dict, spec: str | None) -> dict | None:
    """The scenario's `specs` entry for this spec file (exact path), or None."""
    return next((entry for entry in scenario.get("specs", []) if spec and entry["path"] == spec), None)


def listed_case(scenario: dict, case: JunitCase) -> bool:
    """Exact test title listed in `cases` of the declared spec the case comes from (reuse of an existing spec whose
    tag numbers came from another issue)."""
    entry = declared_spec(scenario, case.spec)
    return entry is not None and case.title in entry.get("cases", [])


class ScenarioMapper:
    """Maps one test case to runner-lane scenario ids, or explains why it cannot."""

    def __init__(self, scenarios: list[dict], scope: TagScope = TagScope()):
        self._by_id = {item["id"]: item for item in scenarios}
        self._runner = [item for item in scenarios if item["lane"] == "runner"]
        self._scope = scope

    def map(self, case: JunitCase) -> tuple[list[str], list[str]]:
        if self._scope.declared:
            return self._by_declared_specs(case)
        if case.scenarios:
            return self._by_scenario_tags(case)
        if case.criteria:
            return self._by_criteria_tags(case)
        return [], self._untagged_reasons(case)

    def _untagged_reasons(self, case: JunitCase) -> list[str]:
        scope = self._scope
        reasons = [f"{', '.join(case.foreign)} belong(s) to another issue: never credited to #{scope.iid}"] \
            if case.foreign else []
        if case.hints:
            reasons.append(self._hint_reason(case.hints))
        return reasons or [f"no {scope.tag('S-n')} or {scope.tag('AC-n')} tag"]

    def _hint_reason(self, hints: tuple[str, ...]) -> str:
        if self._scope.declared:
            return (f"{', '.join(hints)} carry an issue number (written by a 0.9.0-0.12.x run): hint only, never "
                    "credit; spec tags never carry an issue number (retag to bare @S-n / @AC-n)")
        return (f"{', '.join(hints)} carry no issue number: route hint only, never credit "
                f"(tag {self._scope.tag('S-n')} / {self._scope.tag('AC-n')} in the test title)")

    def _by_scenario_tags(self, case: JunitCase) -> tuple[list[str], list[str]]:
        mapped, reasons = [], []
        for scenario_id in case.scenarios:
            problem = self._tag_problem(case, scenario_id)
            if problem:
                reasons.append(problem)
            else:
                mapped.append(scenario_id)
        return mapped, reasons

    def _tag_problem(self, case: JunitCase, scenario_id: str) -> str | None:
        """Why the case's tag cannot credit scenario_id (ledger, lane, covered ACs); None = it can."""
        scenario = self._by_id.get(scenario_id)
        if scenario is None:
            return f"{self._scope.tag(scenario_id)} not in ledger"
        if scenario["lane"] != "runner":
            return f"{scenario_id} is lane {scenario['lane']}"
        extra = sorted(set(case.criteria) - set(scenario["covers"]), key=id_key)
        if extra:
            return f"{', '.join(self._scope.tag(ac) for ac in extra)} not covered by {scenario_id}"
        return None

    def _by_criteria_tags(self, case: JunitCase) -> tuple[list[str], list[str]]:
        wanted = set(case.criteria)
        candidates = [item["id"] for item in self._runner if wanted <= set(item["covers"])]
        tags = ", ".join(self._scope.tag(ac) for ac in case.criteria)
        if len(candidates) == 1:
            return candidates, []
        if not candidates:
            return [], [f"no runner scenario covers {tags}"]
        return [], [f"ambiguous: {tags} matches {', '.join(candidates)}; tag {self._scope.tag('S-n')}"]

    def _by_declared_specs(self, case: JunitCase) -> tuple[list[str], list[str]]:
        """0.13.0+: credit = spec file declared by the scenario AND (its bare @S-n OR title listed in `cases`)."""
        listed = [item["id"] for item in self._runner if listed_case(item, case)]
        candidates = list(dict.fromkeys([*case.scenarios, *listed]))
        hints = [self._hint_reason(case.hints)] if case.hints else []
        if not candidates:
            return [], self._no_candidate_reasons(case) + hints
        if case.spec is None:
            return [], [f"spec file unknown (no `file` attribute on the test case or its suite): never credited to "
                        f"{', '.join(candidates)}; use a runner reporter that writes it"] + hints
        mapped, reasons = [], []
        for scenario_id in candidates:
            problem = self._declared_problem(case, scenario_id)
            if problem:
                reasons.append(problem)
            else:
                mapped.append(scenario_id)
        return mapped, reasons + hints

    def _no_candidate_reasons(self, case: JunitCase) -> list[str]:
        if case.criteria:
            return [f"{', '.join(self._scope.tag(ac) for ac in case.criteria)} without @S-n: credit needs the "
                    "scenario's @S-n tag or the exact title in its declared spec's cases"]
        return [] if case.hints else ["no @S-n tag and title not listed in a declared spec's cases"]

    def _declared_problem(self, case: JunitCase, scenario_id: str) -> str | None:
        scenario = self._by_id.get(scenario_id)
        if scenario is not None and scenario["lane"] == "runner" and declared_spec(scenario, case.spec) is None:
            return (f"{case.spec} is not a spec {scenario_id} declares (plan specs): hint only, never credit; "
                    "reuse = declare the file (and cases when its tag numbers differ)")
        if scenario is not None and listed_case(scenario, case):
            return None
        return self._tag_problem(case, scenario_id)


def map_cases(cases: list[JunitCase], scenarios: list[dict], scope: TagScope = TagScope()
              ) -> tuple[dict[str, list[JunitCase]], list[dict]]:
    """Test cases per scenario id + one {testcase, reason} per tag that maps nowhere."""
    mapper = ScenarioMapper(scenarios, scope)
    per_scenario: dict[str, list[JunitCase]] = {}
    unmapped: list[dict] = []
    for case in cases:
        mapped, reasons = mapper.map(case)
        unmapped.extend({"testcase": case.label, "reason": reason} for reason in reasons)
        for scenario_id in mapped:
            per_scenario.setdefault(scenario_id, []).append(case)
    return per_scenario, unmapped


def scenario_outcome(cases: list[JunitCase]) -> str:
    """fail if any case failed/errored; skipped if any skipped (no run recorded); else pass."""
    outcomes = {case.outcome for case in cases}
    if "fail" in outcomes:
        return "fail"
    return "skipped" if "skipped" in outcomes else "pass"


def scenario_result(cases: list[JunitCase]) -> ScenarioResult:
    """Outcome + failure line of the first failing case (fail only) + first spec path + every spec path, in
    document order."""
    outcome = scenario_outcome(cases)
    failure = next((case.failure for case in cases if case.outcome == "fail"), None) if outcome == "fail" else None
    specs = tuple(dict.fromkeys(case.spec for case in cases if case.spec))
    return ScenarioResult(outcome, failure, specs[0] if specs else None, specs)
