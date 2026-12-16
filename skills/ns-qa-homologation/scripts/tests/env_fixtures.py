#!/usr/bin/env python3
"""Throwaway git repo + fake `docker` on PATH for environment discovery / qa_env_auto.py tests. Offline."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from qa_fixtures import RUN_ID, SCRIPTS, TESTS, _run_script, filled_profile_text, sha256_bytes, write_repo_with_profile

DISCOVER = SCRIPTS / "qa_env_discover.py"
AUTO = SCRIPTS / "qa_env_auto.py"
COMPOSE_YML = """services:
  web:
    build: ./frontend
    ports: ["3000:3000"]
  api:
    build: .
    container_name: shop-api
    ports: ["${API_PORT:-8080}:8080"]
    healthcheck:
      test: ["CMD", "curl", "-f", "http://localhost:8080/health"]
  db:
    image: postgres:16
"""
PACKAGE_JSON = json.dumps({"scripts": {"dev": "vite", "db:seed": "node seed.js", "db:reset": "node reset.js"}},
                          indent=2) + "\n"
DB_SECRET = "never-cache-this-db-password"


def default_model(repo: Path) -> dict:
    """What `docker compose config --no-interpolate --format json` prints for COMPOSE_YML (contexts absolute)."""
    return {
        "name": "repo",
        "services": {
            "web": {"build": {"context": str(repo / "frontend"), "dockerfile": "Dockerfile"},
                    "ports": [{"mode": "ingress", "target": 3000, "published": "3000", "protocol": "tcp"}]},
            "api": {"build": {"context": str(repo), "dockerfile": "Dockerfile"}, "container_name": "shop-api",
                    "ports": [{"mode": "ingress", "target": 8080, "published": "${API_PORT:-8080}", "protocol": "tcp"}],
                    "healthcheck": {"test": ["CMD", "curl", "-f", "http://localhost:8080/health"]}},
            "db": {"image": "postgres:16", "environment": {"POSTGRES_PASSWORD": DB_SECRET}},
        },
        "volumes": {"shared": {"external": True, "name": "team-shared"}},
    }


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


class EnvRepo:
    """repo/ (git, compose app), bin/docker (fake), state/ (fake docker state), model.json."""

    def __init__(self, root: Path, files: dict | None = None):
        self.root = root
        self.repo = root / "repo"
        self.repo.mkdir()
        content = {"docker-compose.yml": COMPOSE_YML, "package.json": PACKAGE_JSON, "Dockerfile": "FROM node\n",
                   "frontend/Dockerfile": "FROM node\n", ".gitignore": ".worktrees/\ndocs/qa/\n"}
        content.update(files or {})
        for name, text in content.items():
            if text is None:
                continue
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.repo, "init", "-q")
        git(self.repo, "config", "user.email", "qa@example.test")
        git(self.repo, "config", "user.name", "qa")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "init")
        self.state = root / "state"
        self.state.mkdir()
        self.bin = root / "bin"
        self.bin.mkdir()
        docker = self.bin / "docker"
        docker.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{TESTS / "fake_docker.py"}" "$@"\n', encoding="utf-8")
        docker.chmod(0o755)
        self.model_file = root / "model.json"
        self.set_model(default_model(self.repo))
        self.knobs: dict[str, str] = {}

    def set_model(self, model: dict) -> None:
        self.model_file.write_text(json.dumps(model), encoding="utf-8")

    def env(self, **extra: str) -> dict:
        return {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "FAKE_DOCKER_STATE": str(self.state),
                "FAKE_COMPOSE_CONFIG": str(self.model_file), **self.knobs, **extra}

    def discover(self, *args: str, **extra: str) -> tuple[int, dict]:
        return _run_script(DISCOVER, [args[0], "--repo", str(self.repo), *args[1:]], self.repo, env=self.env(**extra))

    def auto(self, *args: str, **extra: str) -> tuple[int, dict]:
        result = subprocess.run([sys.executable, str(AUTO), *args], cwd=str(self.repo), capture_output=True, text=True,
                                env={**os.environ, **self.env(**extra)}, check=False)
        return result.returncode, json.loads(result.stdout)

    def cache(self) -> dict:
        return json.loads((self.repo / ".nextstage-harness/local/qa-env.json").read_text(encoding="utf-8"))

    def write_cache(self, cache: dict) -> None:
        (self.repo / ".nextstage-harness/local/qa-env.json").write_text(json.dumps(cache), encoding="utf-8")

    def calls(self) -> list[dict]:
        path = self.state / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.is_file() else []

    def profile(self, level: str = "L1", extra: dict | None = None) -> Path:
        replacements = {"provider: script ": "provider: auto ", "  script: scripts/qa-env.sh": "  # script: none",
                        "autonomy_level: L1": f"autonomy_level: {level}", **(extra or {})}
        return write_repo_with_profile(self.repo, filled_profile_text(replacements))

    @property
    def run_dir(self) -> Path:
        return self.repo / "docs" / "qa" / RUN_ID

    def write_run(self, run: dict) -> Path:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        run["profile_sha256"] = sha256_bytes((self.repo / "docs/context/qa-profile.md").read_bytes())
        path = self.run_dir / "run.json"
        path.write_text(json.dumps(run), encoding="utf-8")
        return path

    def read_run(self) -> dict:
        return json.loads((self.run_dir / "run.json").read_text(encoding="utf-8"))
