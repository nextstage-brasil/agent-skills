# Q6 Execution lanes

`plan.yml` scenarios against Q5 env, plan (risk) order; effective ≥ L1. Output `qa-ledger.json` (`../templates/qa-ledger.schema.json`), `results/` (JUnit rounds), `runner/` (round manifests), `evidence/` (captures + assertion records). Failures: `failure-triage.md`. Tools: `browser-tools.md`. Rounds: `runner-rounds.md`. Evidence: `evidence-capture.md`.

## Lanes

| Lane | Scenarios (Q4 assigns) | Evidence | Pass needs |
| ---- | ---------------------- | -------- | ---------- |
| `runner` | positive, negative, business_rule, regression with deterministic assertion | JUnit (`results/`), screenshot, `runner_video` | ≥1 `junit` |
| `browser` | usability, visual, responsive, exploratory; all when `runner: none` | screenshot, console, network, assertion | ≥1 screenshot; tool with `navigate` + `screenshot`; 0.9.0+: pass ≥1 assertion `match: true`, fail ≥1 `match: false` |

Runner first: anything assertable becomes executable spec. Browser lane = complement, never substitute for runner scenario.

## Ledger skeleton (Q6 start)

Before first run: `python3 scripts/qa_run.py init-ledger --run-dir <run_dir> [--browser-tool <id|none> [--tool-missing <cap>]...]` (browser scenarios need probe result; never overwrites). Builds:

| Key | From |
| --- | ---- |
| `run_id`, `issue`, `mr` | `run.json` (`mr` pin; `null` when none) |
| `environment {commit, url, health, resets}` | `env.json` (`urls[name=app]`; `resets` = `attempts.env_reset`, run-wide) |
| `criteria[]` | `acceptance.yml` (`id`, `text`, `source`, `criticality`) |
| `scenarios[]` | `plan.yml`, same order (`specs` copied): `status: not_run`, `not_run_reason: "pending execution"`, `attempts: 0`, `triage: null`, `data_source` (least real `env.json` `data[]` entry for it; none → `real`), `evidence: []`, `history: []`; browser lane + `tool` |
| `findings`, `judge_rounds` | `[]` (`adherence` added at Q7b) |
| `residual_state` | `provider: url` → every `env.json` `data[]` entity; `script`/`auto` → `[]` (+ data in `auto` shared volumes) |

Every planned scenario stays in ledger. Never delete one to go green.

## Runner lane

1. **Spec source**, profile `execution.e2e_authoring` (`auto` / `repo-local` / `ns-e2e-tests`): same table as Q8, `automation-handoff.md` → Authoring.
2. **Reuse first:** run spec files scenario declares (`specs`; reuse = declared `existing` hit). New/adjusted spec only when none covers scenario; written at declared path.
3. **Where:** run-owned worktree of E2E repo, from `<remote>/<base_branch>` (`e2e_git`; none → `origin/HEAD`), fetched first: `git -C <e2e_root> worktree add --detach .worktrees/qa-<run_id>-e2e <remote>/<base>` (`qa_run.py register --kind worktree --via agent --repo-root <e2e_root> --id <path relative to it>` before writing). **In-repo E2E folder** (monorepo: `e2e_root` = product repo subdirectory, no own `.git`): whole-repo worktree, same command with `git -C .`, `repo_root: .`, `id` = `.worktrees/qa-<run_id>-e2e`; specs under `<e2e_root>/` inside it. Never write specs in human checkout. No commit/push in Q6 (L3: Q8, `automation-handoff.md`). Q10 removes it on full success only.
4. **Tags** in `it`/`test` title: bare `@S-n` + one `@AC-n` per covered AC, never issue number; coexist with `@smoke` / `@regression`. Credit only from declared spec files (`test-design.md` → Declared specs; 0.9.0–0.12.x runs: `@<iid>:S-n`). Exact tokens; mapping: `junit_to_ledger.py` docstring.
5. **Run** one round per invocation: `python3 scripts/qa_runner.py command --run-dir <run_dir> --profile <md> --spec <path>... [--reused <path>]...` → lint, manifest `runner/results-run-<n>.json`, argv (retries 0, base URL = run env, JUnit → `results/run-<n>/`, raw → `raw/results-run-<n>/`). Run argv in printed `cwd` + `env`, console → printed `log` (read merge result; failed round `tail -n 40`). Never hand-build runner command (`runner-rounds.md`).
6. **Merge** each round once: `python3 scripts/junit_to_ledger.py --ledger <run_dir>/qa-ledger.json --junit results/run-<n>/ [--change S-<n>=<env_reset|reseed|spec_fix>]...` → one history run per mapped scenario + junit evidence; terminal triage applied (non-terminal → `not_run` "triage in progress"). Closed `fail`/`flaky`/`blocked` scenario (shared spec re-run) → no run, `ignored_terminal`; now passing → `contradicts: true`, `stall: true` → **stall**, never ignored. `unmapped` / `skipped` → fix tags or spec, new round. Recorded fields + refusals: `runner-rounds.md` → Merge.
7. **Captures:** `qa_evidence.py add` per scenario (`evidence-capture.md`).
8. Failed run → `failure-triage.md` (record `health`, `signals`, `suggested_class` on that run, then `qa_triage.py`).

## Browser lane

1. Tool + capability probe: `browser-tools.md`. No tool → scenario `blocked`, `tool: {name: none, missing: [...]}`, `triage: ENV`, `blocked_reason`; runner lane continues.
2. Per run: navigate → act → assert on a11y snapshot / page text → record assertion → mask PII → screenshot to file (viewed only for visual / usability judgment) → console + network (when capable).
3. **Assertion record** per check → `qa_evidence.py add --kind assertion` (`browser-tools.md` → Assertion records). Report "Got" = last unmet record.
4. Append history run by hand: `{outcome, change, health, signals, suggested_class}` (no `source`; failed run + `failure`: observed text, one line ≤ 300 chars, no secrets), `attempts` = history length. Then triage. `failure` required on failed runs when `run.json` `skill_version` ≥ 0.7.0.
5. Console JS errors / unexpected 4xx-5xx → candidate finding (`class` per project, `reproduced` ≥1); never silently ignored.

## Data

Only Q5-prepared run data (`environment.md` → data cycle). `data_source` per scenario: `real` | `db_fixture` | `response_intercept` (runner stub, last rung). Reseed = DATA retry (`failure-triage.md`).

## Gate

| Check | Pass |
| ----- | ---- |
| Every scenario terminal | `pass` / `fail` / `flaky` / `blocked` (+`blocked_reason`) / `not_run` (+`not_run_reason`, never skeleton `pending execution`: gate rejects); replay of `history` matches (`qa_triage.py`) |
| Evidence | `qa_evidence.py index` exit 0 |
| Ledger | `python3 scripts/qa_gate.py --check-ledger <run_dir>/qa-ledger.json` exit 0 (`blocked: true` allowed → Blocked reasons). Ledger `criteria` = `acceptance.yml` (once Q4 passed: no AC re-rated or dropped); scenarios = `plan.yml` ids, lane, type, covers (`plan_checked`); each runner run re-read from own `source` round (same outcome, one run per round, every file cited); 0.9.0+ round binding (`runner-rounds.md` → Gate) |

Then `qa_run.py phase --set Q6 --state passed`. Exit 2 → fix ledger per `errors` (never edit results to fit); same error twice unchanged → stall.

## Resume

Re-read `run.json`, then ledger. Next scenario = first `not_run` "pending execution", or first whose `qa_triage.py` action is non-terminal. Never re-merge round (refused).
