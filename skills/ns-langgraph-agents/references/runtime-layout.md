# Runtime layout — `agent-api/`

Canonical LangGraph.js production tree. Adapt folder names; keep **layer rules**.

**Greenfield:** copy `templates/agent-runtime/` via `scripts/bootstrap-agent-runtime.mjs`. Nodes are `nodes/*.node.ts`.

**Placement:** `references/placement-and-domains.md` — Placement Decision Block before new files.
**Inject:** `references/prompt-and-capability-injection.md` — compose/bind before prompt or tool changes.

## Target tree

```
agent-api/
├── config/                 # Versioned domain data (not fixtures/)
│   └── tenants/{id}/       # optional: tenant-specific config as data
├── evals/
├── postman/                # executable HTTP contract
├── skills/                 # *.md procedure files (auto-discovered)
├── src/                    # production only — no *.test.ts
│   ├── catalog/            # optional: search/summary helpers
│   ├── conversation/       # domain: turns, schemas; system-prompt.ts; prompts/; locale/; presentation/
│   │   ├── prompts/        # analyst.md, composer.md, guard.md + product persona markdown
│   │   ├── locale/         # resolveConversationLocale, Intl formatters, humanize (conversation-observed)
│   │   └── presentation/   # progress copy, charts, mermaid sanitize, display adapters
│   ├── graph/              # wiring only — no locale/copy/domain heuristics
│   │   ├── graph.ts        # StateGraph compile + getGraph
│   │   ├── factory.ts      # LangGraph Studio export
│   │   ├── guards.ts
│   │   ├── analyst/        # payload + plan-actions parsers
│   │   ├── guard/          # fail mode + input classifier
│   │   ├── composer/       # payload builders
│   │   └── nodes/*.node.ts # thin orchestrators; one file per node
│   ├── http/               # server, caller, thread-routes, turn-binding, active-turns, sse, stream-turn, hitl-resume, memory-routes, dev-chat shell + dev-chat-app/
│   ├── db/                 # client, migrate, migrations/
│   ├── llm/                # config, provider, json-output, deadline — infra only
│   ├── memory/             # checkpointer, user-memory (+ context), context-window, summarizer
│   ├── observability/      # postgres, run-context, langsmith, otel
│   ├── capability/         # types, allowlist, rate limit, fingerprint, tool-budget, tool-names
│   ├── mcp/                # client, registry, discovery, governance, adapter
│   ├── skills/             # registry, loader, to-langchain-tool (no domain heuristics)
│   ├── tools/              # local StructuredTools
│   ├── shared/
│   ├── state.ts
│   └── index.ts
├── tests/                  # mirrors src/ + setup.ts
├── scripts/                # build-dev-chat, copy-migrations
├── Dockerfile              # multi-stage node:24-slim
├── docker-compose.yml      # agent-api only
├── package.json
├── tsconfig.json
├── tsconfig.dev-chat.json
└── vitest.config.ts
```

## Layer dependencies

```
http → graph → graph/nodes → conversation | catalog | tools
conversation → llm (via dedicated turn modules, not graph imports into llm)
graph → memory (checkpointer only)
graph → observability
mcp/skills → capability governance → tools bound in agent node
```

`graph/` wires control flow. Domain prompts, locale, and presentation live under `conversation/`. Skill and MCP TypeScript modules stay generic; product/domain rules live in `config/` + conversation.

## Hard prohibitions

| Anti-pattern | Correct pattern |
| ------------ | ---------------- |
| `StateGraph` in `memory/` | Compile in `graph/graph.ts` |
| Qualify/conversation prompts in `llm/` or `src/prompts/` | `conversation/prompts/` |
| Locale / i18n / humanize under `graph/` | `conversation/locale/` |
| Presentation under `graph/` or `llm/` | `conversation/presentation/` |
| Domain regex in `src/skills/` or `src/mcp/` | `conversation/` or `config/` |
| `llm/` imports `graph/` | Nodes orchestrate |
| `fixtures/`, `qualify/`, `rag/` as orphan folders | `config/`, `conversation/`, `catalog/` |
| `src/**/*.test.ts` | `tests/**` |
| Monolithic `nodes/index.ts` with all logic | One thin `*.node.ts` per node; helpers outside |
| Large payloads in graph state | Store refs; fetch via tools/MCP when needed |
| Dead prompt copies (`* copy.md`, dual trees) | One canonical path; delete orphans |

## Naming conventions

| Concept | Location |
| ------- | -------- |
| Main graph | `graph/graph.ts` — `getGraph()`, `resetGraphForTests()` |
| Extra graphs | `graph/{flow}.graph.ts` only when multiple distinct graphs |
| LLM config | `llm/config.ts` — `resolveLlmConfig()` |
| Context trim | `memory/context-window.ts` |
| System prompt compose | Prefer helper near `conversation/prompts/` — not inside god-node |
| MCP wire adapter | `mcp/to-langchain-tool.ts` |

## Bootstrap order

1. `state.ts` + empty graph compile
2. Checkpointer + `tests/setup.ts` isolation
3. LLM provider + JSON output helper
4. Context window module (tool cap + skill-body cap)
5. Capability layer + local tools
6. MCP client + governance
7. Agent node with trim + tool loop (thin node; compose/bind helpers extracted)
8. HTTP routes + Postman + **dev-chat** when `streaming_sse` (greenfield MUST; brownfield recommend)
9. Observability migrations
10. Eval suites

## Validation

```bash
cd agent-api
npm run build
npm test
```

Pass criteria: no tests under `src/`; graph in `graph/`; prompts under `conversation/prompts/`; `npm test` uses `CHECKPOINTER=memory` and `LLM_DISABLED=true`.
