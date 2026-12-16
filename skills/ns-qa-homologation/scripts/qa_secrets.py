#!/usr/bin/env python3
"""Secret detection for text that leaves the run dir (published comment, ledger failure line). Stdlib only. Pure.

Deterministic patterns (token shapes, credential assignments) + the values of the profile's
auth.credentials_env variables when set in the environment. Reports kind + line, never the secret itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

REDACTED = "[redacted]"
# Env values shorter than this are not matched: short user names would hit ordinary words and run ids.
MIN_VALUE_CHARS = 8
_PATTERNS = (
    ("JWT", re.compile(r"\beyJ[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}\.[A-Za-z0-9_-]{4,}")),
    ("GitLab token", re.compile(r"\bgl[a-z]{2,4}-[A-Za-z0-9_-]{16,}")),
    ("bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}=*", re.IGNORECASE)),
    ("credential assignment",
     re.compile(r"\b(?:password|passwd|pwd|secret|token|api[_-]?key)\s*=\s*[^\s&,;'\"`|]{4,}", re.IGNORECASE)),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
)
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


@dataclass(frozen=True)
class SecretHit:
    kind: str
    line: int


def _value_pattern(value: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Za-z0-9]){re.escape(value)}(?![A-Za-z0-9])")


def find_secrets(text: str, values: tuple[str, ...] = ()) -> list[SecretHit]:
    """Every pattern / credential-value hit, line by line (1-based), in order."""
    checks = list(_PATTERNS) + [("credential value", _value_pattern(value))
                                for value in values if len(value) >= MIN_VALUE_CHARS]
    return [SecretHit(kind, number) for number, line in enumerate(text.splitlines(), start=1)
            for kind, pattern in checks if pattern.search(line)]


def redact(text: str) -> str:
    """Secret shapes and e-mail addresses replaced by [redacted] (failure lines copied from a runner report)."""
    for _kind, pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    return _EMAIL.sub(REDACTED, text)
