#!/usr/bin/env python3
"""Run-owned E2E worktree + read-only git facts about it. Stdlib only.

Single source for qa_automation.py (Q8) and qa_runner.py (Q6/Q8 runner rounds): which run.json worktree resource
is the E2E worktree (E2E repo at execution.e2e_root, or "." when the E2E folder lives inside the product repo),
where specs live inside it, and what git says about it (HEAD, a ref, changed paths). Git calls never write.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from qa_automation_rules import IN_REPO_ROOT, normalize_repo_path
from qa_common import InvalidInput, Rejected

RUN_FILE = "run.json"
_GIT_TIMEOUT_S = 60


@dataclass(frozen=True)
class E2EWorktree:
    """The run-owned E2E worktree named by run.json created_resources (repo = project root)."""

    repo: Path
    e2e_root: str | None
    resources: tuple

    @classmethod
    def of_run(cls, repo: Path, e2e_root: str | None, run: dict) -> "E2EWorktree":
        return cls(repo=repo, e2e_root=e2e_root, resources=tuple(run["created_resources"]))

    @property
    def root(self) -> str:
        return normalize_repo_path(self.e2e_root or "")

    def checkout(self) -> Path:
        """E2E repo checkout (execution.e2e_root): source of the repo's own lint config, never written."""
        return self.repo / self.root

    def _agent_worktrees(self) -> list[dict]:
        return [item for item in self.resources if item["kind"] == "worktree" and item["via"] == "agent"]

    def repo_root(self) -> str:
        """run.json repo_root of the worktree: e2e_root (E2E repo) or "." (E2E folder inside the product repo)."""
        candidates = {self.root, IN_REPO_ROOT}
        found = {normalize_repo_path(item.get("repo_root", "")) for item in self._agent_worktrees()
                 if normalize_repo_path(item.get("repo_root", "")) in candidates}
        if len(found) > 1:
            raise Rejected(f"run-owned E2E worktrees under both repo_root {self.root} and {IN_REPO_ROOT} in "
                           f"{RUN_FILE}: need exactly one")
        return found.pop() if found else self.root

    def in_repo(self) -> bool:
        return self.repo_root() == IN_REPO_ROOT and self.root != IN_REPO_ROOT

    def e2e_subdir(self) -> str:
        """E2E folder inside the worktree: e2e_root in the in-repo layout, "" when the worktree is the E2E repo."""
        return self.root if self.in_repo() else ""

    def path(self) -> str:
        """Absolute path of the worktree: the one agent worktree with that repo_root, a linked git worktree
        (regular `.git` file), so `git -C` never climbs to an enclosing repository."""
        root = self.repo_root()
        found = [item for item in self._agent_worktrees() if normalize_repo_path(item.get("repo_root", "")) == root]
        if len(found) != 1:
            raise Rejected(f"{len(found)} run-owned E2E worktree(s) with repo_root {root} in {RUN_FILE}: need exactly "
                           "one (create + register it first: execution-lanes.md Runner lane step 3)")
        relative = found[0]["id"] if root == IN_REPO_ROOT else f"{root}/{found[0]['id']}"
        target = self.repo
        for part in PurePosixPath(relative).parts:
            target = target / part
            if target.is_symlink():
                raise Rejected(f"worktree {relative}: symlink refused")
        if not target.is_dir():
            raise Rejected(f"worktree {relative} missing on disk")
        gitfile = target / ".git"
        if gitfile.is_symlink() or not gitfile.is_file():
            raise Rejected(f"worktree {relative} is not a linked git worktree (no regular .git file)")
        return os.path.abspath(target)

    def e2e_dir(self) -> Path:
        """Where the runner runs and specs are relative to: the worktree, or its E2E folder (in-repo layout)."""
        base = Path(self.path())
        return base / self.e2e_subdir() if self.e2e_subdir() else base


def _git(worktree: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", worktree, *args], capture_output=True, check=False,
                              timeout=_GIT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise InvalidInput(f"git {args[0]} in {worktree}: {exc}") from exc


def rev_parse(worktree: str, ref: str) -> str | None:
    """Full commit sha of `ref` in the worktree (None: unknown ref)."""
    done = _git(worktree, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    sha = done.stdout.decode("utf-8", "replace").strip()
    return sha if done.returncode == 0 and sha else None


def changed_paths(worktree: str) -> dict[str, str]:
    """{path relative to the worktree: porcelain XY status} of every change, untracked files included
    (`git status --porcelain -z --untracked-files=all`; a rename lists its new path)."""
    done = _git(worktree, "status", "--porcelain", "-z", "--untracked-files=all")
    if done.returncode != 0:
        raise InvalidInput(f"git status in {worktree} failed: {done.stderr.decode('utf-8', 'replace').strip()}")
    entries = done.stdout.decode("utf-8", "replace").split("\0")
    changed: dict[str, str] = {}
    index = 0
    while index < len(entries):
        entry = entries[index]
        index += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        changed[path] = status
        if "R" in status or "C" in status:
            index += 1  # rename / copy: the next field is the old path
    return changed
