# Q5 Environment + data

Env dedicated to run, healthy, at MR commit, seeded. Output `<run_dir>/env.json`. Runs at effective level ≥ L1 only (L0: skip). Script contract: `qa-env-contract.md`.

## Provider

| `environment.provider` | Env source | Run-owned | `up` / `down` | Seed | Commit from |
| ---------------------- | ---------- | --------- | ------------- | ---- | ----------- |
| `script` | `qa-env` creates it | yes (registered resources) | yes | `qa-env seed` or product API | `qa-env info` |
| `auto` | `python3 scripts/qa_env_auto.py` (generic `qa-env`) from local cache (`env-discovery.md`) | yes | yes | `qa-env seed` or product API | `qa-env info` |
| `url` | Provisioned outside agent, dedicated to this run | **never** — Q10 never touches it | no | product API only | `environment.version_url` |
| `none` | — | — | — | — | — (no execution; effective L0) |

Isolation `slot` only: env dedicated to this run. Shared env → MUST NOT seed or execute; stop.

## Steps (`provider: script` / `auto`)

1. `up --run <run_id> --ref <MR head commit>`. `mr: none` → ref = dev issue source branch when known, else skip `up`; verdict Blocked later. `auto` `up` exit 1 → `qa_env_discover.py rediscover --run-dir <run_dir> --up-output <file>`: `retry_up` → `up` once more; `env_failure` → **Failures**; `blocked` → Q5 `failed` (`env-discovery.md` → Invalidation).
2. Validate output (`--check-env`); register each resource (`qa_run.py register`, `cleanup.md`) **before** next call.
3. `health` → script checks.
4. Profile `health_checks`, in order: `http` → resolve `{name}` from qa-env `urls`, GET, status = `expect`; `login` → one authentication via `auth.strategy` (credentials from `auth.credentials_env` / `credentials_file`, never printed); reuse session per `auth.session_check`. Unknown `{name}` → stall.
5. `info` → `commit`. Compare with MR head commit (prefix match either way).
6. Seed (`data.seed.kind`): `script` → `seed --prefix <data.run_prefix>`; `api` → agent calls product API `ref` with run-prefixed data; `none` → skip.
7. Write `env.json`; `qa_run.py phase --set Q5 --state passed` (re-checks `health: ok` + `commit_verified: true`).

`provider: url`: skip 1–2 + `qa-env` calls; health = steps 3–4 against `environment.url`; commit = GET `version_url` (bare SHA or JSON `commit`); seed `api` only.

## Gate

| Condition | Result |
| --------- | ------ |
| Script + profile checks all pass | healthy |
| Env commit = MR commit | verified |
| Env commit ≠ MR commit, but MR commit is ancestor of it (monorepo import, merge commit inside deployed history) | Run `python3 scripts/qa_commit_ancestry.py --run-dir <run_dir> --repo . --mr-commit <mr sha> --env-commit <env sha> --mr-file <path>...` (every MR changed file; read-only `git merge-base --is-ancestor`, `git rev-list --count`, `git log --name-only`; use MR's merge commit as seen in repo). Exit 0 writes `commit-ancestry.json` (`commits_ahead`, `retouched_files` = MR files changed again after MR commit); ledger gate treats commit as verified; `retouched_files` non-empty → verdict cap With reservations. `verdict.json` `commit.match` = `exact` / `ancestor`. Exit 2 → mismatch below. Ledger keeps real, different SHAs |
| Commit mismatch (no proof) / unreadable / `mr: none` | Gate fails, no retry (redeploy is not agent's call). `qa_run.py phase --set Q5 --state failed`; stop execution; `env.json` + ledger skeleton (`qa_run.py init-ledger`) `environment` record observed commit, every scenario `blocked` → `--check-ledger` `blocked_reasons` → verdict Blocked; Q10 outcome `blocked` |
| Health still failing after ENV retries | Whole run Blocked (see **Failures**) |

**Build changed mid-run** (human says build/env changed after Q5): re-run this check (deployed commit + health) on demand. Match → continue. Mismatch → rules above. No automatic re-check later.

## `env.json`

| Key | Content |
| --- | ------- |
| `provider` | `script` \| `auto` \| `url` |
| `urls[]` | `{name, url}` from `up`/`info` (url: `[{name: app, url}]`) |
| `commit`, `mr_commit`, `commit_verified` | Observed, expected, bool |
| `health`, `checks[]` | `ok` \| `failed`; script + profile check results |
| `data[]` | `{entity, ref, data_source[, scenarios]}` seeded; `scenarios` (S-ids) = which failure cards show ref (absent → every card) |
| `attempts` | `{env_reset, reseed}` counters; `auto`: + `rediscover` (0/1, = `run.json environment.rediscover`) |

Feeds ledger `environment {commit, url, health, resets}` (`qa_run.py init-ledger`: `urls[name=app]`, `attempts.env_reset`).

## Data cycle: prepare → test → discard

- **Prepare** in dedicated env only. Data id = `data.run_prefix` + `run_id`. Never reuse another run's data.
- **Ladder** (`data.mock.order`, most real first). Use next rung only when previous cannot create precondition; `mock.allowed: false` → first rung only.

| Rung | How | Ledger `data_source` |
| ---- | --- | -------------------- |
| `product_api` | Product API / product command (`qa-env seed` reports `real`) | `real` |
| `db_fixture` | Direct write to **run-owned** DB (`provider: script` only) | `db_fixture` |
| `response_intercept` | Runner/browser stubs response at Q6; last resort | `response_intercept` |

- Every scenario declares `data_source` in ledger. Non-`real` counted normally; report lists them apart.
- **Test** (Q6, `execution-lanes.md`) uses only prepared data.
- **Discard**: `provider: script` / `auto` → Q10 removes env (`data.teardown: discard_env`). `provider: url` → `teardown: none`: nothing deleted.

## `residual_state`

Ledger key always present (`[]` = nothing left). One `{entity, ref, reason}` per entity left outside run-owned resources: every seeded/created entity under `provider: url`; any write outside run env (forbidden — also stall). Data inside kept run-owned env → not residual (removed with env).

## Failures

| Class | Signal | Action | Cap | Exhausted |
| ----- | ------ | ------ | --- | --------- |
| ENV | `up`/`reset` exit 1, `health` not ok, profile health check fail, timeout, systemic 5xx | `reset` (or re-run `up` when env never came up) → steps 3–5 | 2 per run | Stop run; verdict **Blocked**; keep all (Q10 outcome `blocked`) |
| Recipe (`auto`) | `up` error `recipe: <signature>` | rediscover + `up` once (step 1) | 1 per run, apart from ENV | Q5 `failed`; verdict **Blocked**; report §7 "environment recipe needs review" |
| DATA | Precondition missing, prefix conflict, `seed` exit 1 | Reseed (`seed` / API) → re-run scenario | 2 per scenario | Scenario `blocked`; others continue |
| Contract break | `--check-env` exit 2/3, exit/`ok` mismatch, exit 2 refusal, non-run-owned id, unexpected answer | **Stall** (SKILL.md): stop + ask — phase, what was tried, what is needed | — | — |

Before triaging any failure as PRODUCT: health (steps 3–4) passes again. Counters in `env.json.attempts` (ledger `environment.resets` mirrors ENV count); caps independent of checkpoint. Q6 failures: `failure-triage.md`.
