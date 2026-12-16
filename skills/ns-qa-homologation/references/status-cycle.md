# Status cycle (dev ↔ QA)

Label names only from `tracker.status_source`; profile stores keys. Writes via `set_issue_status` only (never `set_issue_labels`). Dev flow never sets QA status; this skill sets dev issue only to `dev_running` (Q1) and `dev_result` (Q9).

## Cycle

| Step | Dev issue | QA issue (`qa_issues.mode` ≠ `none`) | Owner |
| ---- | --------- | ------------------------------------ | ----- |
| Delivery | → `status_done` | — | dev flow (`ns-execution-gitlab-issue` Phase 3) |
| Q1 | any `dev_from` → `dev_running` | any `qa_from` → `qa_running` | `qa_run.py status-guard` → agent |
| Q9 | `dev_result.<result>` (optional; unset → stays `dev_running`) | `status_result.<result>` | approved preview → `status-check` |
| Fix after rejection | dev flow → in progress → `status_done` | stays `homologation_rejected` | dev flow |
| Re-homologation | `status_done` ∈ `dev_from` | `homologation_rejected` ∈ `qa_from` | new run at Q0 |

`<result>`: Homologated → `homologated`; Not homologated → `homologation_rejected`; With reservations / Blocked → none. Judge loop not `passed` without answer `publish_with_status` → none (comment only). Template defaults: `dev_from: [status_ready_for_homologation, status_done]`, `qa_from: [status_backlog, status_homologation_rejected]`. `dev_result.homologation_rejected` → state dev flow starts from (e.g. `status_backlog`).

## Q1 status guard

`python3 scripts/qa_run.py status-guard --run-dir <dir> --profile <md> --dev-status <label> [--qa-status <label>]` — labels just read with `read_issue`; `--qa-status` iff mode ≠ `none`. Evaluates every side before any write → `status-guard.json` (`sides[]` `{side, current, action, target_key, target_label, reason}`, `proceed`, `apply[]`).

| Current status (per side) | Action |
| ------------------------- | ------ |
| label of any `*_from` key | `set` → `*_running` |
| `*_running` label | `no-op` |
| `*_running` key absent from `status_source`, or no `*_from` key present | `skipped` + logged (not stop) |
| other | `stop`: nothing written on either issue; exit 2 (≥ L1) |

≥ L1: `set_issue_status` for each `apply[]` entry = only tracker write before Q9. L0: read-only; `set` = would set (recorded, exit 0). Q1 gate (runs 0.12.0+): `status-guard.json` of this run; ≥ L1 `proceed: true`.

## Q9 result

Preview rows: `Current status` + `Status` (QA issue; mode `none` → none). Profile sets `tracker.dev_result` → also `Dev issue`, `Dev current status`, `Dev status` (`preview --dev-current-status <label>` required when `Dev status` names one). Before each `set_issue_status`: `status-check --side qa|dev` (`publication-guards.md`): set only over that side's `*_running`, no newer run.
