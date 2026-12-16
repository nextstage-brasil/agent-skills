# NextStage Skills Migration

Migration notes for skills promoted into this repository as the canonical home for agent-agnostic workflows.

## Board sync — status via `set_issue_status` + status guard (2026-12-16)

| Skill | Version | Change |
| ----- | ------- | ------ |
| `ns-gitlab-board-sync` | 1.2 → 1.3 | **Behavior fix:** `Status: *` via `set_issue_status` only (never `set_issue_labels`). Status guard: read current status first; never overwrite in-progress/done/blocked; unexpected status → no change, report. Dropped `list_project_labels` (not a GitLab MCP tool) — unknown label names: ask human once, record in config |

Consumers: no config key renames.

## Repository renamed — `nextstage-brasil/skills` → `nextstage-brasil/agent-skills` (2026-12-16)

| Surface | Change |
| ------- | ------ |
| Default source | `packages/harness/src/source.js` `DEFAULT_SOURCE` + `templates/catalog.json` `source` → `nextstage-brasil/agent-skills` |
| npm metadata | `packages/harness/package.json` `repository.url` → `https://github.com/nextstage-brasil/agent-skills.git` |
| Docs / instructions | Current install commands use new name. Dated entries below keep old name (history) |

Existing installs keep working: GitHub redirects old name (web + git). Harness never compares NextStage `source` in `skills-lock.json`, so locks with old name stay valid. Redirect = tolerance, not contract.

**Consumer action (recommended):** in `skills-lock.json` change `source` `nextstage-brasil/skills` → `nextstage-brasil/agent-skills`; install with `npx skills add nextstage-brasil/agent-skills@<skill> --full-depth -y`. Same for `NEXTSTAGE_SKILLS_SOURCE` or `--source` when set to old name.

## Breaking change — harness installs no third-party skills (2026-11-30)

Third-party skills (unpinned upstream content, run with agent permissions) leave install flow.

| Before | After |
| ------ | ----- |
| `--preset agents` installed 8 externals (`langchain-*`, `mcp-builder`, `vitest`, `llm-evaluation`, `postgresql-table-design`) | NextStage skills only |
| `--preset full` / `--all` / `--yes` installed Anthropics `skill-creator` | Not installed; `ns-harness` → `references/project-skill-authoring.md` self-contained |
| `retired-skills.json`: `ns-skill-creator` → `skill-creator`, `langchain-fundamentals` / `langgraph-persistence` → externals | `ns-skill-creator` → `ns-harness`; old langchain ids join cleanup list |
| `npx skills` unpinned | Pinned `SKILLS_CLI` (`packages/harness/src/installer.js`) |

`templates/third-party-skills.json` replaces `external-skills.json`. Drives `harness update` / `init` cleanup and review-only suggestions printed after `init`.

Cleanup removes skill dir + agent adapters + `manifest.skills.external` + `skills-lock.json` entry — only when harness-owned (recorded in manifest, or lock `source` matches listed upstream). Same-name skill from other source untouched.

`postgresql-table-design` content absorbed (MIT, attributed) into `ns-harness` → `references/postgres-schema-design.md`; linked from `ns-coder`, `ns-reviewer`, `ns-postgres-rag`.

**Consumer action:** `npx @nextstage-brasil/harness update` (`--dry-run` previews removals). Want a third-party skill back → review source, install yourself at pinned commit: `npx skills add <source>@<commit-sha> --skill <id>`. Skills installed by hand outside harness (not in manifest, other source) → audit manually.

## Claude Code alignment (2026-11-18)

Harness outputs now work for Claude Code without changing Cursor or Antigravity behavior. Each change is either Claude-only (adapter/stub) or a bug fix for every host.

| Surface | Change | Cursor / Antigravity impact |
| ------- | ------ | --------------------------- |
| `CLAUDE.md` stub | `@AGENTS.md` import (Claude Code does not load `AGENTS.md` natively); calm wording; dropped `@.claude/agents` (directories cannot be imported). Unchanged legacy stubs upgrade on `sync` / `update` / `agents set`; edited files are left alone | None — file is Claude-only |
| Claude subagent adapter | `readonly: true` → `disallowedTools: Edit, Write, NotebookEdit` (Claude Code has no `readonly` field) | None — Cursor adapter keeps `readonly` |
| Claude-only install (`--agent claude-code`) | Adds the skills CLI `universal` agent so skills land in `.agents/skills/` with `.claude/skills/` symlinks; `agents-md` and subagent seeding now work | None — Cursor/Antigravity already used `.agents/skills/` |
| Managed `.gitignore` | Blanket `/.claude/` replaced by generated paths only (`skills/`, `agents/`, `rules/`, `worktrees/`, `settings.local.json`); legacy line removed on sync. Prune of an excluded Claude agent keeps `.claude/settings.json` | None |
| Cross-skill paths | 109 wrong-depth relative links fixed (e.g. `../../ns-harness/` from `SKILL.md`); new CI step `validate-skill-links.js` | Fix for all hosts |
| Layer rule paths | `ns-backend-tests`, `ns-gitlab-ci-generator`, `ns-spec-driven` unit-test generator read `.md` canonical rules (were `.mdc`) | Fix for all hosts |
| `ns-harness` 1.6.0 → 1.7.0 | `session-boot.md`: skip Reads of rules the host already injected (Read canonical when absent — Antigravity, missing adapter, fresh subagent). `subagent-dispatch.md`: Claude spawn vehicle. Question-tool wording covers `AskQuestion` / `AskUserQuestion` | Antigravity keeps reading canonical rules |

Consumers: `npx @nextstage-brasil/harness update` (or `sync`) refreshes adapters, `CLAUDE.md` stub, and `.gitignore`. A hand-edited `CLAUDE.md` needs the `@AGENTS.md` line added manually.

## Engineering guardrails + Test tiers (2026-10-24)

Portable engineering guardrails landed in generated/refined `AGENTS.md`, architecture-rules template, docker-and-testing snippets, and worker/review skills.

| Surface | Change |
| ------- | ------ |
| Generated `AGENTS.md` | New **Engineering guardrails** (Ask before / Never / library-drift rule) after Hard stops |
| Docker + testing snippets | **Test tiers** — default deterministic; live opt-in (marker + excluded from default CI/coder loop; credentials from env/secret manager) |
| `architecture-rules` template | Domain invariants; Ask before / Never; Live (on demand) suite row |
| `ns-coder` 2.3 → 2.4 | Ask-before gates; protected tests; default-tier-only pre-review |
| `ns-reviewer` 2.3 → 2.4 | Critical/Warning rows for secrets, weakened tests, default-tier live/LLM |
| `ns-judge` 1.0 → 1.1 | `scan_bypasses.py`: type-escape + expanded test-skip |
| `ns-backend-tests` / `ns-e2e-tests` 1.0 → 1.1 | Live group / stubbed third-party by default |
| `ns-langgraph-agents` 1.19 → 1.20 | Model role env vars; fake LLM default tier; LLM evals on-demand |
| `ns-harness` 1.5.2 → 1.5.3 | Snippets + agents-md + architecture-rules + git atomic + skill precedence |

Consumers: refresh `AGENTS.md` (`harness agents-md --force` or `/ns-harness` agents-md) and re-run architecture-rules prepare when updating constitution stubs.

## Add catalog skill — `ns-mcp-shield` (2026-09-28)

Secure MCP server development/review (OWASP GenAI Practical Guide v1.0). Catalog `depends`: none (standalone — no `ns-harness`). **Not** in `alwaysInstall` or presets — opt-in:

```bash
npx skills add nextstage-brasil/skills@ns-mcp-shield --full-depth -y
```

Category: `labs`. Progressive disclosure: `references/vulnerability-landscape.md`, `controls.md`, `minimum-bar.md`. License: CC-BY-SA-4.0 (OWASP attribution).

## Module 5 — agent platform + runtime remainder (2026-09-08)

| Skill | Version | Change |
| ----- | ------- | ------ |
| `ns-agent-platform` | 1.0 | New. Compute topology, multi-tenant, onboarding, LLM-gateway-as-product. `docs/specs/agent-platform.md`. Catalog + `skill-paths.json` + `agents` preset + `external-skills.json` `nsSkills` |
| `ns-agent-architecture` | 1.23 → 1.24 | Pointer only: Related skills + Gateway line (API entry ≠ LLM gateway product). No `depends: ns-agent-platform` |
| `ns-langgraph-agents` | 1.15 → 1.16 | `guardrail-and-adversarial.md`; cascade OR both signals; golden-set promotion; audit retention/query |
| `ns-agent-adaptation` | 1.4 → 1.5 | Malformed-arg self-validation in `tool-schema-design.md` |

Do not restate Wave 4 ADR/transport/provider (already 1.22/1.23). Parallel-producer already 1.15. New `catalog.json` key: `ns-agent-platform`.

## Modules 1–3 coverage wave (2026-09-07)

Build-grade gaps from fundamentos / single-agent / multi-agent modules. Module 5 out of scope.

| Skill | Version | Change |
| ----- | ------- | ------ |
| `ns-agent-adaptation` | 1.3 → 1.4 | `tool-schema-design.md`; typed schema inventory; reality-test gate; report Typed schema column |
| `ns-agent-architecture` | 1.21 → 1.22 | `inter-agent-transport.md`, `provider-selection.md`; multi-agent Failure/Compensation/Events in ADR (not defense-only); provider/hosting + threshold owner probes; sizing table |
| `ns-langgraph-agents` | 1.14 → 1.15 | Parallel producer staleness + settle-all; Reflection surface/content + blocking eligibility; iteration trace; escalate on non-convergence |

No new `catalog.json` key.

## Module 4 — AI-specific patterns coverage wave (2026-09-05)

Gateway intent routing = deterministic only (rule / cheap non-LLM / embedding). LLM `intent_classify` hop **FORBIDDEN**. Cascade escalate = post-generation confidence.

| Skill | Version | Change |
| ----- | ------- | ------ |
| `ns-postgres-rag` | 1.2 → 1.3 | `retrieval-augmentations.md` — Multi-Index + agentic additive Gate 2; routing key = ADR Gateway category |
| `ns-agent-architecture` | 1.20 → 1.21 | `gateway-calibration.md` — categories, tier, thresholds, always-escalate; conditional ADR section |
| `ns-langgraph-agents` | 1.13 → 1.14 | Cascade allows deterministic Gateway; `tool_executions` audit fields; measured semantic-cache thresholds; draft SSE pending HITL |

No new `catalog.json` key. Stacks on 1.20 defense pack; `architecture-defense-template.md` untouched.

## Architecture defense pack opt-in (`ns-agent-architecture` 1.20) (2026-09-05)

Step 9 after ADR: opt-in `docs/specs/agent-architecture-defense.md` (boundary, orchestration, failure/saga, events, A-vs-B, slide seed). Schema: `architecture-defense-template.md`. Grill CAP/saga/event gaps; never invent. ADR = implementation handoff. No new `catalog.json` key.

## Rename — agent pipeline IDs (2026-09-05)

Catalog keys and directories:

| Old | New |
| --- | --- |
| `ns-agent-engineering` | `ns-agent-adaptation` |
| `ns-multi-agent-architect` | `ns-agent-architecture` |

Aliases in `retired-skills.json` (plus legacy `multi-agent-architect`). README lists them as Stage 1 → 2 → 3 with `ns-langgraph-agents`. Scope unchanged — not a merge.

## AI-First doctrine gaps — Wave 4 (`ns-reviewer` 2.1 / `ns-agent-adaptation` 1.2) (2026-09-05)

`ns-reviewer`: AI/agent diff criteria under Review priorities (irreversible write without gate, prompt without version bump, audit UPDATE/DELETE = Critical; exact LLM equality assert = Warning + score cap 7–8; missing token/cost accounting = Warning, no extra cap). `ns-agent-adaptation`: episodic vs semantic external memory, retention liability, Reflection section. No new `catalog.json` key.

## AI-First doctrine gaps — Waves 2–3 (`ns-langgraph-agents` 1.13) (2026-09-05)

Distributed failure: availability vs consistency per block, multi-write compensation, concurrent-turn version checks. `max_cost_per_turn` stop wired to reservation rule. New `model-cascade-and-cache.md` (post-generation escalate; not intent_classify). No new `catalog.json` key.

## AI-First doctrine gaps — Wave 1 (`ns-agent-architecture` 1.18) (2026-09-05)

Orchestration pattern catalog (`orchestration-patterns.md`); throughput trade-off axis; per-context budget rows. No new `catalog.json` key.

## SDD nest under `sdd/` (2026-09-02)

Canonical SDD root: `docs/versions/{version_san}/sdd/`. All SDD face outputs (requirements, clarify, source, tasks, handoff, roadmap, subversions, delivery-units, ui-contract, spec-coverage, graph-spec, execution-plan) live there. `pm/` stays sibling under the same version folder. `docs/context/` and `docs/specs/` unchanged.

- SSoT: `skills/ns-harness/references/artifact-layout.md` (legacy read fallback + nest migration gate).
- Resume: `ns-spec-driven` → `references/session-continuity.md`.
- PM boundary: `ns-project-manager` → `pm-persist.md` excludes entire `sdd/` subtree.
- **GitLab MCP follow-up (server-side, out of scope here):** `generate_requirements` / publish defaults should accept explicit `docs/versions/{version_san}/sdd/requirements.md`; align server default away from version root.

## Remove catalog skill — `mcp-gitlab-usage` (2026-09-02)

`mcp-gitlab-usage` is no longer a harness catalog skill. The GitLab MCP server creates and updates it on first use (`get_mcp_gitlab_skill`). Removed from `catalog.json`, presets (`gitlab`), `skill-paths.json`, and install-time `depends`. Runtime body references remain (agents follow the MCP-written skill). Dropped retired alias `"ns-mcp-gitlab-usage": "mcp-gitlab-usage"` (target no longer in catalog). Do not re-add under `skills/mcp-gitlab-usage/`.

## Add catalog skill — `ns-graphrag` (2026-09-02)

GraphRAG **process** doctrine (ontology, schema-locked extract, logical edges with evidence and mentions, six answer shapes, cite-or-refuse). Frontmatter and catalog `depends`: `ns-harness`, `ns-postgres-rag`. **Not** in `alwaysInstall`; included in `agents` and `full` presets. Opt-in otherwise (pulls `ns-postgres-rag` when `depends` resolve):

```bash
npx skills add nextstage-brasil/skills@ns-graphrag --full-depth -y
```

Do **not** add `ns-graphrag` to `ns-postgres-rag` depends.

## Subagent spawn binds adapter model (`ns-harness` 1.5.1 / `ns-spec-driven` 1.8.1) (2026-08-28)

`subagent-dispatch.md`: child phase **MUST** spawn project agent by exact `manifest` `name` (`.cursor/agents/{name}.md` / `/{name}`) so YAML `model` applies. **FORBIDDEN:** Task `inherit`, `coder`, `generalPurpose` as stand-in (parent model leak). If platform cannot spawn `{name}`, stop; human invokes `/{name}`. Face `ns-spec-driven` 1.8.1 cites the same rule on Tasks. No new `catalog.json` key.

## Spec fidelity — Gate 0 detectors (`ns-spec-driven` 1.8) (2026-08-28)

Three generic detectors in `clarify-strict.md` after category checklist, before Gate 0: D1 unresolved value, D2 unanchored external source (+ unreachable-path escape = major premise, no re-block), D3 contradiction/capability. Default hit = major; critical only if public contract, persistence/schema, or feature impossible. D1 rescan on `requirements.md` contract tables at Consistency; D1 on task Contract at `task-generator`; D2 ledger on `ui-screen` mapped. Phase/order tables stay coverage + partition — not Clarify. No new `catalog.json` key.

## Spec fidelity — `ns-spec-driven` Clarify-Strict (2026-08-28)

Version **1.7**. Completeness before fidelity. Clarify-Strict **grill** = Gate 0; confirm gates 1–4 and brownfield 0.4 unchanged.

**Intake** phase: persist verbatim `docs/versions/{version_san}/sdd/source/{slug}.md` (anchors `S1`, `S3.1`, `S10.4`); never rewrite; never edit after Gate 1.

New version artifacts: `clarify-contract.md`, `unknowns-register.md`, `source/`, `spec-coverage.md`, `ui-contract.md` (UI only). Product pointer: `docs/context/reference-sources.md`.

Clarify-Strict (`references/clarify-strict.md`) ≠ `ns-requirements-enricher` (per-issue GitLab). `ns-project-manager` stays decoupled. No new `catalog.json` key.

## Restore catalog skill `ns-requirements-enricher` (2026-08-28)

`ns-requirements-enricher` is a catalog skill again (`skills/ns-requirements-enricher/`). Issue/chat execution-readiness (grill-me vs code) — **not** folded into PM, **not** merged with SDD Clarify.

- Frontmatter `provides: gate:requirements-enrichment` lives on this skill only (removed from `ns-project-manager`)
- Catalog `depends`: `ns-harness`; GitLab category + `--preset gitlab`
- Runtime: follow MCP-provisioned `mcp-gitlab-usage` for tool contracts (not an install `depends`)
- Retired: drop `"ns-requirements-enricher": "ns-project-manager"` (live names must not map away). `"requirements-enricher"` → `ns-requirements-enricher`
- Nested under PM: `ns-commercial-budget`, `ns-delivery-schedule` only

## Add catalog skill — `ns-postgres-rag` (2026-08-18)

PostgreSQL retrieval doctrine (`pgvector`, hybrid FTS, relational GraphRAG). Frontmatter and catalog `depends`: `ns-harness` (session-boot). **Not** in `alwaysInstall`, **not** in any harness preset (`full` included). Opt-in:

```bash
npx skills add nextstage-brasil/skills@ns-postgres-rag --full-depth -y
```

## Fold business skills into `ns-project-manager` (2026-08-14)

`ns-commercial-budget` and `ns-delivery-schedule` are no longer catalog skills. They live under `skills/ns-project-manager/references/<id>/` (own `workflow.md` + `references/` / `assets/`; no evals). Invoke `/ns-project-manager`. `ns-requirements-enricher` was nested in this fold, then restored as a catalog skill on 2026-08-28. Retired aliases in `packages/harness/templates/retired-skills.json` redirect remaining nested-face installs to `ns-project-manager`.

## Conventions

| Item | Rule |
|------|------|
| Directory names | `kebab-case` under `skills/<name>/` |
| Frontmatter `name` | Must match directory name |
| Language | English only for all artifacts |
| `SKILL.md` | Under 500 lines; workflow in body, details in `references/` |
| Templates / checklists | `references/` |
| Scripts | `scripts/` |
| Evals | `evals/evals.json` — 2–3 realistic prompts per skill |
| Path coupling | Use `ns-harness` (`depends` + `../../ns-harness/references/session-boot.md` from domain skills); never hardcode legacy factory skill paths |
| Skill dependencies | Declare `depends:` in frontmatter — resolved by `@nextstage-brasil/harness` and Skills CLI ([skills#861](https://github.com/vercel-labs/skills/pull/861)) |

## Session boot (summary)

1. Obey `AGENTS.md` already in host context — **never** tool-Read it
2. Read `agents.local.md` when present; load `.nextstage-harness/rules/`
3. Read `architecture-rules.md` first; layer rules by changed files
4. **Legacy:** `.cursor/rules/*.mdc` only when `.nextstage-harness/` is absent — `harness init` then `npx @nextstage-brasil/harness sync` (absorbs orphans)
5. Regenerate adapters with `npx @nextstage-brasil/harness sync` after editing canonical rules (also absorbs orphan `.cursor/rules/*.mdc`)

See `skills/ns-harness/references/session-boot.md` and `rules-sync.md`.

## Canonical paths

| Path | Meaning |
|------|---------|
| `.nextstage-harness/` | On-disk harness root (rules, agents, manifest) — **not** the skill name |
| `.nextstage-harness/rules/*.md` | Canonical rules |
| `.agents/skills/` | Installed skills (Skills CLI) |
| `docs/specs/` | Living domain specs |
| `docs/context/` | Product-wide context |
| `{version_san}` | Sanitized version id (e.g. `1.0.0`) |
| `docs/versions/{version_san}/` | Version folder (`sdd/` + `pm/`) |
| `docs/versions/{version_san}/sdd/` | SDD planning/delivery artifacts |
| `docs/versions/{version_san}/pm/` | PM deliverables (commercial budget, schedule, version card) |

## Skill catalog

See root `README.md` for the full catalog and `packages/harness/templates/catalog.json` for install presets and `depends`.

## Cross-skill dependencies

Declared in frontmatter `depends` (install-time) and referenced in skill bodies (runtime):

| Skill | `depends` |
|-------|-----------|
| `ns-harness` | — (base dependency) |
| SDD consumers (`ns-living-spec`, `ns-coder`, `ns-investigator`, `ns-spec-driven`) | `ns-harness` |
| `ns-reviewer` | `ns-harness` |
| `ns-judge` | `ns-harness`, `ns-reviewer` |
| `ns-execution-gitlab-issue` | `ns-harness`, `ns-reviewer`, `ns-judge`, `ns-autonomous` (calls it internally for Phase 2), `ns-coder` |
| `ns-autonomous` | `ns-harness`, `ns-reviewer`, `ns-judge` |
| `ns-gitlab-board-sync` | — (runtime: MCP-provisioned `mcp-gitlab-usage`) |
| `ns-requirements-enricher` | `ns-harness` |
| `ns-project-manager` | `ns-harness` |
| `ns-postgres-rag` | `ns-harness` (in `agents` / `full` presets) |
| `ns-graphrag` | `ns-harness`, `ns-postgres-rag` (in `agents` / `full` presets) |

SDD workflow ordering (internal `ns-spec-driven` phases including unit/e2e test-task references) and execution pairs (`ns-e2e-tests`, `ns-backend-tests`) stay as separate install phases.

## Install

```bash
npx @nextstage-brasil/harness
```

Or manually:

```bash
npx skills add nextstage-brasil/agent-skills@<skill-name> --full-depth -y
```

When CLI supports `depends`, transitive deps install automatically. Until then (`skills@1.5.14`), use `@nextstage-brasil/harness` or install peers explicitly — see `README.md`.

## Flatten domain folders (2026-08-14)

Domain folders (`sdd/`, `code/`, `gitlab/`, …) were removed. All catalog skills live at `skills/<name>/` again so cross-skill relative paths resolve correctly after install. Skill IDs unchanged.

**Consumer action:** reinstall skills; run `harness update` if lock files still reference old `skills/<domain>/<name>` paths.

## Domain folders + skill renames (2026-08-14, harness 1.x) — superseded

Catalog skills (except `ns-harness`) moved under domain folders. Several skills dropped redundant category prefixes from their IDs. Skill ID = **leaf directory name** (install path includes domain).

| Old path | New path |
| -------- | -------- |
| `skills/ns-spec-driven` | `skills/sdd/ns-spec-driven` |
| `skills/ns-sdd-living-spec-consolidator` | `skills/sdd/ns-living-spec` |
| `skills/ns-code-coder` | `skills/code/ns-coder` |
| `skills/ns-code-reviewer` | `skills/code/ns-reviewer` |
| `skills/ns-code-investigator` | `skills/code/ns-investigator` |
| `skills/ns-code-autonomous` | `skills/code/ns-autonomous` |
| `skills/ns-gitlab-board-sync` | `skills/gitlab/ns-gitlab-board-sync` |
| `skills/ns-gitlab-ci-generator` | `skills/gitlab/ns-gitlab-ci-generator` |
| `skills/ns-execution-gitlab-issue` | `skills/gitlab/ns-execution-gitlab-issue` |
| `skills/mcp-gitlab-usage` | `skills/gitlab/mcp-gitlab-usage` |
| `skills/ns-pm-unit-test-task-generator` | `skills/testing/ns-pm-unit-test-task-generator` |
| `skills/ns-pm-e2e-test-task-generator` | `skills/testing/ns-pm-e2e-test-task-generator` |
| `skills/ns-code-e2e-tests` | `skills/testing/ns-e2e-tests` |
| `skills/ns-code-backend-tests` | `skills/testing/ns-backend-tests` |
| `skills/ns-code-frontend-design` | `skills/frontend/ns-frontend-design` |
| `skills/ns-proto-creator` | `skills/frontend/ns-proto-creator` |
| `skills/ns-proto-visual-guide` | `skills/frontend/ns-proto-visual-guide` |
| `skills/ns-harness-agents-md` | `skills/docs/ns-agent-generator` |
| `skills/ns-harness-codebase-reverse-spec` | `skills/docs/ns-codebase-reverse-spec` |
| `skills/ns-harness-architecture-rules` | `skills/docs/ns-architecture-rules` |
| `skills/ns-harness-bootstrap-brownfield` | `skills/docs/ns-bootstrap-brownfield` |
| `skills/ns-harness-prepare` | `skills/docs/ns-harness-prepare` |
| `skills/ns-code-docs-writer` | `skills/docs/ns-docs-writer` |
| `skills/ns-code-best-practices` | `skills/docs/ns-best-practices` |
| `skills/ns-project-manager` | `skills/business/ns-project-manager` |
| `skills/ns-pm-delivery-schedule` | `skills/business/ns-delivery-schedule` |
| `skills/ns-commercial-budget` | `skills/business/ns-commercial-budget` |
| `skills/ns-requirements-enricher` | `skills/business/ns-requirements-enricher` |
| `skills/ns-agent-architecture` | `skills/labs/ns-agent-architecture` |
| `skills/ns-langgraph-agents` | `skills/labs/ns-langgraph-agents` |

**Root (unchanged):** `skills/ns-harness`.

Retired aliases for renamed IDs: `packages/harness/templates/retired-skills.json`. Dependency graph: `docs/dependency-graph.md`.

**Consumer action:** reinstall skills; run `harness update` + `prune-retired-skills`. Until Skills CLI resolves `depends` ([skills#861](https://github.com/vercel-labs/skills/pull/861)), install peers manually — see `docs/dependency-graph.md`.

## Removed `{product_root}` resolution (2026-08)

Harness install dir (`--dir`) **is** the project root. Retired path tokens:

| Old token | Replacement |
| --------- | ----------- |
| `{product_root}/…` | repo-relative `…` |
| `{harness_root}` | `.nextstage-harness/` |
| `{context_root}` | `docs/context/` |
| `{specs_root}` | `docs/specs/` |
| `{product_slug}` | dropped |
| `harness-discovery.md` | collapsed into `session-boot.md` |

Session boot: `skills/ns-harness/references/session-boot.md` (literal paths only). Keep `{version_san}` / `{subversion_san}`.

## Folded prepare workers into `ns-harness` (2026-08)

`ns-harness-prepare`, `ns-architecture-rules`, `ns-agent-generator`, `ns-codebase-reverse-spec`, and `ns-bootstrap-brownfield` are **retired** — workflows live under `skills/ns-harness/references/`. Face: `/ns-harness prepare this repo` or a single-worker prompt (architecture rules, AGENTS.md, reverse-spec, brownfield map). Retired aliases point at `ns-harness`.

## No tool-Read of `AGENTS.md` (2026-08)

Hosts already inject `AGENTS.md` (Cursor) or point at it (`CLAUDE.md`). Session boot, generated First action, and subagent bridges must **obey** it and **never** tool-Read it. Boot loads only `agents.local.md` + `.nextstage-harness/rules/` + `docs/context/` when needed.

## Breaking change — `ns-` prefix + SDD workers (2026-07-25)

All catalog skills were renamed with a global `ns-` prefix. Six SDD planning workers dropped the `pm-` domain prefix in favor of `sdd-`. The human PM face skill was renamed to `ns-project-manager`.

| Change | Detail |
| ------ | ------ |
| Global prefix | Every skill directory/frontmatter `name` is now `ns-<…>` (34 skills) |
| Face / base short names | `nextstage-harness` → `ns-harness`; `nextstage-spec-driven` → `ns-spec-driven` |
| SDD workers | `pm-clarify-requirements` → `ns-sdd-clarify-requirements` (also: requirements-generator, analyze-consistency, version-partitioner, task-generator, living-spec-consolidator) |
| PM face | `pm-requirements-copilot` → `ns-project-manager` |
| Harness on-disk root | Unchanged: still `.nextstage-harness/` at the install / project root |
| `alwaysInstall` | Only `ns-harness` — Spec-Driven / prepare come from presets (`spec-driven`, …) |
| `project-manager` preset | `ns-project-manager` + `ns-delivery-schedule` + `ns-requirements-enricher` + `ns-commercial-budget` (no SDD/code workers) |
| `ns-skill-creator` | **Retired** — use Anthropics `skill-creator`; see `ns-harness` → `references/project-skill-authoring.md` |

**Consumer action:** reinstall via `npx @nextstage-brasil/harness` or `npx skills add nextstage-brasil/skills@<new-name>`. After install, `harness init` / `harness update` removes retired directories when the replacement skill is present (`packages/harness/templates/retired-skills.json`). Preview: `npx @nextstage-brasil/harness prune-retired-skills --dry-run`.

New preset: `--preset project-manager` (`ns-project-manager`, `ns-delivery-schedule`, `ns-requirements-enricher`, `ns-commercial-budget`).

## Consolidate SDD workers into `ns-spec-driven` (2026-08-14)

Seven catalog skills merged into `ns-spec-driven/references/` as internal phases. Invoke only `/ns-spec-driven` (including resume / continue / partitioned slices). Retired aliases in `packages/harness/templates/retired-skills.json` redirect installs to `ns-spec-driven`.

| Retired skill | Replacement |
| ------------- | ----------- |
| `ns-sdd-clarify-requirements` | `ns-spec-driven` → `references/clarify-requirements.md` |
| `ns-sdd-requirements-generator` | `ns-spec-driven` → `references/requirements-generator.md` |
| `ns-sdd-analyze-consistency` | `ns-spec-driven` → `references/analyze-consistency.md` |
| `ns-sdd-version-partitioner` | `ns-spec-driven` → `references/version-partitioner.md` |
| `ns-sdd-task-generator` | `ns-spec-driven` → `references/task-generator.md` (`task-writer-agent` bridge) |
| `ns-sdd-execution-handoff-generator` | `ns-spec-driven` → `references/execution-handoff.md` |
| `ns-execution-orchestrator` | `ns-spec-driven` → `references/orchestrator.md` |
| `ns-pm-unit-test-task-generator` | `ns-spec-driven` → `references/unit-test-task-generator.md` |
| `ns-pm-e2e-test-task-generator` | `ns-spec-driven` → `references/e2e-test-task-generator.md` |

Classic version execution loop moved to `ns-coder/references/run-implementation.md`.

**Consumer action:** reinstall via `npx @nextstage-brasil/harness` or `npx skills add nextstage-brasil/skills@ns-spec-driven`. Run `harness update` / `prune-retired-skills` to remove old directories.

## Remove `nsutil-mcp` from catalog (2026-08-14)

`nsutil-mcp` was not a skills-repo deliverable — NsUtil MCP is created in the application at use time. **No retired alias.** Remove any local `skills/nsutil-mcp/` install manually; reinstall without `--preset full` if it was the only reason that skill was present.

## New preset — `frontend-prototype` (2026-08-11)

Playwright-driven reverse prototyping without full SDD:

| Skill | Role |
| ----- | ---- |
| `ns-proto-creator` | Face — capture live UI, create or evolve one `prototype/` tree (git history, not `vN/` folders) |
| `ns-proto-visual-guide` | Normative appearance MDs (rename of `descricao-normativa-visual`) |
| `/ns-harness` reverse-spec | Business reverse from code (complementary) |
| `ns-living-spec` | **Appearance** mode (no Code Review gate) |
| `ns-frontend-design` / `ns-best-practices` | Design + quality (guidelines fetch fused into best-practices) |

Install: `npx @nextstage-brasil/harness --preset frontend-prototype --yes`.

## Rename — `descricao-normativa-visual` → `ns-proto-visual-guide` (2026-08-11)

Normative visual appearance skill joins the `ns-proto-*` family. Retired in `packages/harness/templates/retired-skills.json`. Source-of-truth paths cite `prototype/` (single tree).

## New skill — `ns-delivery-schedule` (2026-08-07)

Triple productivity delivery schedule: one markdown with PERT + Monte Carlo for productivity scenarios P100 (current h/FP), P85 (50% faster), P50 (85% faster). Section 0 commercial summary + calendar delivery dates. Persists under `docs/versions/{version_san}/pm/`. Reuses `ns-project-manager` `pert_montecarlo.py`. Presets `project-manager` and `full`. Depends on `ns-harness` + `ns-project-manager`.

## New skill — `ns-commercial-budget` (2026-08-03)

Client-facing commercial budget in **product voice** (PM/client — no fields/classes). Features + Function Points + hours (COSMIC CFP only when asked); macro-activity table; risk margins. Paths `{version_san}-commercial-budget-internal.md` (delivery) and optional `{version_san}-commercial-budget-costumer.md` (client export) under `docs/versions/{version_san}/pm/`; header Sequência + Gerado em. Custo (R$) only with rates. Loads reverse-spec/brownfield when present. Presets `project-manager` and `full`. Depends on `ns-harness`.

## Commercial budget artifact rename (2026-08-05)

| Old path | New path |
| -------- | -------- |
| `commercial-budget.md` | `commercial-budget-internal.md` |
| `commercial-budget-cliente.md` | `commercial-budget-costumer.md` |

Client header reference: `{version_san}-costumer`. Regenerate or rename existing version folders; do not use `commercial-budget-full-*` variants.

## Commercial budget version-prefixed filenames (2026-09-02)

Persisted basenames must include `{version_san}-` prefix:

| Old path (under `pm/`) | New path |
| ---------------------- | -------- |
| `commercial-budget-internal.md` | `{version_san}-commercial-budget-internal.md` |
| `commercial-budget-costumer.md` | `{version_san}-commercial-budget-costumer.md` |

Example: `docs/versions/orcamento-api-v1/pm/orcamento-api-v1-commercial-budget-internal.md`. Unprefixed copies: STOP gate via `pm-persist.md` — propose rename, do not silent-write.

## Rename — `ns-mcp-gitlab-usage` → `mcp-gitlab-usage` (2026-07-27)

GitLab MCP usage skill drops the `ns-` prefix (exception to the global `ns-` catalog convention). Retired in `packages/harness/templates/retired-skills.json`.

## Rename — `ns-execution-handoff-generator` → `ns-sdd-execution-handoff-generator` (2026-07-25)

Aligned with other SDD planning workers (`ns-sdd-*`). Bridge planning → implementation unchanged; only the skill id moved. Retired in `packages/harness/templates/retired-skills.json`.

## Rename — `ns-pm-e2e-test-generator` → `ns-pm-e2e-test-task-generator` (2026-07-25)

Aligned with sibling `ns-pm-unit-test-task-generator`: the `-task-` segment clarifies the skill produces planning task markdown, not Cypress code (that's `ns-e2e-tests`). Retired in `packages/harness/templates/retired-skills.json`.

## Breaking change — preset consolidation (2026-07-25)

Presets that bundled `ns-spec-driven` for a single add-on (`gitlab`, `implementation`, `complements`) produced near-duplicate, confusing skill lists (21-23 overlapping skills each) because `--preset` only accepts one value. Renamed and merged for clarity:

| Old preset | New preset | Detail |
| ---------- | ---------- | ------ |
| `delivery` | `spec-driven` | Same skills, clearer name |
| `recommended` | *(removed)* | Was a dead alias of `delivery` |
| `gitlab` | `spec-driven-gitlab` | Name now signals it's additive on top of `spec-driven` |
| `implementation`, `complements`, `spec-driven-quality` | *(removed)* | Near-duplicates of `spec-driven`; install quality skills via `--skill` or `--preset full` |
| `project-manager`, `full`, `agents-api` | Unchanged | |
| `brownfield` | *(removed 2026-08-14)* | Use any delivery preset, then `/ns-harness prepare this repo` |

**Consumer action:** update any scripted `--preset delivery` / `--preset gitlab` / `--preset implementation` / `--preset complements` / `--preset recommended` / `--preset spec-driven-quality` calls. Use `spec-driven`, `spec-driven-gitlab`, `--skill …`, or `full`.

## Breaking change — preset flattening (2026-08-14)

| Old preset | New preset | Detail |
| ---------- | ---------- | ------ |
| `implementation` | *(removed)* | Skills merged into `spec-driven` |
| `spec-driven-gitlab` | `gitlab` | Canonical name; `spec-driven-gitlab` kept as alias |
| `spec-driven` | `spec-driven` | Now includes `code/*`, `ns-living-spec`, and `ns-spec-driven` directly (no `extends`) |
| `frontend` | `frontend` | `ns-living-spec` moved to `spec-driven` only |

**Consumer action:** replace `--preset implementation` with `--preset spec-driven`. Prefer `--preset gitlab` over `--preset spec-driven-gitlab` (alias still works).

## Breaking change — remove full-experimental preset (2026-08-14)

| Old preset | New preset | Detail |
| ---------- | ---------- | ------ |
| `full-experimental` | *(removed)* | Use `--preset agent-creator` (labs only) or `--preset full` |

**Consumer action:** replace `--preset full-experimental` with `--preset full` plus explicit `--skill` for labs if needed.

## Breaking change — merge `coder-langgraph` into `agents-api` (2026-08-14)

| Old preset | New preset | Detail |
| ---------- | ---------- | ------ |
| `coder-langgraph` | `agents-api` | Same NS coder/investigator/review/langgraph stack; `agents-api` also installs the full external set |

**Consumer action:** replace `--preset coder-langgraph` with `--preset agents-api`.

## Retired catalog skill — `ns-skill-creator` (2026-08-14)

| Old | Replacement |
| --- | ----------- |
| `ns-skill-creator` | Anthropics `skill-creator` ([anthropics/skills](https://github.com/anthropics/skills)) |

Path overrides and `harness sync` after authoring: `ns-harness` → `references/project-skill-authoring.md`.

**Consumer action:** install `skill-creator` (`npx skills add https://github.com/anthropics/skills --skill skill-creator -y`) or `npx @nextstage-brasil/harness --preset full --yes`. Run `harness update` to prune retired `ns-skill-creator` when `skill-creator` is present.

## Breaking change — merge `agent-creator` and `agents-api` into `agents` (2026-08-18)

| Old preset | New preset | Detail |
| ---------- | ---------- | ------ |
| `agent-creator` | `agents` | Same spec-driven + LangGraph labs; also installs LangChain/MCP/eval externals |
| `agents-api` | `agents` | Same externals + NS agent stack; also includes the full spec-driven set |

Aliases `agent-creator` and `agents-api` still resolve to `presets/agents.json`.

**Consumer action:** replace `--preset agent-creator` / `--preset agents-api` with `--preset agents`.

## Breaking change — domain prefix rename (2026-07)

Skills were renamed with domain prefixes (`pm-`, `code-`, `execution-`, `harness-`). Those mid-names are themselves retired in favor of the `ns-` names above; the table below is historical.

| Old name | Mid name (pre-`ns-`) |
| -------- | -------------------- |
| `clarify-requirements` | `pm-clarify-requirements` |
| `requirements-generator` | `pm-requirements-generator` |
| `analyze-consistency` | `pm-analyze-consistency` |
| `version-partitioner` | `pm-version-partitioner` |
| `task-generator` | `pm-task-generator` |
| `unit-test-task-generator` | `pm-unit-test-task-generator` |
| `e2e-test-generator` | `pm-e2e-test-generator` |
| `living-spec-consolidator` | `pm-living-spec-consolidator` |
| `create-e2e-tests` | `code-e2e-tests` |
| `create-backend-tests` | `code-backend-tests` |
| `execute-gitlab-issue` | `execution-gitlab-issue` |
| `agents-md-generator` | `harness-agents-md` |
| `architecture-rules-generator` | `harness-architecture-rules` |
| `bootstrap-brownfield` | `harness-bootstrap-brownfield` |
| `codebase-reverse-spec` | `harness-codebase-reverse-spec` |
| `frontend-design` | `code-frontend-design` |
| `docs-writer` | `code-docs-writer` |
| `best-practices` | `code-best-practices` |
