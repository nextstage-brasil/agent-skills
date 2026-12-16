#!/usr/bin/env python3
"""Script stdout for ns-qa-homologation: one compact JSON line by default, full JSON with --verbose. Stdlib only.

A long session re-sends every tool result each turn, so scripts print only what the agent needs next:
  success  {"mode", ["command",] "ok": true, "wrote": [paths], "summary": {...}}
  failure  the payload on one line; "errors" cut to the first MAX_ERRORS + "error_count"; the full list goes to
           "errors_file" (JSON on disk) when cut
--verbose prints the full payload indented (shape before 0.7.0). Files a script writes are never echoed.
"""

from __future__ import annotations

import argparse
import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

MAX_ERRORS = 10
_ENVELOPE = ("mode", "command", "ok", "errors")


def add_verbose(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--verbose", action="store_true", help="full JSON result, indented (default: one compact line)")


def _errors_file(mode: str | None, errors: list[str], directory: Path | None) -> str | None:
    """Full error list on disk (run dir when known, else a new temp file); None when it cannot be written."""
    text = json.dumps(errors, indent=2, ensure_ascii=False) + "\n"
    mode = mode or "usage"
    try:
        if directory is not None and directory.is_dir():
            target = directory / f"errors-{mode}.json"
            target.write_text(text, encoding="utf-8")
            return str(target)
        handle, name = tempfile.mkstemp(prefix=f"ns-qa-{mode}-errors-", suffix=".json")
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        return name
    except OSError:
        return None


@dataclass
class Output:
    """Renders one script result. `summary` = success essentials (None: payload minus the envelope keys)."""

    mode: str | None  # None: usage error before the mode is known (qa_gate.py)
    verbose: bool = False
    errors_dir: Path | None = None
    wrote: list[str] = field(default_factory=list)
    summary: dict | None = None

    def render(self, payload: dict) -> str:
        full = {"mode": self.mode, **payload}
        if self.verbose:
            return json.dumps(full, indent=2, ensure_ascii=False)
        if full.get("ok"):
            return self._line(self._success(full))
        return self._line(self._failure(full))

    def _success(self, full: dict) -> dict:
        head = {key: full[key] for key in ("mode", "command") if key in full}
        summary = self.summary
        if summary is None:
            summary = {key: value for key, value in full.items() if key not in _ENVELOPE}
        return {**head, "ok": True, "wrote": list(self.wrote), "summary": summary}

    def _failure(self, full: dict) -> dict:
        errors = list(full.get("errors") or [])
        if len(errors) <= MAX_ERRORS:
            return full
        return {**full, "errors": errors[:MAX_ERRORS], "error_count": len(errors),
                "errors_file": _errors_file(self.mode, errors, self.errors_dir)}

    @staticmethod
    def _line(payload: dict) -> str:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))

    def emit(self, payload: dict) -> None:
        print(self.render(payload))
