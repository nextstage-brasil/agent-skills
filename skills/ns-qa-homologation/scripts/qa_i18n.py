#!/usr/bin/env python3
"""Report labels per language (templates/qa-report-i18n.json). Stdlib only.

Single source of every word the report renderer (qa_report.py), the publication summary block and the
verdict guard (qa_publish_rules.report_conflicts) use. Bundled languages: en, pt-BR. Any other profile
`language` renders in en (warning at --check-profile).
"""

from __future__ import annotations

import json
import string
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

I18N_FILE = Path(__file__).resolve().parent.parent / "templates" / "qa-report-i18n.json"
DEFAULT_LANGUAGE = "en"
# Scenario statuses whose word can also be a verdict label (en "Blocked"): matched case-sensitively.
SCENARIO_STATUS_KEY = "status_blocked"


@lru_cache(maxsize=1)
def _table() -> dict:
    return json.loads(I18N_FILE.read_text(encoding="utf-8"))


def languages() -> tuple[str, ...]:
    return tuple(_table()["languages"])


def resolve_language(tag: object) -> str | None:
    """Bundled language for a BCP 47 tag: exact (case-insensitive), else same primary subtag; None = not bundled."""
    if not isinstance(tag, str) or not tag:
        return None
    bundled = languages()
    lowered = {item.lower(): item for item in bundled}
    if tag.lower() in lowered:
        return lowered[tag.lower()]
    primary = tag.split("-", 1)[0].lower()
    return next((item for item in bundled if item.split("-", 1)[0].lower() == primary), None)


def placeholders(text: str) -> set[str]:
    return {name for _literal, name, _spec, _conv in string.Formatter().parse(text) if name}


@dataclass(frozen=True)
class Labels:
    """Labels of one bundled language; `text(key, **values)` formats `{name}` placeholders."""

    language: str

    @classmethod
    def for_tag(cls, tag: object) -> "Labels":
        return cls(resolve_language(tag) or DEFAULT_LANGUAGE)

    def text(self, key: str, **values: object) -> str:
        row = _table()["labels"][key]
        return row[self.language].format(**values) if values else row[self.language]

    def has(self, key: str) -> bool:
        return key in _table()["labels"]

    def value(self, prefix: str, raw: object) -> str:
        """Label of an enum value (`<prefix>_<raw>`); the raw value itself when the table has none."""
        key = f"{prefix}_{raw}"
        return self.text(key) if self.has(key) else str(raw)

    def number(self, value: float) -> str:
        """Shortest form (`9.1`, `10`); decimal comma where the language writes one."""
        text = f"{value:g}"
        return text.replace(".", ",") if self.text("decimal_separator") == "," else text

    def verdict_labels(self, verdicts: tuple[str, ...]) -> dict[str, str]:
        return {verdict: self.text(f"verdict_{verdict}") for verdict in verdicts}


def _guard_languages(tag: object) -> tuple[str, ...]:
    return tuple(dict.fromkeys((DEFAULT_LANGUAGE, Labels.for_tag(tag).language)))


@dataclass(frozen=True)
class GuardWords:
    """Verdict labels the publication guard refuses outside §2-§7 (en + profile language) and the scenario-status
    words among them, matched case-sensitively (en `Blocked` verdict vs `blocked` scenario)."""

    labels: tuple[str, ...]
    status_words: tuple[str, ...]

    @classmethod
    def for_tag(cls, tag: object, verdicts: tuple[str, ...]) -> "GuardWords":
        languages_ = _guard_languages(tag)
        labels = {label for language in languages_ for label in Labels(language).verdict_labels(verdicts).values()}
        words = {Labels(language).text(SCENARIO_STATUS_KEY).lower() for language in languages_}
        return cls(tuple(sorted(labels, key=len, reverse=True)), tuple(sorted(words)))
