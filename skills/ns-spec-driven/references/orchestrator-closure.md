# Execution Orchestrator — Closure

Load at end of version, stop conditions, or forbidden checks.

## End of version (all units/slices done)

Every unit in `delivery-units.md` (if present) and every slice in `version-roadmap.md` is `completed` (or waived):

1. Present any navigation / semantic grouping menu and **wait for human approval** before applying.
2. Post-implementation review: **MUST** run **`ns-reviewer`** (read-only) over version diff, per **Spawn gate** (`../../ns-harness/references/subagent-dispatch.md`). Do **not** expect `code-review-report.md` — Rejected path = `../../ns-reviewer/references/review-gate-workflow.md` (exhaustive map → one coder → `delta`). **Do not** run `ns-judge` until `Code Review: Approved`. Skip second pair if `run-implementation` Step 5 already ran both.
3. On `Code Review: Approved`: read `../../ns-judge/SKILL.md` in-session (`closure`). Consolidate living specs only on `Delivery Review: Approved` — `ns-living-spec` (`../../ns-reviewer/references/review-gate-workflow.md`). Score **9** on either gate = `Rejected`, not close.
4. Move version to `_done/` **only** after human confirms or documented waiver exists. Before the move: close the version handoff (`Final delivery — end`, recompute total process seconds), then **Archive prune** (`../../ns-harness/references/artifact-layout.md`) — delete `sdd/tasks/` and the other non-history files listed there. Prune does not run without that confirm or waiver.
5. If version `execution-handoff.md` exists, the close in step 4 already filled the final delivery block. Do not reopen it after the prune.

## Stop conditions (only reasons to pause)

| Condition | Action |
| --------- | ------ |
| Subagent reports task `blocked` with no workaround | Stop; document in slice handoff + roadmap |
| Protected git branch / missing work branch | Stop until valid work branch exists |
| Real environment blocker (Docker/tests impossible) | Stop; note in handoff |
| Inter-slice dependency not satisfied | Stop; fix roadmap or prior slice |
| Missing `{version_san}` / roadmap | Ask **once**, then proceed |
| `Code Review: Rejected`/`Blocked` or `Delivery Review: Rejected`/`Blocked` (score **9** included) without waiver | Stop before `_done/` move; follow `review-gate-workflow.md` until both `Approved` |
| Human waiver needed (menu apply, `_done/` move) | Stop for that item only |

## Forbidden

- Do not spawn `coder-agent` per unit/slice — implement in this session (only explicit Gate 4 parallel uses workers).
- Do not skip parent commit after successful **local** unit (no G) or classic **slice**. When G SDD unit mode ran, **do not** parent-commit — G Phase 3 already delivered.
- Do not execute a whole slice as one pass when `delivery-units.md` exists — **by unit** only.
- Do not generate new task files (planning closed by the time you run).
- Do not access paths outside repo.
- Do not apply navigation semantic grouping without human approval.
- Do not run backend/frontend tests during implementation orchestration.

## Invocation examples

```
Version: 3.8.0-feat-payable-payment-workflow
Resume partitioned implementation — `delivery-units.md` present: in-session per unit, parent commit only if local (G owns commit/MR when published). Else: in-session per slice, commit per slice.
```

```
Continue orchestrating the partitioned implementation of apps/my-product 3.8.0.
```

## Integration

| Stage | Reference |
| ----- | --------- |
| Partition version → roadmap + subversions | `version-partitioner.md` |
| Handoff generation and updates | `execution-handoff.md` |
| Slice (no units file) | `ns-coder` in-session |
| Unit (`delivery-units.md`) | G SDD unit mode when `issue_iid`; else `ns-coder` in-session |
| GitLab status/spent | `delivery-units.md` **GitLab status/spent (SSoT)** |
| End-of-version review gate | `ns-reviewer` then `ns-judge` after `Code Review: Approved` — each `Approved` = **10** (`../../ns-reviewer/references/review-gate-workflow.md`) |
| Living specs consolidation | `ns-living-spec` after `Delivery Review: Approved` |
| Delivery units + waves | `delivery-units.md` |
| Work branch / GitLab sync | `mcp-gitlab-usage` |

Slice dispatch + partition loop: `references/orchestrator.md` References.
