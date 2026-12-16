# Runner rounds (Q6 runner lane, Q8 stability)

One round = one runner invocation. Script builds command; agent runs it; merge binds result to round. Never hand-build runner command, never copy or edit JUnit report. Rules marked 0.9.0+ apply to runs whose `run.json` `skill_version` ≥ 0.9.0.

## Command

`python3 scripts/qa_runner.py command --run-dir <run_dir> --profile <md> [--repo .] --spec <path>... [--reused <path>]... [--phase Q6|Q8] [--url-name app]`

| Step | Rule |
| ---- | ---- |
| Paths | `--spec` relative to runner cwd = worktree E2E dir (in-repo layout: `<e2e_root>/` inside worktree). `--reused` = spec run as-is (plan `existing` hit) |
| Target | base URL = `env.json` `urls[name=app]`; must equal ledger `environment.url` |
| E2E commit | worktree HEAD; 1st round = `<remote>/<base_branch>` (`e2e_git`; none → `origin/HEAD`); later rounds = 1st round's commit. Spec edits stay uncommitted |
| Lint | `lint_e2e_antipatterns.py` rules. New/adjusted spec: any finding refuses round (class TEST: fix spec). Reused spec: findings = warnings, except `in-spec-retries` / `expected-failure` (always refuse) |
| Snapshot | each spec copied to `raw/specs/<dir>-run-<n>/<path>` (spec fix diff source) |
| Manifest | `runner/<dir>-run-<n>.json` (`../templates/qa-round.schema.json`): round folder, runner, base URL, E2E commit, specs + sha256 + `reused` + `assertions` (`ok` / `missing`), lint, argv, env |
| Output | `argv`, `cwd`, `env`: retries 0, base URL, JUnit into `<dir>/run-<n>/`, screenshots/videos into `raw/<dir>-run-<n>/`, `QA_RUN_ID` + `QA_DATA_PREFIX`; `log` = `raw/runner-<dir>-run-<n>.log` |

`<dir>` = `results` (Q6) / `automation` (Q8). Executes nothing except read-only git.

**Console budget:** run argv with stdout + stderr redirected to `log` (beside round's raw folder: runner may wipe that folder). Never read log whole: merge result first; failed round → `tail -n 40 <log>`.

## Lint rules guarding results

| Rule | Finding |
| ---- | ------- |
| `no-assertion` | tagged test without assertion (`expect` / `expect.soft` / `expect.poll`, `.should` / `.and`, `assert*`, `.toHave*` / `.toBe*`, or helper listed in lint config `assertion_helpers`) |
| `in-spec-retries` | retries set in spec (`retries:`, `this.retries(`, `Cypress.config('retries'`) |
| `expected-failure` | `test.fail(` / `test.describe.fail(`: inverted outcome |

`in-spec-retries` + `expected-failure` cannot be disabled in config.

## Merge (Q6)

`junit_to_ledger.py --junit results/run-<n>/` (or round files, all of them, as repeated `--junit`). 0.9.0+:

- Round folder + Q6 manifest required; manifest `base_url` = ledger `environment.url` (results of another build refused).
- Credit 0.13.0+: case `file` = spec scenario declares (`specs`) + bare `@S-n`, or exact title in that spec's `cases`. Undeclared file, no `file`, issue-prefixed tag → `unmapped` hint, no run (`test-design.md` → Declared specs). 0.9.0–0.12.x: `@<iid>:S-n` / `@<iid>:AC-n` credit, bare = hint, other issue ignored.
- Each history run gets `target_url` + `spec_sha256` (hash of scenario's spec files from manifest).
- `--change spec_fix` needs changed `spec_sha256`; unchanged spec → `--change none`; changed spec under `none` → refused. Spec fix writes `raw/spec-fix/S-<n>-<k>.diff` (snapshot diff, redacted) + `fix_diff {path, sha256, added, removed}`; report shows it.
- Ledger `e2e_commit` = manifest commit; other commit → refused.
- Report whose content (whitespace/comments ignored) already backs another report → refused: copy is never new round.

Before 0.9.0: one `results/<name>.xml` or round folder; bare tags; no manifest.

## Gate (0.9.0+, `--check-ledger`)

Runner run source = round folder with manifest; `target_url` = manifest = `environment.url`; `spec_sha256` recomputed from manifest; `spec_fix` / `none` match spec change; `fix_diff` present + hash; one `e2e_commit`; every round file cited by scenario; no two cited reports with same content.

## Q8

`qa_runner.py command --phase Q8 --spec ...` on declared spec set → run argv → `qa_automation.py record-run --junit automation/run-<k>/` (same credit rule as merge). 0.9.0+: round folder + Q8 manifest; manifest specs ⊆ declared specs, same content; target = run env. Copied report (any earlier file) refused.
