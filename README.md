# NextStage Skills

Agent-agnostic skills for the [open skills ecosystem](https://skills.sh/), maintained by NextStage Brasil. These workflows guide coding agents through spec-driven development, GitLab integration, code quality, testing, and brownfield onboarding.

Skills are decoupled from any single harness: they use **session boot** (`AGENTS.md` at the project root, then `.nextstage-harness/rules/`). Install skills with the Skills CLI or `npx @nextstage-brasil/harness`.

## Structure

```
skills/
├── _meta/           # Migration notes
└── <skill-id>/      # Flat catalog — one directory per skill (SKILL.md + references/, evals/)
```

Examples: `ns-harness`, `ns-spec-driven`, `ns-coder`, `ns-reviewer`, `ns-project-manager`. Nested PM workers (`ns-commercial-budget`, `ns-delivery-schedule`) live under `ns-project-manager/references/ns-*/workflow.md`. `ns-requirements-enricher` is a catalog skill. GitLab MCP tool contracts (`mcp-gitlab-usage`) are provisioned by the GitLab MCP server on first use — not a harness catalog skill.

Skills are invoked via the Skills menu / slash (e.g. `/ns-coder`, `/ns-reviewer`, `/ns-judge`).

## Skill catalog

| Skill                                | Purpose                                                                                                                                       |
| ------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------- |
| `ns-harness`                         | Session boot, artifact layout, AND brownfield prepare (architecture-rules, brownfield map, reverse spec, AGENTS.md) |
| `ns-spec-driven`                     | Delivery face — clarify → spec → tasks (incl. unit/e2e test tasks in `references/`) → implement → close |
| `ns-living-spec`    | Merge delivered versions into `docs/specs/` living docs                                                                                       |
| `ns-gitlab-board-sync`               | Sync existing issues (labels, milestone, time)                                                                                                |
| `ns-gitlab-ci-generator`             | Bootstrap `.gitlab-ci.yml` for SaaS monorepos                                                                                                 |
| `ns-execution-gitlab-issue`          | End-to-end GitLab issue execution — GitLab state owner, delegates coding to `ns-autonomous`                                              |
| `ns-requirements-enricher`           | Codebase-grounded implementation brief for one GitLab issue or pasted scope; scarce blocking questions; preview then internal comment. Not SDD Specify/Clarify, not PM OKR intake. |
| `ns-coder`                      | Ad-hoc implementation without full SDD cycle                                                                                                  |
| `ns-autonomous`                 | Harness-aware autonomous execution engine — planning-depth self-decision, doubt resolution, multi-agent dispatch (issue engine or standalone) |
| `ns-reviewer`                   | SOLID/security/maintainability code gate (`Approved` = 10). Delivery proof is `ns-judge` after Approved |
| `ns-judge`                      | Delivery proof vs ACs / ledger / ui-contract after `Code Review: Approved` (`Approved` = 10) |
| `ns-investigator`               | Root-cause analysis and minimal fixes                                                                                                         |
| `ns-bug-report-diagnosis`       | Product bug-report diagnosis (screen story) — chat only, no patch here; then continues to `ns-execution-gitlab-issue` or `ns-coder` unless diagnose-only |
| `ns-e2e-tests`                  | Implement/refactor Cypress specs (execution phase)                                                                                            |
| `ns-qa-homologation`            | Acceptance homologation (QA) of a delivered GitLab issue — QA profile, intake, AC-n, impact, risk-ordered plan, execution + evidence, verdict, homologation score, approved publication, E2E automation MR (L3, never merged). Explicit invocation only (keyword + issue URL, or `/ns-qa-homologation`); optional `qa-agent` bridge. Python 3.9+ required (warned on every install path) |
| `ns-backend-tests`              | Implement/refactor PHPUnit tests in Docker (execution phase)                                                                                  |
| `ns-frontend-design`            | Distinctive production UI; anti–generic AI aesthetics (code complement — installed with `spec-driven` via `ns-coder`)                         |
| `ns-docs-writer`                | README and `docs/` guides for humans (code complement)                                                                                          |
| `ns-best-practices`             | Security headers, compatibility, modernization, and Web Interface Guidelines UI pass (code complement)                                          |
| `ns-proto-creator`                   | Playwright reverse prototyping face — create/evolve single `prototype/` tree (optional; `--preset frontend-prototype`)                        |
| `ns-proto-visual-guide`              | Normative visual appearance guides (`*-visual.md`) for implementation handoff (optional)                                                      |
| `ns-project-manager`                 | PM face — gated pipeline; commercial budget and delivery schedule in `references/ns-*/workflow.md` |
| `ns-agent-adaptation`               | Stage 1 — decide if an agent is justified (Prompt/RAG/Agent/Fine-Tune). May say no. `docs/specs/agent-design.md` |
| `ns-agent-architecture`             | Stage 2 — lock framework, topology, orchestration pattern. `docs/specs/agent-architecture.md` |
| `ns-langgraph-agents`                | Stage 3 — LangGraph.js runtime (`agent-api` scaffold, MCP, HITL, evals) |
| `ns-agent-platform`                  | Stage 4 — compute topology, tenant/platform, LLM-gateway-as-product. `docs/specs/agent-platform.md` |
| `ns-agent-app-integration`           | Stage 5 — put the agent inside an application that controls the session: agent token, SSE relay, history, HITL bridge, several agents on one screen, chat UI and embedded panel. `docs/specs/agent-app-integration.md` |
| `ns-postgres-rag`                    | PostgreSQL retrieval doctrine — pgvector, hybrid FTS, GraphRAG. Included in `agents` / `full`. Example: `npx skills add nextstage-brasil/agent-skills@ns-postgres-rag --full-depth -y` |
| `ns-graphrag`                        | GraphRAG **process** — ontology, extract, evidence/mentions, six answer shapes, cited routing. Depends on `ns-postgres-rag`. Included in `agents` / `full`. Example: `npx skills add nextstage-brasil/agent-skills@ns-graphrag --full-depth -y` |
| `ns-mcp-shield`                      | Secure MCP server design/review (OWASP GenAI guide) — tools, OAuth/OIDC, isolation, minimum bar. Opt-in: `npx skills add nextstage-brasil/agent-skills@ns-mcp-shield --full-depth -y` |

### Agent pipeline (install order)

Run in this order. They are stages, not alternatives.

| Stage | Skill | Answers | Writes |
| ----- | ----- | ------- | ------ |
| 1 | `ns-agent-adaptation` | Does this need an agent? | `docs/specs/agent-design.md` |
| 2 | `ns-agent-architecture` | Which framework, topology, orchestration pattern? | `docs/specs/agent-architecture.md` |
| 3 | `ns-langgraph-agents` | How does the LangGraph runtime ship? | `graph-spec.md` + `agent-api` |
| 4 | `ns-agent-platform` | Where does each block run? Tenant/platform + LLM gateway product | `docs/specs/agent-platform.md` |
| 5 | `ns-agent-app-integration` | How does the application host it: session, permission, history, chat UI? | `docs/specs/agent-app-integration.md` |

Former names: `ns-agent-engineering` becomes `ns-agent-adaptation`; `ns-multi-agent-architect` becomes `ns-agent-architecture` (`retired-skills.json`).

Project-local skill authoring: see `ns-harness` → `references/project-skill-authoring.md`. The harness never installs third-party skills; `harness update` removes the ones older versions installed, and `harness init` only lists them for human review.

Migration notes: [`MIGRATION.md`](MIGRATION.md) (summary) and [`skills/_meta/MIGRATION.md`](skills/_meta/MIGRATION.md) (full history).

## Installation

### Quick start (recommended)

```bash
npx @nextstage-brasil/harness
```

Interactive wizard: picks a preset, resolves skill dependencies, runs `npx skills add`, and optionally scaffolds `AGENTS.md` plus `docs/` layout.

Non-interactive: `npx @nextstage-brasil/harness --preset spec-driven --yes`

See `packages/harness/README.md` for all flags. Install and migration details: `packages/harness/docs/README_INSTALLER.md`.

## Presets

`npx @nextstage-brasil/harness --preset <name> --yes`

| Preset | What it does |
| ------ | ------------ |
| `spec-driven` | SDD face + coder, reviewer, investigator, bug-report diagnosis, autonomous, living-spec — and code complements (frontend-design, docs-writer, best-practices, backend/e2e tests) via `ns-coder` `depends`. |
| `gitlab` | Extends `spec-driven`. Adds GitLab issue execution, board sync, CI generator, requirements enricher. (`mcp-gitlab-usage` comes from GitLab MCP on first use.) Alias: `spec-driven-gitlab`. |
| `qa` | Acceptance homologation of delivered GitLab issues, without the development cycle: `ns-qa-homologation` + `ns-gitlab-board-sync` (status label config) + their dependencies. Python 3.9+ required. Add to a project that already has another preset by running both. |
| `project-manager` | PM face (`ns-project-manager` + `ns-requirements-enricher`). No SDD or code workers. |
| `frontend` | UI design, reverse prototyping, visual appearance guides. Alias: `frontend-prototype`. |
| `agents` | Extends `spec-driven`. Adds the agent pipeline (Stage 1 `ns-agent-adaptation`, Stage 2 `ns-agent-architecture`, Stage 3 `ns-langgraph-agents`, Stage 4 `ns-agent-platform`, Stage 5 `ns-agent-app-integration`) + `ns-postgres-rag` + `ns-graphrag`. Aliases: `agent-creator`, `agents-api`. |
| `full` | Bundled NS presets: `gitlab` + `qa` + `frontend` + `project-manager` + `agents` (plus leftover skills those presets already list). Includes `ns-postgres-rag` and `ns-graphrag` via `agents`. |

Aliases: `frontend-prototype` → `frontend`, `spec-driven-gitlab` → `gitlab`, `agent-creator` / `agents-api` → `agents`.

There is **no** selective install of individual SDD phases — use `/ns-spec-driven` (internal phases live in `references/`).

List: `npx @nextstage-brasil/harness list --presets`

### Manual install

Install via the [Skills CLI](https://skills.sh/) (`npx skills`). Skills live under `skills/` — use `--full-depth`.

### Dependency resolution

Consumer skills declare `depends` in frontmatter. Once the CLI supports it ([vercel-labs/skills#861](https://github.com/vercel-labs/skills/pull/861)), installing one skill pulls its dependencies automatically:

```bash
npx skills add nextstage-brasil/agent-skills@ns-execution-gitlab-issue --full-depth -y
# resolves: ns-harness → ns-reviewer → ns-execution-gitlab-issue
```

**Interim (until PR #861 merges):** `depends` is ignored by `skills@1.5.14`. Install peers manually:

```bash
npx skills add nextstage-brasil/agent-skills --full-depth -y \
  --skill ns-harness --skill ns-reviewer --skill ns-execution-gitlab-issue
```

**Single skill (project):**

```bash
npx skills add nextstage-brasil/agent-skills@ns-harness --full-depth -y
npx skills add nextstage-brasil/agent-skills@ns-spec-driven --full-depth -y
```

**Global:**

```bash
npx skills add nextstage-brasil/agent-skills@ns-coder --full-depth -g -y
```

**All skills:**

```bash
npx skills add nextstage-brasil/agent-skills --full-depth --all -y
```

Browse: `npx skills add nextstage-brasil/agent-skills --list --full-depth`

## Harness discovery

| Layer                  | Location                                                                    |
| ---------------------- | --------------------------------------------------------------------------- |
| **Skills (this repo)** | Portable instructions — `npx @nextstage-brasil/harness` or `npx skills add` |
| **Project rules**      | `AGENTS.md` at repo root; canonical rules in `.nextstage-harness/rules/`    |
| **Generated adapters** | `.cursor/rules/*.mdc`, `.claude/rules/*.md`, `.agents/rules/*.md` (via `harness sync`) |
| **Installed skills**   | `.agents/skills/` (Cursor, Antigravity); `.claude/skills/` symlink for Claude Code       |
| **SDD artifacts**      | `docs/context/`, `docs/specs/`, `docs/versions/{version_san}/sdd/` (project root) |

Install and migration guide: `packages/harness/docs/README_INSTALLER.md`.

Typical delivery: `/ns-spec-driven` (auto-sizes, internal phases in `references/`, resume from disk). After tasks: **Gate 4** and `delivery-units.md` are **opt-in** (GitLab publish or parallel dispatch); default local path goes straight to handoff and classic Execute. Manual brownfield first: `/ns-harness prepare this repo`. Implementation: `ns-coder` / `ns-execution-gitlab-issue` / `ns-autonomous` → `ns-reviewer` → `ns-judge` → `ns-living-spec`. Code complements (`ns-frontend-design`, `ns-best-practices`, `ns-docs-writer`) install with `--preset spec-driven` and delegate from `ns-coder` / `ns-spec-driven` when relevant.

## Contributing

1. Obey `AGENTS.md` and follow `skill-creator` (`~/.agents/skills/skill-creator/SKILL.md`).
2. Create `skills/<skill-name>/SKILL.md` with pushy `description` frontmatter.
3. Add `references/`, `scripts/`, and `evals/evals.json` when they add value.
4. English only for all artifacts.

## License

[Apache License 2.0](LICENSE)
