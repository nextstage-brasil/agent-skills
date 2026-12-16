#!/usr/bin/env python3
"""JUnit report sets: one runner invocation (round) = one report file or one round folder. Stdlib only.

Cypress writes one JUnit file per spec, so a round is the folder its reporter writes into
(`results/run-<n>/`, Q8 `automation/run-<k>/`); every `*.xml` directly in it belongs to the round. A single
`results/<name>.xml` stays valid (one-file reporters, rounds created before 0.9.0). Paths are confined to the
run dir without symlinks; a folder holds only report files. Copy detection compares report fingerprints
(qa_junit_rules.report_fingerprint): a re-saved copy of an earlier report is never a new round.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from qa_common import InvalidInput, Rejected, canonical_sha256
from qa_junit_rules import read_safe_xml, report_fingerprint

_NAME = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_XML_NAME = re.compile(rf"^{_NAME}\.xml$")
MAX_ROUND_FILES = 500


def source_pattern(directory: str) -> re.Pattern:
    """Round source: `<directory>/<name>.xml` (one file) or `<directory>/<name>/` (round folder)."""
    return re.compile(rf"^{directory}/(?:{_NAME}\.xml|{_NAME}/)$")


def file_pattern(directory: str) -> re.Pattern:
    """One report file of a round: `<directory>/<name>.xml` or `<directory>/<round>/<name>.xml`."""
    return re.compile(rf"^{directory}/(?:{_NAME}/)?{_NAME}\.xml$")


@dataclass(frozen=True)
class ReportSet:
    """One round: its source (file or folder, as recorded in the ledger / run.json) and its report files."""

    source: str
    files: tuple[str, ...]

    @property
    def is_folder(self) -> bool:
        return self.source.endswith("/")

    @property
    def round_name(self) -> str:
        """`run-3` for `results/run-3/` and for `results/run-3.xml`."""
        last = self.source.rstrip("/").rsplit("/", 1)[1]
        return last[:-4] if last.endswith(".xml") else last


def _confined(run_dir: Path, relative: str) -> Path:
    target = run_dir
    for part in relative.rstrip("/").split("/"):
        target = target / part
        if target.is_symlink():
            raise Rejected(f"{relative}: symlinks are refused")
    if target.exists() and not target.resolve().is_relative_to(run_dir.resolve()):
        raise Rejected(f"{relative}: resolves outside the run dir")
    return target


def _folder_files(folder: Path, source: str) -> tuple[str, ...]:
    files = []
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.is_symlink() or not entry.is_file() or not _XML_NAME.match(entry.name):
            raise Rejected(f"{source}{entry.name}: a round folder holds only JUnit <name>.xml files (no symlink, "
                           "no subfolder)")
        files.append(f"{source}{entry.name}")
    if not files:
        raise Rejected(f"{source}: no JUnit file in the round folder (did the runner write its report there?)")
    if len(files) > MAX_ROUND_FILES:
        raise Rejected(f"{source}: more than {MAX_ROUND_FILES} report files in one round")
    return tuple(files)


def resolve_set(run_dir: Path, source: str, directory: str) -> ReportSet:
    """Confine a round source to RUN_DIR/<directory>/ and list its report files (raises Rejected / InvalidInput)."""
    if not source_pattern(directory).match(source):
        raise Rejected(f"{source!r} must be {directory}/<name>.xml or the round folder {directory}/<name>/ "
                       "relative to the run dir")
    target = _confined(run_dir, source)
    if source.endswith("/"):
        if not target.is_dir():
            raise InvalidInput(f"{source}: folder not found")
        return ReportSet(source, _folder_files(target, source))
    if not target.is_file():
        raise InvalidInput(f"{source}: file not found")
    return ReportSet(source, (source,))


def resolve_any(run_dir: Path, relative: str, directory: str) -> ReportSet:
    """A round source, or one report file inside a round folder (ledger junit evidence path)."""
    if source_pattern(directory).match(relative):
        return resolve_set(run_dir, relative, directory)
    if not file_pattern(directory).match(relative):
        raise Rejected(f"{relative!r} must be {directory}/<name>.xml, {directory}/<round>/<name>.xml or "
                       f"{directory}/<round>/")
    if not _confined(run_dir, relative).is_file():
        raise InvalidInput(f"{relative}: file not found")
    return ReportSet(relative, (relative,))


def source_from_args(values: list[str], directory: str) -> tuple[str, tuple[str, ...]]:
    """(round source, files the caller listed). Several files = one round: all in the same round folder."""
    if len(values) == 1:
        return values[0], ()
    folders = {value.rsplit("/", 1)[0] + "/" for value in values}
    pattern = file_pattern(directory)
    if len(folders) != 1 or any(not pattern.match(value) or value.count("/") != 2 for value in values):
        raise Rejected(f"several --junit files must be the report files of one round folder "
                       f"({directory}/<round>/<name>.xml); pass the folder itself")
    if len(set(values)) != len(values):
        raise Rejected("--junit lists a file twice")
    return folders.pop(), tuple(sorted(values))


def check_listed(report_set: ReportSet, listed: tuple[str, ...]) -> None:
    """Files listed one by one must be the whole round folder: a round is never merged in parts."""
    if listed and listed != report_set.files:
        missing = sorted(set(report_set.files) - set(listed))
        raise Rejected(f"{report_set.source} holds {len(report_set.files)} report file(s); listed {len(listed)} "
                       f"(missing {', '.join(missing) or 'none'}): a round is merged whole (pass the folder)")


def read_set(run_dir: Path, report_set: ReportSet) -> list[tuple[str, bytes]]:
    """(relative path, bytes) per report file, read with the XML safety rules."""
    return [(relative, read_safe_xml(run_dir / relative, relative)) for relative in report_set.files]


def fingerprints(raws: list[tuple[str, bytes]]) -> dict[str, str]:
    """Content identity per report file (whitespace and comments ignored)."""
    return {relative: report_fingerprint(raw, relative) for relative, raw in raws}


def set_fingerprint(files: dict[str, str]) -> str:
    """Identity of a whole round: its per-file fingerprints, order-independent."""
    return canonical_sha256(sorted(files.values()))


def copies(new: dict[str, str], earlier: dict[str, str]) -> list[str]:
    """One message per new report whose content already backs another report (earlier round or same round)."""
    problems = []
    seen = dict(earlier)
    for relative, digest in new.items():
        twin = next((path for path, other in seen.items() if other == digest and path != relative), None)
        if twin is not None:
            problems.append(f"{relative} has the same content as {twin}: a copied report is never a new round "
                            "(run the runner again)")
        seen[relative] = digest
    return problems
