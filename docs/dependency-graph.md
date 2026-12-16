# Skill dependency graph (post Phase 1.5 + Phase 2)

Skill IDs match directory names. Install paths: `skills/<name>/` — see `skills/_meta/MIGRATION.md`.

## Core execution (no SDD face required)

```
ns-harness
├── ns-coder ──┬── ns-investigator
│              ├── ns-bug-report-diagnosis
│              ├── ns-frontend-design
│              ├── ns-best-practices
│              ├── ns-backend-tests
│              ├── ns-e2e-tests
│              ├── ns-docs-writer
│              ├── ns-reviewer
│              ├── ns-judge
│              ├── ns-autonomous
│              └── ns-living-spec
├── ns-autonomous ── ns-reviewer, ns-judge
├── ns-reviewer
├── ns-judge
└── ns-investigator
```

## SDD face (optional delivery orchestrator)

```
ns-spec-driven
├── ns-harness
├── ns-coder
├── ns-autonomous
├── ns-reviewer
├── ns-judge
└── ns-living-spec
```

Internal SDD phases (clarify, requirements, consistency, partition, tasks, handoff, orchestrator) live in `ns-spec-driven/references/` — not separate catalog skills.

## Brownfield / docs chain

Folded into `ns-harness` references: `prepare.md`, `architecture-rules-generator.md`, `bootstrap-brownfield.md`, `codebase-reverse-spec.md`, `agents-md.md`. Invoke `/ns-harness prepare this repo` (or a single worker prompt).

## GitLab

```
ns-gitlab-board-sync ── (runtime) mcp-gitlab-usage [MCP-provisioned]
ns-execution-gitlab-issue ──┬── ns-harness
                              ├── ns-reviewer
                              ├── ns-judge
                              ├── ns-autonomous
                              └── ns-coder
ns-requirements-enricher ── ns-harness
```

## QA homologation

```
ns-qa-homologation ──┬── ns-harness
                     ├── ns-e2e-tests
                     ├── ns-judge
                     ├── ns-reviewer
                     └── (runtime) mcp-gitlab-usage [MCP-provisioned]
```

Preset `qa` = `ns-qa-homologation` + `ns-gitlab-board-sync` (template of `gitlab-sync-config.md`, source of status labels). No development cycle. Python 3.9+ required.

`mcp-gitlab-usage` is not a catalog skill; GitLab MCP writes it on first use.

## Frontend prototype

```
ns-proto-creator ──┬── ns-harness
                   ├── ns-frontend-design
                   ├── ns-best-practices
                   ├── ns-living-spec
                   └── ns-proto-visual-guide
ns-proto-visual-guide ──┬── ns-harness
                        └── ns-living-spec
```

## Business (standalone preset)

```
ns-project-manager ── ns-harness
```

Nested (not catalog skills): `references/ns-commercial-budget`, `references/ns-delivery-schedule`.

## Labs (agent pipeline)

```
ns-agent-adaptation ── ns-harness
ns-agent-architecture ── ns-harness, ns-langgraph-agents
ns-agent-platform ── ns-harness, ns-agent-architecture
ns-langgraph-agents ── ns-harness
ns-agent-app-integration ── ns-harness, ns-langgraph-agents
```

Stage 1 adaptation, Stage 2 architecture ADR, Stage 3 LangGraph runtime, Stage 4 platform, Stage 5 application integration. Not interchangeable. Architecture does not depend on platform (cycle).

## Manual peer install (until skills#861)

When `depends` is not resolved by the Skills CLI, install peers explicitly:

```bash
npx skills add nextstage-brasil/agent-skills --skill ns-spec-driven --full-depth -y
npx skills add nextstage-brasil/agent-skills --skill ns-coder --full-depth -y
```

Harness `init` warns when declared `depends` peers are missing.
