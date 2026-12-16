# Q10 Cleanup

Remove what this run created, only on full success, only from `run.json.created_resources`. Planner `scripts/qa_cleanup_plan.py` = single authority (writes `<run_dir>/cleanup-plan.json`, executes nothing); agent executes. Effective L0 → planner returns `run_q10: false`, keeps all, no log line.

## Registration (every phase)

Resource created → `python3 scripts/qa_run.py register --run-dir <run_dir> --kind <k> --id <id> --via <qa-env|agent> [--repo-root <path>]` **at creation**, before next step: appends `{kind, id, created_at, created_by_phase, via}` (+ `repo_root` for an agent worktree) to `run.json.created_resources` under `--check-run` rules (exit 2 → stall). Not registered = never deleted.

| `kind` | Typical creator | `via` |
| ------ | --------------- | ----- |
| `container`, `volume`, `database`, `image` | `qa-env up`/`reset` (Q5, Q6 ENV retry) | `qa-env` |
| `worktree` | `qa-env up`, or agent (`git -C <repo_root> worktree add <id>`; Q6 E2E repo, Q8) | `qa-env` \| `agent` |
| `evidence_dir` | agent (Q0 run dir = `evidence.dir`) | `agent` |

Id rule (schemas + template): `^[A-Za-z0-9.][A-Za-z0-9._/:@+-]*$`, no `..` (no whitespace, shell metacharacters, leading `-`, absolute path). Embeds `run_id` boundary-aware: iid not preceded by digit, optional `-`/`_`/`.`, date, `t`, time, `z`, not followed by `[0-9a-z]`; case-insensitive (`qa-142-…` ≠ run `42-…`). `provider: url` / `none` → no `qa-env` resources; `auto` → `qa-env` = `qa_env_auto.py`. `repo_root` (worktree only; schema `repoPath`: relative, same charset minus `:`, no `..`) = repo the worktree belongs to, relative to project root; `id` relative to it.

## Outcome

**Full success** = every phase gate of the effective level passed, any verdict (Not homologated published correctly = success): L1 Q0–Q7b; L2 + Q9 (preview approved, comment published, every publishable capture uploaded; withheld screenshots allowed); L3 + Q8 (MR recorded, or `skipped` with the no-op reason `qa_automation.py plan` recorded).

| `--outcome` | Situation | Plan |
| ----------- | --------- | ---- |
| `success` | Full success | Delete per matrix |
| `upload_partial` | Q9 published, captures not uploaded | Keep all (human attaches) |
| `blocked` | Verdict Blocked (env never healthy, commit mismatch, blocked ratio); judge loop `blocked` | Keep all |
| `gate_failure` | Gate rejected, script error, MCP down (publication offline) | Keep all |
| `incomplete` | Human chose "stop" at a pause / "do not publish" | Keep all |
| `paused` | Waiting on human (checkpoint, stall, criteria, score below min, preview) | No Q10; no log line; wait indefinitely |
| `leftover` | Human asked to remove a kept run's env | Delete `via: qa-env` only; agent-owned kept |

Planner rejects (exit 2): open pause unless `paused`; `paused` without one; `success` unless `run.json` proves it — no pause answered `stop`/`do_not_publish`, no `phases[]` entry `failed`/`running`, required gates `passed` (L1: Q0–Q7b; L2: + Q9; L3: + Q8 `passed` or justified `skipped`, Q9), `phase` = last required gate, `qa-judgment.json` beside `run.json` of this `run_id`, equal to its recomputation (ledger + `plan.yml` + profile pinned by `profile_sha256`; `--profile` required for `success`), loop `passed` (or `ended_below_min` + latest `below_min_score` answer `publish_anyway` / `publish_with_status`, L2+; loop `blocked` → `blocked` only), `publication.outcome.evidence_upload` not `partial`. `--check-run` already ties Q9 `passed` to outcome `published`, Q8 `passed` to a recorded MR, Q8 `skipped` to `automation.skip_reason`, and (L3) publication to a terminal Q8.

## Matrix (`success`, effective ≥ L1)

| Effective level | Env (`container`, `volume`, `database`) | `image` | `worktree` | `evidence_dir` |
| --------------- | --------------------------------------- | ------- | ---------- | -------------- |
| L2 / L3 | delete | delete | delete | delete |
| L1 | delete | delete | delete | delete all except `report.md`, `qa-ledger.json`, `verdict.json`, `qa-judgment.json`, `evidence/`, `results/` (`cleanup.keep_local_report_at_L1`, default `true`; `results/` keeps `--check-ledger` hashes valid) |

Category absent from `cleanup.on_full_success` → kept, reason logged.

Withheld screenshots (`publication.outcome.withheld`: `pii_scrubbed: false`, never posted) = only copy → always in `keep_files`, every level.

Agent worktree without `repo_root` → kept (reason logged): removal target unknown.

## Never deleted

Anything not in `run.json` (shared/daily stack, base images, other runs' resources, pool slots) · E2E branch (local + remote) + MR (Q8) · published comment · `cleanup.log`.

## Procedure

1. `python3 scripts/qa_gate.py --check-run <run_dir>/run.json` → exit 0.
2. `python3 scripts/qa_cleanup_plan.py --run <run_dir>/run.json --outcome <outcome> --profile docs/context/qa-profile.md` (profile validated like Q0; invalid → exit 3; `success` without `--profile` → exit 3). `run_q10: false` → stop here.
3. Execute `steps` in `order` (containers → volumes/db → images → worktrees → evidence), one at a time. Run `argv` directly (no shell); `command` = same argv shell-quoted, for display:
   - `via: qa-env` → `<environment.script> down --run <id> --manifest <run.json> --resource <kind>:<id>` (`auto`: `python3 <skill>/scripts/qa_env_auto.py down …`); validate with `--check-env`.
   - `worktree` (agent) → check `preconditions` first; `git -C <repo_root> worktree remove <id>`; **never** `--force`; dirty → failure.
   - `evidence_dir` (`argv: null`, ordered last) → file operation: `delete_except` keeps `keep_files`; `delete` removes whole dir. L1: before it, `qa_report.py render --run-dir <run_dir> --profile <md> --cleanup-plan <run_dir>/cleanup-plan.json` → report §8 lists kept resources (`report-rendering.md`).
4. **First failure → stop.** Keep everything not yet removed; no retry, no force.
5. Append exactly one line to `log_path` (`log_line` with `{utc_timestamp}` and `{result}` filled: `ok` or `stopped at <kind>:<id>: <reason>`). Append-only; never deleted.
6. Report removed / kept / stop reason. L1 local report path stays valid; withheld files listed with path.

## Leftovers

Kept run, human later decides: `<environment.script> down --run <run_id> --manifest <run_dir>/run.json` (removes `via: qa-env` entries, ordered, stops on first failure) or plan with `--outcome leftover`. Agent-owned worktree / evidence: human reviews first. Only on explicit human request.
