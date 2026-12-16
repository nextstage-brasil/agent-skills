# QA profile

Project QA profile for `ns-qa-homologation`. Install at `docs/context/qa-profile.md`.

- This file is the **only** place for project-specific QA values. The skill reads keys; it never hardcodes values.
- Replace every `<placeholder>`. A profile that still contains a placeholder fails `qa_gate.py --check-profile` (exit 3); each error says whether the line is required or optional (delete the line).
- Commented lines (`# key: ...`) are optional: uncomment one only when the project needs it.
- Keep exactly **one** fenced `yaml` block. It must stay inside the supported YAML subset (see `references/profile-schema.md` → YAML subset).
- Field reference: `references/profile-schema.md`, `references/profile-schema-execution.md` and `references/profile-schema-policy.md`.
- Fields written by discovery carry a trailing `# inferred` comment. While any remains, autonomy is capped at L1. Remove the marker after you confirm the value.
- `environment.provider: auto` keeps machine facts (compose files, service roles, ports, seed/reset commands) out of this file, in the local cache `.nextstage-harness/local/qa-env.json`. Until one run proves that recipe healthy at the verified commit, autonomy is capped at L1.
- `autonomy_level` starts at `L1` (execute + local report). Raising it to `L2` / `L3` is an explicit human edit.
- Status **label names** live only in `tracker.status_source` (the GitLab sync config). This profile stores the config **keys**.

```yaml
qa_profile_version: 1
language: en                      # report + tracker comment language (BCP 47); bundled report labels: en, pt-BR
autonomy_level: L1                # L0 | L1 | L2 | L3

tracker:
  mcp_server: <mcp-server-name>
  product_project: <group/product-project or numeric id>
  qa_issues:
    mode: separate_project        # separate_project | same_project | none
    project: <group/qa-project or numeric id>   # only when separate_project
    # signal:                     # optional: how QA issues are recognized
    #   title_prefix: ["<QA issue title prefix>"]
    #   labels: ["<QA issue label>"]
    link_relation: "Related to"
  # ignore_authors: ["<bot-username>"]   # optional: comment authors skipped at intake
  status_source: docs/context/gitlab-sync-config.md
  status_sync:                    # gitlab-sync-config KEYS, never label names; *_from = one key or a list
    dev_from: [status_ready_for_homologation, status_done]   # dev issue states a homologation may start from (the dev flow ends in status_done)
    dev_running: status_in_homologation
    qa_from: [status_backlog, status_homologation_rejected]  # rejected = re-homologation after a fix
    qa_running: status_in_progress
  status_result:                  # QA issue status after Q9
    homologated: status_homologated
    homologation_rejected: status_homologation_rejected
  # dev_result:                   # optional: dev issue status after Q9 (unset = dev issue stays in dev_running)
  #   homologated: status_homologated
  #   homologation_rejected: status_backlog   # a state the dev flow starts from again
  mr_edit: none                   # glab | none
  comment_visibility: internal    # internal | public (public = every issue reader, customers included)
  attachments: { max_per_comment: 10 }

environment:
  provider: script                # script | auto | url | none
  # auto = no project script: the skill's generic driver starts the app from a local, git-ignored environment
  #        cache that discovery writes (references/env-discovery.md). Delete the script line below for auto.
  script: scripts/qa-env.sh       # provider script: qa-env contract up | health | seed | reset | down | info (scaffold: templates/qa-env.template.sh)
  # url: <dedicated run environment URL>            # only when provider: url
  # version_url: <URL returning the deployed commit> # required when provider: url
  health_checks:                  # "{api}" = the qa-env "urls" entry named api
    - { kind: http, url: "{api}/health", expect: 200 }
    - { kind: login }
  timeouts: { up: 1800, seed: 600, reset: 600, default: 120 }   # seconds per qa-env call

auth:
  strategy: ui-form               # ui-form | api-token | storage-state
  credentials_env: [QA_LOGIN_USER, QA_LOGIN_PASSWORD]   # env var NAMES only, never values
  # credentials_file: <gitignored-credentials-file>                        # optional
  # session_check: { kind: local_storage, keys: ["<access-token-key>"] }    # optional

execution:
  runner: <cypress | playwright | none>
  e2e_root: <in-repo e2e dir or external e2e repo path>   # monorepo: e.g. tests-e2e (subdirectory of the product repo)
  e2e_authoring: auto             # auto | repo-local | ns-e2e-tests
  e2e_git:                        # required at L3 (Q8 automation MR)
    base_branch: <e2e-base-branch>
    branch_pattern: "qa/{iid}-{run_id}"   # placeholders {iid} {run_id} {slug}; {iid} or {run_id} required; L3: {run_id} required
    commit_prefix: "test(e2e):"
    commit_language: en           # E2E repo commit convention (BCP 47)
    remote: origin
    protected_branches: []        # branch names or * globs never pushed; base_branch always protected
  e2e_lint:
    forbid_spec_intercepts: false # true: network intercepts belong in support code, not in specs
  browser_tool_preference: [playwright-mcp, claude-in-chrome, claude-browser-pane, cursor-ide-browser]   # references/browser-tools.md
  stability_runs: 2
  budget:
    checkpoint_min: 60

data:
  run_prefix: "<run data prefix>"
  seed: { kind: script, ref: <seed-script-or-endpoint> }   # api | script | none
  mock:
    allowed: true
    order: [product_api, db_fixture, response_intercept]
  teardown: discard_env           # discard_env (provider script / auto) | none (provider url)

evidence:
  dir: docs/qa/{run_id}          # run_id = <dev iid>-<UTC timestamp>
  capture: [screenshot, console, network, runner_video]
  pii_fields: ["<css-selector>"]   # required at L2+: selectors masked before every screenshot, or none_on_screens; [] = no screenshot published

cleanup:
  on_full_success: [containers, volumes, images, worktrees, evidence]
  keep_local_report_at_L1: true
  log: docs/qa/cleanup.log

verdict:
  criticality_weights: { critical: 4, high: 3, medium: 2, low: 1 }
  blocked_scenario_ratio: 0.2

judge:
  weights: { coverage: 3, depth: 2, impact: 1.5, evidence: 1.5, data_realism: 1, stability: 1 }
  min_score: 8.5

policy:
  e2e_reviewer: ns-reviewer
```
