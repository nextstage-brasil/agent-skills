# Graph specification — {{PRODUCT_NAME}}

> Canonical source for LangGraph runtime. Implementation must match this document.
> When topology, state, capabilities, wire names, or `recursion_limit` change, update this file in the **same** delivery (Spec Sync Gate). Stale archive ≠ source of truth.

## Locked header

| Field | Value |
| ----- | ----- |
| `framework` | langgraph |
| `architecture` | react \| plan_execute \| react_bounded \| reflection \| supervisor \| rag_qa |
| `interaction_mode` | sync_json \| streaming_sse |
| `recursion_limit` | {{number}} |
| `decision_record` | `docs/specs/agent-architecture.md` (or `n/a` + reason if architect skipped) |
| `guard_fail_mode` | `fail-open` \| `fail-closed` — **lock here** and set `AGENT_GUARD_MODE` to the same value. The scaffold ships the classifier **off**. Template default is not doctrine. See `references/guardrail-and-adversarial.md`. Fail-closed: deny / safe `respond` when the scope classifier is unavailable or returns an invalid enum. Fail-open: proceed to agent and record the gap on `turnDecisions`. |

## Objective

{{One paragraph: what the agent does and for whom.}}

## Domain ownership

| Concern | Owns | Must not live in |
| ------- | ---- | ---------------- |
| Control flow / nodes | `src/graph/` | — |
| System prompts | `src/conversation/prompts/` | `graph/`, `llm/`, `src/prompts/` |
| Locale / humanize | `src/conversation/locale/` (`resolveConversationLocale` + Intl formatters; conversation-observed, not bootstrap SoT) | `graph/` |
| Presentation | `src/conversation/presentation/` | `graph/`, `llm/` |
| Versioned tenant / domain config | `config/tenants/{id}/` (optional) | new `src/` modules for domain rules |
| Local tools | `src/tools/` | — |
| MCP client | `src/mcp/` (generic) | hardcoded vendor/domain policy |
| Skill procedures | `skills/*.md` | — |
| Skill runtime | `src/skills/` (loader only) | domain heuristics |

## Prompt composition

Ordered layers (see `references/prompt-and-capability-injection.md`):

1. Canonical body — path: `src/conversation/prompts/{{file}}`
2. Opacity / safety fixed rules — {{yes/no}}
3. Data-plane truth — {{how connected capabilities are stated}}
4. Session context overlay — `configurable.{{field}}` (overlay ≠ replace body; not in state)
5. Scope anchors — {{helpers}}
6. Skill auto-inject — {{skill ids or none}}
7. Ephemeral runtime nudge — system section only (never fake HumanMessage)

**Compose invariant:** each LLM turn rebuilds system text as `base_invariant` (motor: gather MUST NOT emit user-facing Markdown; composer sole-writer; JSON planner `userFacingIntent` is SSE `thinking` not Markdown; tool discipline; format numbers/dates for the user's language this turn — conversation-observed locale) + `injected` (product persona/tone). Do **not** persist the composed system/persona string in graph state, checkpointer, or durable `messages`. A summary `SystemMessage` at index 0 is allowed and is **not** the full system prompt — see `references/message-content-blocks.md`. Reply locale/formatting is **not** the product `injected` string: resolve ephemeral `turnLocale` via `resolveConversationLocale` (see `references/evidence-and-fidelity.md`).

Compose helper: `{{module path}}` (outside god-node).

Motor (`base_invariant`) source: `{{path or constant}}`. Product (`injected`) source: `{{path}}` or mode resolver `{{module}}`.

Optional when modes vary per turn — mode table (`mode | injected source | output schema | precondition`); see `references/prompt-and-capability-injection.md`.

## State schema

```typescript
// AgentState fields beyond messages
{
  messages: BaseMessage[];
  // thread_id, tenant_id via configurable — not duplicated in state
  // plan_execute evidence / planner channels:
  // dataBundle?: Record<string, unknown> | null;
  // discoveryBrief?: { found: string[]; absent: string[] } | null;
  // externalError?: { code: string; message: string } | null;
  // turnDecisions?: Record<string, unknown>[];
  // turnLocale?: string | null; // ephemeral — clear each turn; conversation-observed
  // currencyHint?: string | null;
  // JSON planner / analyst hops (MUST when streaming_sse + structured executionPlan, no bindTools on that hop):
  // analysis?: { intent?: string; userFacingIntent?: string; /* domain slots */ } | null;
  // executionPlan?: { status: string; actions: unknown[] } | null;
  // analystNarration?: string[]; // optional duplicate-guard for operator lines
  // User memory (when Memory → Long = user_memories): reset by guard each turn
  // memoryOps?: unknown[];          // analyst hop 1 → memory_write
  // memoryNotices?: MemoryNotice[]; // memory_write → composer one-line ack
  // Conversation grounding (data agents with follow-ups): survive across turns
  // focusEntities?: { kind: string; id: string; label: string; turnIndex: number }[];
  // evidenceLedger?: { turnIndex: number; source: string; digest: string; callRef: string }[];
  // turnIndex?: number;
  {{custom_fields}}
}
```

### Evidence channels (when `architecture: plan_execute`)

| Channel | Writer | Composer reads |
| ------- | ------ | -------------- |
| `dataBundle` | Deterministic hydrate from tool payloads | Narrate only whitelisted numbers/facts |
| `discoveryBrief` | Discovery tools | Branch on found/absent — no hallucinated entities |
| `externalError` | MCP/auth/classified failures | Prefer over generic clarify |
| `turnDecisions` | Router/gather audit | Observability + optional user transparency |
| `userFacingIntent` (or `analysis.userFacingIntent`) | JSON planner/analyst hop | Operator language = current user message. **Not** composer Markdown — HTTP emits SSE `thinking` from this field |
| `executionPlan` | Same hop | Executor reads actions |

**Sole writer:** exactly one node (`composer`) emits user-facing Markdown / `response_streaming` via `model.stream()` ticks (not `invoke` dump). Analyst/executor may emit tool calls and **operator progress via SSE `thinking` from state** — never Markdown answers.

### Node id vs state channel

LangGraph: **node id** (`addNode`) cannot equal a **state channel** key on `AgentState`. Diagrams and the Nodes table use node ids. State schema lists channel keys.

Wrong: `addNode("analysis", …)` when `analysis` is on `AgentState`. Same for any channel key — node id must differ.

Example `plan_execute` mapping:

| Node id | Writes channel(s) | Notes |
| ------- | ----------------- | ----- |
| `guard` | `guardRoute`, `turnLocale` | Block → `respond`; else `context_manager` |
| `context_manager` | `messages`, `summary` | Compact; summary not inside messages |
| `mcp_catalog` | `mcpCatalog` | `{name, description, inputSchema?}[]` only; no-op on version match |
| `analyst` | `executionPlan`, `analysis`, `analystStatus`, `memoryOps` | No `bindTools`; JSON plan; `memoryOps` on hop 1 only |
| `memory_write` | `memoryNotices` | Deterministic; applies `memoryOps` to `user_memories`; routes like analyst |
| `executor` | `dataBundle`, `executionResults` | Tools/MCP; optional `interrupt()` if HITL locked |
| `composer` | `responseMarkdown` / `messages` | Sole user-facing writer |

## Nodes

| Node id | Type | State channels written | Tools bound |
| ------- | ---- | ------------------------ | ----------- |
| {{node}} | {{llm\|tool\|router}} | {{channels}} | |

## Edges

```mermaid
flowchart TD
  START --> {{first_node}}
  {{edges}}
```

## Conditional routing

| From | Condition | To |
| ---- | --------- | -- |
| {{node}} | {{predicate}} | {{target}} |

## Interrupts (HITL)

| Node | Trigger | Payload | Resume |
| ---- | ------- | ------- | ------ |
| {{node}} | {{tool class / policy}} | `{ kind, tool, args, intent_category, always_escalate }` | `{ decision, approver_id, approver_role, edited_args? }` — always-escalate **MUST** include approver_id + approver_role |

HITL kinds in use: {{tool_approval | disambiguation | none}}. A missing or unknown decision on an approval is a rejection. See `references/streaming-and-hitl.md`.

## Gates

| Gate | In use | On trigger |
| ---- | ------ | ---------- |
| Input guard | {{fail-open \| fail-closed}}; categories: {{closed list}} | Refusal, `completed` + `error_code` |
| Coverage | {{no_source, all_empty_or_failed, single_family, aggregate_only}} | One notice per turn, then composer states the gap |
| Analyst cap | `AGENT_MAX_ANALYST_ITERATIONS` = {{3}} | Composer |
| LLM silence / turn budget | {{45000}} ms / {{60000}} ms | Degrade / `failed` |

## Caller and personas

| Lock | Value |
| ---- | ----- |
| Caller | {{application backend with `X-Agent-Key` \| local dev only}} |
| User token for tools | {{yes: issuer, lifetime \| no}} |
| Agents on this graph | {{one persona \| application registry sends `agent { id, system_prompt }` each turn}} |
| Anchored record | {{`subject_id` meaning \| none}} |

## Memory

| Layer | Mechanism |
| ----- | --------- |
| Short | LangGraph checkpointer (`postgres` prod, `memory` tests) |
| Long | {{**none** (default) \| `user_memories` per user \| RAG}} — enable only if the same user repeats across sessions (`references/user-memory.md`) |
| Context window | trim; summarize above 80% of `CONTEXT_MAX_TOKENS`, compact to 50%, summary cap 10% — tool cap vs skill-body cap |

User memory (fill when Long = `user_memories`; else delete):

| Lock | Value |
| ---- | ----- |
| Owner | `(tenant_id, user_id)`; identity source: {{JWT sub \| gateway X-User-Id}} |
| Kinds | {{preference, glossary, feedback, profile}} — company facts stay in `product_system_prompt` |
| Write mode | `deduce_and_inform` — analyst `memoryOps` → `memory_write` → composer one-line ack; no confirmation |
| Prompt budget | `USER_MEMORY_PROMPT_MAX_CHARS` = {{4000}} |
| Retention | {{purge untouched after N months \| until user deletes}} |
| CRUD | `GET/POST /memories`, `GET/PATCH/DELETE /memories/:id`, `DELETE /memories` |

## Capabilities — bind / inject

| Primitive | Wire name | Bind? | Inject mode | Class |
| --------- | --------- | ----- | ----------- | ----- |
| {{local\|mcp\|skill}} | {{wire}} | yes/no | execute / ToolMessage / body-only / auto-inject | read/write/… |

### Local tools

| Name | Class | Purpose | Bound |
| ---- | ----- | ------- | ----- |
| {{name}} | read/write/destructive | | yes \| unbound+test |

### MCP servers

| Server id | Transport | Allow tools | Default class |
| --------- | --------- | ----------- | ------------- |
| {{id}} | http | {{list}} | read |

### Skills

| Skill id | Mode (bind XOR auto-inject) | Cap |
| -------- | --------------------------- | --- |
| {{id}} | use_skill \| auto-inject | CONTEXT_SKILL_BODY_MAX_CHARS |

**Bind parity:** every tool the tools node can dispatch appears in `bindTools`, or is listed here as intentional unbound with a test.

## HTTP routes

| Method | Path | Mode |
| ---- | ---- | ---- |
| POST | /threads | create |
| POST | /threads/:id/message | {{sync_json\|streaming_sse}} |
| POST | /threads/:id/resume | HITL |
| POST | /threads/:id/cancel | stop the running turn |
| GET / POST | /memories | user memory list / create (caller-scoped; omit when no user memory) |
| GET / PATCH / DELETE | /memories/:id | read / edit / delete |
| DELETE | /memories | purge all caller memories (LGPD) |

## Error contract

| Failure | User sees | Checkpoint |
| ------- | --------- | ---------- |
| Tool error | Model retries or asks | Preserved |
| Fatal | `failed` envelope / 500 | Preserved |

## Eval scenarios

1. {{happy path}}
2. {{tool confusion case}}
3. {{HITL interrupt case}}
4. {{bind parity / inject exclusivity case}}

## Out of scope

- {{explicit exclusions}}
