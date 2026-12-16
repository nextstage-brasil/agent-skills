# Environment discovery + local cache (`provider: auto`)

No project `qa-env` script: generic driver `scripts/qa_env_auto.py` runs env from local cache written by `scripts/qa_env_discover.py`. Same contract (`qa-env-contract.md`), same ownership rules. Own script exists → `provider: script` wins (`--check-profile` refuses `auto` beside existing `environment.script`).

## What lives where

| File | Holds | Versioned |
| ---- | ----- | --------- |
| `docs/context/qa-profile.md` | Team policy: levels, tracker, verdict/judge, cleanup, `health_checks` | yes, human-reviewed |
| `.nextstage-harness/local/qa-env.json` | Machine facts: compose files, service roles, port modes, health paths, seed/reset argv, fingerprints, tool versions, validation, timings | no |
| `.nextstage-harness/local/qa-env.md` | Generated human summary | no |

Cache schema: `../templates/qa-env-cache.schema.json`. Ignored via `git rev-parse --git-path info/exclude` (common git dir: linked worktrees too), entry `/.nextstage-harness/local/` added once after `git check-ignore`. Harness `.dockerignore` excludes `/.nextstage-harness/`: never in build context.

**Never cached:** secrets, `.env` values, `environment` / `env_file` content. Env var **names** only. Commands = argv arrays; `argv[0]` ∈ `docker npm pnpm yarn make composer php python3` or repo script path. Secret scan before every write → refused.

## Discovery (`qa_env_discover.py`)

Script-first; LLM reads only `unresolved[]`.

1. Inventory (bounded, read-only): root `compose*.y*ml` / `docker-compose*.y*ml` (Compose default file + `.override`; other variants only when answered), Dockerfiles named by model, `package.json` / `composer.json` `scripts`, `Makefile` targets, `artisan` (root + in-repo build contexts).
2. Resolve compose read-only: `docker compose config --no-interpolate --format json`. `${VAR}` stays literal; output parsed in-process, never printed. Only `config` + `version` run; nothing created.
3. Classify services: `frontend` / `api` / `database` / `cache` / `worker` / `other` (image + name tokens, published ports).
4. Ports per service:

| Compose port | Mode | Driver |
| ------------ | ---- | ------ |
| `"3000"` | `ephemeral` | keep |
| `"${API_PORT:-8080}:8080"` | `env` | reserves free host port per run, sets var |
| `"3000:3000"`, fixed `container_name` | `fixed` | run override in run worktree (`ports: !override`, `container_name: !reset null`); needs Compose ≥ 2.24.4, else refused with update instruction |

Project `qa-<run_id>` isolates networks + volumes. `external: true` volumes/networks → `compose.shared[]`: not run-owned, never removed; data left there → ledger `residual_state`.

5. Seed/reset candidates by script name (`db:seed`, `seed`, `db:reset`, `make seed`, `artisan` …). Runs in compose service built from that directory (`docker compose exec -T`), else on host in run worktree; `QA_RUN_ID` + `QA_DATA_PREFIX` set. Stdout lines `entity<TAB>ref<TAB>real|db_fixture` → `seed` `data[]`.
6. Ambiguous → `unresolved[] {key, question, candidates, sources}`. Answer from evidence, else ask human **once**: `qa_env_discover.py answer --key <key> --value <json>`. Answer kept in `answers[]`, re-applied each rediscovery while it fits facts. No compose file → key `provider` (`fixed_url` / `slot` answer, or profile `provider: script`).

Answer keys: `provider`, `compose.files`, `urls.app`, `urls.api` (`"service"` / `"service:port"`), `services.<name>.role`, `commands.seed`, `commands.reset` (`{"argv": [...], "service": ...}` / `null`), `fixed_url` (`{"urls": [{name, url}], "version_url"}`), `slot` (`{"stack": [argv]}`).

## Invalidation

| Trigger | Action |
| ------- | ------ |
| Q0 `check`: fingerprint (file hashes, `scripts` tables, Compose version) equal | Cache used; nothing read |
| Fingerprint differs | Rediscover (answers kept); cache unvalidated until next healthy Q5 |
| Q5 `up` exit 1, `error` starts `recipe: <signature>` (`override_refused`, `unknown_service`, `port_in_use`, `missing_file`, `invalid_compose`) | `rediscover --run-dir --up-output`: 1 per run (`run.json environment.rediscover`, mirrored `env.json attempts.rediscover`) → re-pin → `retry_up` once. Already used / unresolved left → `blocked` |
| `up` fails without signature | ENV triage (`environment.md`, reset ≤ 2) |
| Human: "rediscover the QA environment" | `qa_env_discover.py discover` (full) |

Retry fails → Q5 `failed`, verdict Blocked; report §7 "environment recipe needs review" + recipe diff.

## Trust + pin

- Recipe hash = cache minus `created_at`, `validation`, `timings`. `--check-profile` prints `env_cache_sha256`; Q0 writes it to `run.json` (like `profile_sha256`).
- Cache missing / stale / unresolved → `--check-profile` exit 3 (run `check` / `answer` first).
- `validation` null or bound to other recipe hash → effective level ≤ **L1** (cap reason in report §1). `qa_run.py phase --set Q5 --state passed` (healthy + commit verified + pinned recipe) writes `validation {at, run_id, commit, recipe_sha256}`: next run uncapped.
- Recipe differs from `run.json env_cache_sha256` → `qa_env_auto.py` refuses (exit 2, stall) and Q5 gate refuses. Only `rediscover` re-pins.
