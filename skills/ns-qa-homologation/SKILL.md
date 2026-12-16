---
name: ns-qa-homologation
description: "(NS) Acceptance homologation (QA) of a delivered GitLab issue: profile, ACs, MR impact, risk-ordered plan, evidence, verdict, homologation score, approved publication. Explicit only: \"homologate <URL>\", \"homologar\", \"acceptance QA\", /ns-qa-homologation. Do NOT: implement or bare ISSUE_URL (ns-execution-gitlab-issue), delivery proof (ns-judge), E2E specs (ns-e2e-tests), code review (ns-reviewer)."
license: Apache-2.0
metadata:
  author: nextstage-brasil
  version: "0.14.0"
depends:
  - ns-harness
  - ns-e2e-tests
  - ns-judge
  - ns-reviewer
---

# QA Homologation

Acceptance homologation of a **delivered** issue against the running system. Phases Q0–Q10, state on disk, project values only in QA profile. Evaluates product, not code: `ns-judge` proves diff vs ACs; this skill homologates behavior. Verdict scale (4 levels + confidence) + homologation score belong here only — `ns-judge` "no second rubric" rule stays inside `ns-judge`. Ledger consistency stays binary (`qa_gate.py` exit 0 or reject).

## Implementation status (v0.14.0)

Delivered: every phase Q0–Q10 at its level (L0 plan + local report; L1 status sync, env, execution, verdict, judge, cleanup; L2 publication; L3 automation), routing row 0 (keyword), `qa-agent` bridge (bridge mode pauses), dev → QA handoff (local file or `ns-dev:handoff` comment), dev ↔ QA status cycle (`references/status-cycle.md`), `provider: auto` env discovery + local cache, runner credit from declared spec files only (bare `@S-n`, no issue number: `references/test-design.md`), human confirmation of inferred criteria before anything runs (`references/acceptance-criteria.md`).

**Caps:** `environment.provider: none` runs as **L0**; `# inferred` field → ≤ L1; `provider: auto` cache not yet validated by a healthy run → ≤ L1 (`references/env-discovery.md`). `qa_gate.py --check-profile` returns `autonomy_effective` + `autonomy_caps`; report §1 states declared vs effective + reasons. Never run a phase outside the effective level.

## Routing

Explicit invocation only — no automatic URL routing. Entry = priority 0 keyword ("homologate" / "homologar" / "acceptance QA") or **`/ns-qa-homologation <ISSUE_URL or IID>`**. Keyword + URL ≠ bare `ISSUE_URL` — keyword wins. Bare `ISSUE_URL` → `ns-execution-gitlab-issue`. Runs in-session; `qa-agent` bridge only when asked by name (Bridge mode below). Dev flow leaves `qa-handoff.md` + `ns-dev:handoff` comment, never starts QA. Triggers: `references/entry-triggers.md`.

| Need | Target |
| ---- | ------ |
| Implement / fix issue | `ns-execution-gitlab-issue` / `ns-coder` |
| Diff vs ACs after `Code Review: Approved` | `ns-judge` |
| Write / refactor E2E specs (Q6 runner lane, Q8) | E2E repo own skills; none → `ns-e2e-tests` (`references/execution-lanes.md`) |
| Review generated E2E specs (Q8) | profile `policy.e2e_reviewer` (default `ns-reviewer`) |
| GitLab tool contracts | `mcp-gitlab-usage` (MCP-provisioned; read before first MCP call; runtime only, never `depends`) |

## Session boot

`../ns-harness/references/session-boot.md` — cold start only. Never tool-Read `AGENTS.md`. Docker/E2E/tracker authorization scope: `../ns-harness/references/acceptance-tier.md` (human invocation = "asked in this run"; scope = profile + effective level).

## Autonomy levels

| Level | Execute | Publish comment | Status | E2E commit/MR |
| ----- | ------- | --------------- | ------ | ------------- |
| L0 plan | no | no | no | no |
| L1 execute | yes (verdict + score informative) | no (local report) | Q1 sync only | no |
| L2 publish | yes | yes, after human approval | yes | no |
| L3 autonomous | yes | yes, after human approval | yes | own branch, never merge |

Effective level = min(profile `autonomy_level`, L1 if any `# inferred` field or unvalidated `auto` env cache, L0 if `environment.provider: none`, highest implemented level). New profile starts L1; raising = human edit.

## Invariants (every level)

Never: close issue · log time · merge · push base/protected branch · `--force` / `--no-verify` / rewrite pushed commit · change product code · print credentials · remove a resource not registered in this run's `run.json` · publish comment or final status without human approval of the exact preview (`qa_publish_plan.py`) · publish below `judge.min_score` without the human answer `publish_anyway` (comment only) or `publish_with_status` · set result status when issue left `qa_running` or newer run exists (`status-check`) · weaken/skip an assertion or use `force` to go green.

## Run directory

`evidence.dir` from profile (default `docs/qa/{run_id}`, gitignored, never versioned). `run_id` = `<dev iid>-<UTC YYYYMMDDTHHMMZ>`. Files per phase: `references/run-directory.md`.

**Resume:** same dev issue + earlier `run.json` → read MR head again (`read_merge_request`), then `qa_gate.py --check-resume <run.json> --mr-head <sha|none>`: `resume` → next phase, never redo a passed gate; `superseded` (MR head moved, MR appeared/vanished; run.json marked, resources kept for its own cleanup) or `done` (Q10 passed = end state) → new run at Q0. Open pause → re-ask its question, wait. Inside Q6: `references/execution-lanes.md` → Resume. Context compaction → `qa_run.py next` (reads `run.json`).

## Phases

| Phase | Output | Exit gate | Level |
| ----- | ------ | --------- | ----- |
| Q0 Boot | `run.json` | python3 present; profile valid (`--check-profile` exit 0); GitLab MCP reachable | all |
| Q1 Intake | `intake.md`, `issue-lines.json`, `handoff.json`, `status-guard.json` | dev issue resolved; MR found or absence declared, pinned in `run.json` `mr`; `qa_issue_lines.py` run on saved description; handoff looked up; status guard (`status-cycle.md`; ≥L1: applied, every side `*_running`; L0: recorded) | all |
| Q2 Criteria | `acceptance.yml` | every `source: issue` AC proves its origin (`issue_lines` / `source_quote`); derived/ambiguous carry `assumption`; inferred criteria confirmed by the human (`qa_run.py criteria`, ≥L1) | all |
| Q3 Impact | `impact.md`, `diff-plan.json` | every area linked to ≥1 scenario (checked at Q4) | all |
| Q4 Plan | `plan.yml` | `--check-plan` exit 0 (coverage, minimum types, risk order, every issue line → AC or `excluded_lines`) | all |
| Q5 Environment | `env.json` | `qa-env health` + profile `health_checks` ok; MR commit = deployed commit or its ancestor (MR files reworked after it → verdict cap). Not met → Q5 `failed`, run continues: every scenario blocked, verdict Blocked | ≥L1 |
| Q6 Execution | ledger + evidence | every scenario terminal; `qa_evidence.py index` + `--check-ledger` exit 0 | ≥L1 |
| Q7 Verdict | `verdict.json` | `--verdict` exit 0 | ≥L1 |
| Q7b Judge | `qa-judgment.json`, `report.md` | `loop.state` `passed`; `ended_below_min` + `below_min_score` answer `publish_anyway` / `publish_with_status` (L2+ only); `blocked` → Q10 outcome `blocked` | ≥L1 |
| Q8 Automation | E2E branch + MR, or no-op | `record-mr` (≥`stability_runs` green on one spec set, review 10 + lint clean, ≤3 rounds) → `passed`; `plan` no-op → `skipped` | L3 |
| Q9 Approval + publish | `preview.md`, `publish.json` | approved preview published (`record` → outcome `published`) | ≥L2 |
| Q10 Cleanup | `cleanup.log` line | plan from `qa_cleanup_plan.py`; registered resources only; stop on first failure | ≥L1 |

## Running a phase

Instructions load per phase, never whole skill.

1. `python3 scripts/qa_run.py next --run-dir <run_dir>` → `action`, `phase`, `card` (`references/phases/<Qn>.md`), `gate` argv (run paths filled), `record`. No run dir → Q0.
2. Read card only; do its steps. Created resource → `qa_run.py register` at creation. Agent writes judgment content only (ACs, scenarios, adherence, triage signals); scaffolds from scripts (`qa_run.py init-ledger`); schemas read on schema error only.
3. Gate exit 0 → run `record` (`qa_run.py phase --set <Qn> --state passed`: re-runs gate, updates `run.json`). Exit 2 → fix artifact per `errors`; phase reference named by card = edge cases, read then.
4. Repeat. `wait` = open pause: re-ask its question. `report` = L0 end. `done` / `new_run` = stop / new run at Q0.

Gate argv + exit codes: `references/gate-commands.md`. Scripts print one compact JSON line (`ok`, `wrote`, `summary`; failure: first 10 `errors` + `error_count` + `errors_file`); `--verbose` = full JSON. Exit 1 never used; 2 = fix + re-run; 3 = unreadable input.

## Input budget

- Q1: comments read once, summarized in `intake.md`; resume reads `intake.md`.
- Q3: local `git diff` via `qa_run.py diff-plan` (lockfiles, generated, tests skipped; ≤ 300 lines per mapped file); MCP diffs only when commit not local.
- Q6: runner console → `raw/runner-<dir>-run-<n>.log`; read merge result, failed round `tail -n 40`. Browser assertion on text (a11y snapshot / page text); screenshot saved to file, viewed only for visual / usability scenarios.

## Checkpoint + stall

Detail + `run.json` records: `references/failure-triage.md`.

- **Checkpoint** every `execution.budget.checkpoint_min`: near it start no long step; at it finish in-flight cycle, pause + ask; wait indefinitely, delete nothing. "continue" → next window; "stop" → unrun = `not_run`, never `pass`; run incomplete.
- **Stall** (any time): failure outside triage classes, repeat without change, unexpected tool/MCP/env answer, unresolvable ambiguity, step outside profile/invariants → stop + ask: phase, what was tried, what is needed. Foreseen failures follow caps without asking.

## Bridge mode (`qa-agent`)

Run as subagent = no human channel. Any pause (`qa_run.py next` action `wait`; Q0 profile exit 3 before `run.json`): record it (`run.json` `pauses[]`; Q0: profile errors), then end the turn with final line `PAUSED: <reason> <path>` exactly as `next` prints in `bridge` (Q0: `PAUSED: profile <profile path>`). Parent session shows `<path>` verbatim (preview: whole `preview.md`; criteria: whole `criteria.md`) to the human, re-invokes `qa-agent` with the human's literal reply → record it as `answer` + `answer_text`. Never infer an answer (`approve`, `continue`, `publish_anyway`, `publish_with_status`) from request text ("homologate and publish") or from the parent's paraphrase; unclear reply → ask again (`PAUSED` again).

## Criteria confirmation (Q2)

Nobody wrote the criteria → agent does not know what correct means; criteria inferred from delivered code always agree with it. ≥L1: `qa_run.py criteria` opens `criteria_approval` when no AC is documented or a critical/high AC is inferred → show `criteria.md` verbatim, wait. No approval → nothing runs: `plan_only` (L0 plan, no verdict) or `stop`. Never answer for the human.

## Approval before publish (Q9)

L2+ only, after all phases (incl. Q8 at L3). One `preview.md`: exact comment(s) with marker, attachments (file → scenario → AC, sha256, local folder), target status, target issue + project. Approve → publish exactly the approved file (payload parsed from it, hash-bound). Answer = the human's reply verbatim (`approval --answer-text`; resolved pauses carry `answer_text`, runs 0.12.0+). Adjust → new preview, new hash. Do not publish → end incomplete, keep all. Waiting = indefinite; nothing published, changed, deleted meanwhile. Approval of the preview naming the project = MCP project confirmation. Q1 status sync + Q8 MR stay automatic.

## References

Phase references (intake, criteria, impact, plan, environment, lanes, triage, verdict, judge, automation, publication, cleanup, report): named by each card, read for edge cases or on exit 2.

| File | When |
| ---- | ---- |
| `references/phases/<Qn>.md` | Phase card: inputs, steps, commands, exit (`qa_run.py next` names it) |
| `references/gate-commands.md` | Every script: arguments, exit codes |
| `references/run-directory.md` | Run dir files per phase, `run.json` content |
| `references/profile-schema.md`, `references/profile-schema-execution.md`, `references/profile-schema-policy.md` | Profile keys, YAML subset, gate extras, autonomy |
| `references/status-cycle.md` | Dev ↔ QA status cycle: Q1 guard, Q9 result statuses, re-homologation |
| `references/failure-triage.md` | Any failed run; checkpoint; stall |
| `references/entry-triggers.md` | Trigger phrases |
| `references/env-discovery.md` | `provider: auto`: local env cache, discovery, invalidation, trust |
| `templates/qa-profile.template.md`, `templates/qa-env.template.sh` | Profile / `qa-env` scaffolds |
| `templates/*.schema.json` | Artifact contracts: read on schema error only |
| `templates/qa-report-i18n.json` | Report + comment labels per language |
