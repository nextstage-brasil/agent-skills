# Q1 Intake

Resolve dev issue, QA issue, MRs, relevant comments. Output `<run_dir>/intake.md`. MCP calls per `mcp-gitlab-usage` (MCP-provisioned; read before first call).

## Steps

1. `read_issue` on invoked URL/IID.
2. **Classify** issue:

| Signal (profile `tracker.qa_issues`) | Class |
| ------------------------------------ | ----- |
| `mode: separate_project` + issue in `project` | QA issue |
| Title starts with any `signal.title_prefix` **or** has any `signal.labels` | QA issue |
| Else | Dev issue |

3. **Partner issue:** QA issue → dev issue via `link_relation` link, else issue ref in description. Dev issue → QA issue same way. `mode: none` → dev only; `issue.qa = null`. Partner not found with mode ≠ `none` → record gap; L0 continues; ≥L1 stops at Q1 (status sync needs both).
4. **MRs** (dev issue). Reuse `ns-execution-gitlab-issue` Gate 0 signal:
   - `list_issue_merge_requests` → drop MRs whose description carries `ns-qa:run=` (E2E MR of earlier homologation, never delivery); prefer open/merged MR whose `source_branch` matches `work/<iid>-*`; else MR linked in issue/comments.
   - `read_merge_request` → metadata: `ref` (`<project>!<iid>`), head commit, target branch, base commit. File diffs: local git at Q3 (`impact-mapping.md`); MCP diffs only when commit is not local.
   - Several MRs → list all; homologate head of each; ledger `mr` = MR that delivers issue (latest merged/open). None → `mr: none` declared (later verdict Blocked; plan still built).
   - **Pin** (runs created by 0.9.0+): `run.json` `mr` = `{ref, head_sha}` of chosen MR (`null` when none) before Q1 passes. Resume rule reads it (SKILL.md → Resume).
5. **Dev handoff** (`ns-execution-gitlab-issue` Phase 5: local file + internal comment, first line `<!-- ns-dev:handoff;commit=<sha> -->`). Save dev issue `list_issue_comments` JSON → `<run_dir>/issue-comments.json`; `python3 scripts/qa_run.py handoff --run-dir <run_dir> --comments issue-comments.json` → local `docs/qa/handoff/<dev iid>/qa-handoff.md` first (same checkout), else latest marked comment (any machine, worktree, CI) → `handoff.json` (`source` file / comment / none, `commit`, `fresh`, `ac_ids`) + copy `dev-handoff.md`. `fresh: false` (commit ≠ pinned MR head) → `stale`: keep ACs, verify steps = hints, log gap. `none` → never error. Q2 reads `dev-handoff.md`. Runs 0.12.0+: Q1 gate needs `handoff.json`.
5b. **Issue lines:** save dev issue description verbatim → `<run_dir>/issue-description.md`; `python3 scripts/qa_issue_lines.py --run-dir <run_dir> --description issue-description.md` → `issue-lines.json` (`L-n` + text + sha256: checklist items + list items under criteria headings; fenced code skipped). Never hand-edit: `--check-plan` re-extracts and compares. Required for runs created by 0.8.0+.
6. **Comments:** `list_issue_comments` on both issues. Drop: authors in `tracker.ignore_authors`, system notes, comments carrying marker `ns-qa:run=` or `ns-dev:handoff` (step 5). Keep: scope/AC changes, reproduction steps, decisions. Summarize; quote ≤1 line each. Read once: later phases and resume read `intake.md`, never thread again.
7. **Attachments:** `download_markdown_upload` only. Never open `/uploads/` URLs in browser.
8. **Status guard** (`status-cycle.md`). Read current `Status:` of each applicable side → `qa_run.py status-guard --dev-status <label> [--qa-status <label>]` decides **all** sides before any write → `status-guard.json`.

## Status sync by level

| Effective level | Action |
| --------------- | ------ |
| L0 | Read-only. Write planned transitions (`would set <key>`) or mismatch reason to `intake.md` |
| ≥ L1 | Apply `status-guard.json` `apply[]` via `set_issue_status` only (never `set_issue_labels`). Exit 2 (side outside `*_from` / `*_running`) → change nothing, log reason, stop at Q1 |

Status names come only from `tracker.status_source`. Key absent → skip that side + log; never guess label.

## `intake.md` sections

| Section | Content |
| ------- | ------- |
| Issues | dev ref + title + state; QA ref or `none` (+ reason) |
| Merge requests | ref, state, source → target, head commit, files changed count |
| Dev handoff | `handoff.json` source (file path / comment id / `none`); `commit`; `fresh` / `stale`; AC count; verify-step summary |
| Relevant comments | author role, date, one-line summary |
| Attachments | file → local path, what it shows |
| Status guard | per side: current key, target key, action (`set` / `no-op` / `would set` / `stop`) |
| Issue lines | count `L-n`; `none (free text)` when description has no checklist |
| Gaps | missing partner, missing MR, unreadable attachment |

## Gate

Dev issue resolved; MR identified or absence declared; status guard satisfied (≥L1) or recorded (L0). Else stop at Q1, nothing written to tracker. Pass: `qa_run.py phase --set Q1 --state passed` (re-checks `intake.md`, issue lines, `mr` pin; runs 0.12.0+: `status-guard.json`, `handoff.json`).
