#!/usr/bin/env python3
"""Commit ancestry proof for ns-qa-homologation (Q5). Stdlib only; read-only git calls.

Monorepo imports rewrite history: the MR under homologation lives in a legacy repository whose head SHA is not the
deployed commit, but its merge commit is part of the deployed history. This script proves that with
`git merge-base --is-ancestor <mr-commit> <env-commit>` and records the proof in RUN_DIR/commit-ancestry.json.
The ledger gate (`qa_ledger_rules._blocked_reasons`) then accepts `mr.commit` when the proof names the same two commits.
The proof also records what was deployed on top: commits_ahead (`git rev-list --count mr..env`) and retouched_files,
the MR files changed again in those commits (`git log mr..env -- <MR files>`): verdict.json `commit.match: ancestor`
and, when files were retouched, the reworked MR files cap (references/environment.md).

Usage: qa_commit_ancestry.py --run-dir RUN_DIR --repo REPO --mr-commit SHA --env-commit SHA [--mr-file PATH]...
       --mr-file = every file the MR changes (read_merge_request); required when the env commit is ahead

Exit codes: 0 mr-commit is the env commit or one of its ancestors (proof written)
            2 not an ancestor / unknown commit (no proof written)
            3 invalid input (not a hex SHA, not a git repo, env ahead without --mr-file)
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from qa_common import utc_timestamp, write_json_atomic  # noqa: E402
from qa_output import Output, add_verbose  # noqa: E402

PROOF_FILE = "commit-ancestry.json"
_SHA = re.compile(r"^[0-9a-f]{7,40}$")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)


MODE = "commit-ancestry"


def _ahead(repo: Path, mr_commit: str, env_commit: str, mr_files: list[str]) -> tuple[int, list[str]]:
    """(commits deployed on top of the MR commit, MR files those commits change again)."""
    span = f"{mr_commit}..{env_commit}"
    count = int(_git(repo, "rev-list", "--count", span).stdout.strip() or 0)
    if not count:
        return 0, []
    changed = _git(repo, "log", "--format=", "--name-only", span, "--", *mr_files).stdout.splitlines()
    return count, sorted({line.strip() for line in changed if line.strip()})


class _Parser(argparse.ArgumentParser):
    def error(self, message: str):  # usage errors are invalid input (exit 3), like every skill script
        Output(MODE).emit({"ok": False, "errors": [message]})
        sys.exit(3)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(description="ns-qa-homologation commit ancestry proof")
    parser.add_argument("--run-dir", required=True, type=Path)
    parser.add_argument("--repo", default=".", type=Path)
    parser.add_argument("--mr-commit", required=True)
    parser.add_argument("--env-commit", required=True)
    parser.add_argument("--mr-file", action="append", default=[], metavar="PATH",
                        help="file the MR changes (repeat for each); required when the env commit is ahead")
    add_verbose(parser)
    args = parser.parse_args(argv)
    output = Output(MODE, verbose=args.verbose, errors_dir=args.run_dir)

    def _out(payload: dict, code: int) -> int:
        output.emit(payload)
        return code

    errors = [f"{name} {value!r} must be 7-40 lowercase hex"
              for name, value in (("--mr-commit", args.mr_commit), ("--env-commit", args.env_commit))
              if not _SHA.match(value)]
    if errors:
        return _out({"ok": False, "errors": errors}, 3)
    if _git(args.repo, "rev-parse", "--git-dir").returncode != 0:
        return _out({"ok": False, "errors": [f"{args.repo} is not a git repository"]}, 3)
    resolved = {}
    for name, sha in (("mr_commit", args.mr_commit), ("env_commit", args.env_commit)):
        done = _git(args.repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        if done.returncode != 0:
            return _out({"ok": False, "errors": [f"{name} {sha} is not a commit of this repository"]}, 2)
        resolved[name] = done.stdout.strip()
    ancestor = _git(args.repo, "merge-base", "--is-ancestor", resolved["mr_commit"], resolved["env_commit"])
    if ancestor.returncode != 0:
        return _out({"ok": False,
                     "errors": [f"mr commit {resolved['mr_commit']} is not an ancestor of env commit {resolved['env_commit']}"]}, 2)
    if resolved["mr_commit"] != resolved["env_commit"] and not args.mr_file:
        return _out({"ok": False, "errors": ["env commit is ahead of the MR commit: pass --mr-file for every file the "
                                             "MR changes (read_merge_request) to check they were not changed again"]}, 3)
    ahead, retouched = _ahead(args.repo, resolved["mr_commit"], resolved["env_commit"], args.mr_file)
    proof = {"verified_with": "git merge-base --is-ancestor", "mr_commit": resolved["mr_commit"],
             "env_commit": resolved["env_commit"], "is_ancestor": True, "commits_ahead": ahead,
             "mr_files": sorted(set(args.mr_file)), "retouched_files": retouched, "at": utc_timestamp()}
    write_json_atomic(args.run_dir / PROOF_FILE, proof)
    output.wrote = [str(args.run_dir / PROOF_FILE)]
    return _out({"ok": True, "errors": [], "proof": PROOF_FILE, **proof}, 0)


if __name__ == "__main__":
    sys.exit(main())
