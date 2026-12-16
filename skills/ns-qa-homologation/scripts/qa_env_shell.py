#!/usr/bin/env python3
"""Process + HTTP access for environment discovery and the qa-env driver. Stdlib only.

Every command is an argv list (never a shell string). Tests inject fakes of `Shell` / `HttpProbe`, or put a fake
`docker` first on PATH.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

NOT_FOUND = 127


@dataclass(frozen=True)
class Result:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0


class Shell:
    """Runs argv; a missing program is exit 127, never an exception."""

    def run(self, argv: list[str], cwd: Path | None = None, env: dict | None = None,
            timeout: float | None = None) -> Result:
        merged = {**os.environ, **(env or {})}
        try:
            done = subprocess.run(argv, cwd=str(cwd) if cwd else None, env=merged, capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=timeout, check=False)
        except FileNotFoundError:
            return Result(NOT_FOUND, "", f"{argv[0]}: not found")
        except subprocess.TimeoutExpired:
            return Result(124, "", f"{argv[0]}: timed out after {timeout}s")
        return Result(done.returncode, done.stdout, done.stderr)


class HttpProbe:
    """GET a URL; status code or None when unreachable (no body read)."""

    def status(self, url: str, timeout: float = 10.0) -> int | None:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="GET"), timeout=timeout) as response:
                return response.status
        except urllib.error.HTTPError as exc:
            return exc.code
        except (urllib.error.URLError, OSError, ValueError):
            return None

    def body(self, url: str, timeout: float = 20.0) -> str | None:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:
                return response.read(4096).decode("utf-8", "replace")
        except (urllib.error.URLError, OSError, ValueError):
            return None


@dataclass(frozen=True)
class Compose:
    """`docker compose` bound to one project (name, directory, files)."""

    shell: Shell
    directory: Path
    files: tuple[str, ...]
    project: str | None = None
    env: tuple[tuple[str, str], ...] = ()

    def argv(self, *args: str) -> list[str]:
        head = ["docker", "compose"]
        if self.project:
            head += ["-p", self.project]
        head += ["--project-directory", str(self.directory)]
        for name in self.files:
            head += ["-f", str(self.directory / name)]
        return [*head, *args]

    def run(self, *args: str, timeout: float | None = None) -> Result:
        return self.shell.run(self.argv(*args), cwd=self.directory, env=dict(self.env), timeout=timeout)

    def model(self) -> dict:
        """Resolved model, variables kept literal. Raises ValueError with a plain reason."""
        result = self.run("config", "--no-interpolate", "--format", "json")
        if result.code == NOT_FOUND:
            raise ValueError("docker not found: install Docker (Compose v2) or set environment.provider script / url")
        if not result.ok:
            first = (result.stderr.strip().splitlines() or ["no output"])[-1]
            raise ValueError(f"docker compose config failed: {first[:300]}")
        try:
            model = json.loads(result.stdout)
        except ValueError as exc:
            raise ValueError("docker compose config printed no JSON (Compose v2 with --format json needed)") from exc
        if not isinstance(model, dict):
            raise ValueError("docker compose config printed no JSON object")
        return model


def compose_version(shell: Shell) -> str | None:
    result = shell.run(["docker", "compose", "version", "--short"])
    return result.stdout.strip().lstrip("v") or None if result.ok else None
