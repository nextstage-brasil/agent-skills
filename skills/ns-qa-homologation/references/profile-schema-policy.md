# QA profile schema — data, evidence, cleanup, verdict, judge, policy

Continuation of `profile-schema.md` (legend, YAML subset, gate extras there). `R` = required. Default `—` = none; profile must set it.

### `data`

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `run_prefix` | R | string | — | Run data id = prefix + `run_id` |
| `seed.kind` / `seed.ref` | R | `api`\|`script`\|`none` / string | — | Preconditions before tests. `script` → `qa-env seed` (provider `script` / `auto`). `api` → agent calls product API `ref`. Cycle: `environment.md` |
| `mock.allowed` | — | bool | `true` | Hard-to-create data only |
| `mock.order` | — | list | `[product_api, db_fixture, response_intercept]` | Most real → most artificial; scenario records `data_source` |
| `teardown` | R | `discard_env`\|`none` | — | `provider: script` / `auto` (run-owned slot) → `discard_env` required; Q10 discard removes data. `provider: url` → `none`: nothing discarded; leftovers → ledger `residual_state` |

### `evidence`

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `dir` | R | path template, MUST contain `{run_id}` | `docs/qa/{run_id}` | Gitignored; never versioned. `run_id` starts with dev iid. Run dir = `run.json` `evidence_dir` |
| `capture` | — | subset of `screenshot`, `console`, `network`, `runner_video` | all | Kinds `qa_evidence.py add` accepts |
| `pii_fields` | R at L2+ | CSS selector[] \| `none_on_screens` | absent | Closed by default. Selectors hidden in DOM before every screenshot (`--pii-masked`; no OCR); any unmasked → `pii_scrubbed: false`. `none_on_screens` = screens never show personal data (only way to publish unmasked). `[]` / absent → every screenshot `pii_scrubbed: false` → withheld at Q9 |

### `cleanup` (Q10)

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `on_full_success` | — | subset of `containers`, `volumes`, `images`, `worktrees`, `evidence` | all | Only after every phase gate passed (any verdict). Matrix: `cleanup.md` |
| `keep_local_report_at_L1` | — | bool | `true` | L1 keeps `report.md`, `qa-ledger.json`, `verdict.json`, `qa-judgment.json`, `evidence/`, `results/` |
| `log` | R | path | `docs/qa/cleanup.log` | One line per run; never deleted |

### `verdict` (Q7 — deterministic rubric)

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `criticality_weights` | — | `{critical, high, medium, low}` | `4, 3, 2, 1` | Confidence = Σ(weight × covered with evidence) / Σ(weight) |
| `blocked_scenario_ratio` | — | number 0–1 | `0.2` | Verdict Blocked when any critical AC `blocked` **or** blocked scenarios > ratio |

Caps fixed (not profile keys): flaky scenario on critical AC, critical AC `source: derived`, runner `none` with critical AC → max With reservations.

Verdicts: Homologated \| With reservations \| Not homologated \| Blocked. Ledger `mr: null` or env commit not verifiable against `mr.commit` → Blocked. Rubric: `verdict-rubric.md`.

### `judge` (Q7b — quality of homologation itself)

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `weights` | — | `{coverage, depth, impact, evidence, data_realism, stability}` | `3, 2, 1.5, 1.5, 1, 1` | Sum 10 |
| `min_score` | — | number 0–10 | `8.5` | Below → complement cycle: plan/run only actionable gaps; still below at cycle end → no publish, ask human (L2+) |

Distinct gate from `ns-judge` (acceptance, not delivery proof). Dimensions, loop: `homologation-judge.md`.

### `policy`

Section optional.

| Key | R | Type / values | Default | Rule |
| --- | - | ------------- | ------- | ---- |
| `e2e_reviewer` | — | skill or project agent | `ns-reviewer` | Q8 spec review (`ns-reviewer` mode `e2e-spec`); max 3 rounds; Approved only at 10 |

Fixed behaviour (not profile keys): final verdict only; comment published only on approval of exact preview (`publication.md`); Q9 result status set automatically (L2+); L3 opens E2E MR on own branch without approval, never merges.

## Autonomy

Levels, effective level, invariants: `../SKILL.md` → Autonomy levels, Invariants. Docker/E2E/GitLab authorization: `../../ns-harness/references/acceptance-tier.md`.

## Removed keys (0.7.0)

Fixed values (skill behaves same whatever profile says) or keys no script read. Old profiles still validate: key dropped + warning; fixed key with any other value → error. Delete lines.

| Removed key | Was |
| ----------- | --- |
| `tracker.kind` | always `gitlab-mcp` |
| `environment.isolation` | always `slot` |
| `auth.profile_under_test` | no effect |
| `execution.runner_retries_during_verification` | always `0` |
| `execution.budget.max_scenarios` | no effect (scenarios unlimited) |
| `execution.budget.on_checkpoint`, `on_stall` | always `ask` |
| `data.location` | always `disposable_env` |
| `evidence.pii_masking` | always `dom` |
| `evidence.keep_on_upload_failure` | no effect (not uploaded captures always kept) |
| `cleanup.scope`, `on_failure` | always `run_owned_only`, `keep` |
| `verdict.flaky_on_critical_cap`, `derived_critical_cap` | always `with_reservations` |
| `judge.on_below_min` | always `complete` |
| `policy.verdict_publish`, `publish_comment`, `set_status_labels`, `open_e2e_mr` | always `final`, `on_approval`, `auto`, `auto` |
| `policy.runner_none_critical_cap` | always `with_reservations` |
| `policy.close_issues`, `log_spent_time` | always `never` |
