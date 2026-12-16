# Anti-patterns

Review before done. Diff touches `agent-api`: Placement, Prompt inject, Bind parity, Spec drift, Wire names = Critical if violated.

## Placement

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| Locale / i18n / humanize under `graph/` | Graph becomes a junk drawer; breaks config/conversation data model | `src/conversation/locale/` |
| Presentation (charts, mermaid) under `graph/` or `llm/` | Mixes display with control flow / infra | `src/conversation/presentation/` |
| Domain prompts under `llm/` or top-level `src/prompts/` | Dual trees; orphan copies | `src/conversation/prompts/` |
| Domain heuristics in `src/skills/` or vendor policy in `src/mcp/` | Runtime TS hardcodes product rules | `conversation/` or `config/` |
| Code refs `config/*` missing on disk (or unused config dirs) | Drift and silent fallbacks | Create or delete in same change |
| New top-level folder outside layout matrix | Permanent layout debt | `references/placement-and-domains.md` |

## Prompt inject

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| God-node owns full system-prompt compose | Unreviewable; duplicates doctrine | `composeSystemPrompt` + thin `*.node.ts` |
| Session overlay replaces canonical body | Loses versioned role/behavior | Overlay appends via `configurable`; body stays in prompts/ |
| Composed system/persona prompt (`base_invariant + injected`) in checkpointer or durable `messages` | Leak + sticky persona in history | Rebuild per LLM invoke; state holds conversation only |
| Secrets / system prompt text in graph state | Leak via checkpoint/logs | `configurable` + files; compose at invoke |
| Motor rules only inside product persona file | Gather Markdown / dual-writer slips | Keep gather-no-Markdown + composer sole-writer in `base_invariant` |
| Nudge as fake `HumanMessage` | Pollutes history and trim | System prompt `Runtime directive` section |
| Skill auto-inject + `use_skill` same id | Double doctrine / inconsistent trunc | Choose one mode per id |
| Tool/MCP char cap applied to skill body | Doctrine silently cut | `CONTEXT_SKILL_BODY_MAX_CHARS` |
| Gather prompt includes deliver/formatting skill | Premature user-facing Markdown | Split gather vs deliver — `prompt-and-capability-injection.md` |

## Topology and evidence (MCP tool-heavy)

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| Open ReAct as **only** analytical path over open MCP catalog without a spec lock | Token blow-up / ungoverned tools | Suggest `plan_execute` or lock another architecture in `graph-spec.md` — `architectures.md` |
| Dedicated **LLM** `intent_classify` hop | Extra LLM; skips executor on fake chitchat | Analyst JSON + `routeAfterAnalyst`. Deterministic Gateway routing (rule / cheap non-LLM classifier / embedding) from ADR categories is **allowed** — not this row |
| Gather emits final user-facing answer | SSE flicker; polluted history | Composer sole-writer |
| JSON planner hop without `userFacingIntent` on state | Operator sees only generic “model started” or silence | Persist + emit `thinking` at next hop entry — `planner-contract.md` |
| `userFacingIntent` on `response_streaming` or in `messages` as the answer | Dual-writer; looks like the reply | SSE `thinking` only |
| Hop 0 `thinking` from LLM before first plan exists | Hallucinated progress | Generic copy from `conversation/presentation/` |
| Copy `intent` (English machine line) into `userFacingIntent` | Wrong language / restates the ask | New evidence-gap line in operator-message language |
| `userFacingIntent` not in the user’s input language | Operator sees English (or default locale) while they wrote another language | Match last `HumanMessage`; prompt MUST require it |
| Discovery-only tool calls counted as "has evidence" | False progress; duplicate-skip breaks | Analytical evidence channels — `evidence-and-fidelity.md` |
| Silent `break` on LLM failure in gather | User sees empty or stale reply | Set `errorCode` on state; route to composer or `failed` |
| Generic clarify when `externalError` already in state | Credential/MCP failure reads as "send me data" | Branch composer on `externalError` channel |
| Greenfield agent-api without `/dev-chat` | No human train loop for MCP/SSE | `GET /dev-chat` + `DEV_CHAT_ENABLED` |
| Unstyled / bare DOM `/dev-chat` | Fail greenfield UX gate | pico + IBM Plex shell + React bench |
| Progress rendered as chat bubbles | Stacks status rows; looks like answers | One status slot overwritten in place |
| `completed` used for a paused HITL turn | Client cannot resume | Terminal `interrupted` + `interrupt` payload |
| Numeric `null` from tools treated as `0` | Invented totals | Hydrate evidence bundle in code — `evidence-and-fidelity.md` |
| Bootstrap / `.env` / `configurable.locale` as primary locale SoT | Ignores turn language; sticky wrong format | Conversation-observed `turnLocale` — `evidence-and-fidelity.md` |
| Persist locale as eternal thread truth in checkpointer | PT→EN mid-thread keeps old separators | Ephemeral `turnLocale` per turn; clear in guard |
| Composer invents number/date format without Intl | Separator / fidelity bugs | `formatUserFacing(turnLocale)` in `conversation/locale/` |

## Product topology (`intelligent_saas`)

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| Browser direct to agent-api | Bypasses auth, audit, conversation SoT | Application relay — `intelligent-saas.md` Conversation hop |
| Conversation persisted only in checkpointer | No product history, resume, or compliance | Application PG owns conversation; checkpointer = turn state |
| `thread_id` generated on client | Session hijack, orphan threads | Application creates and maps `thread_id` to application session |
| `/dev-chat` exposed as product chat | Training UI in production surface | Product chat via Application; `/dev-chat` local training only |
| Agent env or DNS in frontend bundle | Leaks internal topology | Frontend calls Application only; runtime stays internal |

Application side (token, relay, embed, UI): `ns-agent-app-integration` `references/anti-patterns.md`.

## Caller and turn control

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| `X-User-Id` trusted without service key | Any caller impersonates any user | `X-Agent-Key` + refuse start in production — `caller-and-turn-control.md` |
| Thread id accepted without owner check | One user reads or steers another's thread | Owner check, `404` |
| User token in state or `configurable` | Lands in checkpoint, traces | `RunCtx.userToken` |
| Disconnect listener on request object | Never fires after body read; Stop does nothing | Listen `close` on response |
| Catch falls back after abort | Stopped turn keeps spending | `rethrowIfTurnAborted` first |
| Missing HITL decision treated as approval | Write runs without consent | Default `rejected` |
| Side effect before `interrupt()` in same node | Runs twice on resume | Ask first — `conversation-grounding.md` |
| Raw exception text on `failed` | Leaks hosts, queries, secrets | Safe copy + code |

## Grounding

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| First search hit taken as the record | Answers about wrong entity | Disambiguation interrupt |
| "Does not exist" after one empty call | False absence | Coverage gates; name source consulted |
| Planner controls page number | Partial list presented as whole | Pagination in code + completeness |
| MCP instructions pasted into motor rules | Remote server steers agent | Tagged data block |
| Raw payload kept across turns | State bloat, stale facts | Ledger digest + call ref |

## Bind parity

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| Tools node can run tool; missing from `bindTools` | Model never calls it | Bind or document unbound + test |
| Bind full remote MCP catalog | Token and safety blow-up | Allowlist at discovery |
| Trust server "read-only" flag | Writes slip through | Local classification |
| Colons in **new** wire tool names | Provider rejection | `mcp__server__tool` / `use_skill__id` |

## Spec drift

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| Live graph differs from `graph-spec.md` (edges, recursion_limit, wires, `guard_fail_mode`) | Spec becomes a lie | Spec Sync Gate — update spec in same delivery |
| Scaffold guard (`AGENT_GUARD_MODE=off`) shipped as production lock | Template default ≠ doctrine | Lock `guard_fail_mode` in `graph-spec.md`; cite `guardrail-and-adversarial.md` |
| "Fix code to match archive" when archive is stale | Reverts intentional runtime | Sync spec to intended graph; then implement |

## Composer / SSE stream

| Anti-pattern | Why it hurts | Fix |
| ------------ | ------------ | --- |
| `model.invoke` on composer reply hop | Full reply only at end; no ticks | `streamJsonSchema` + `model.stream()` — `streaming-and-hitl.md` |
| One `response_streaming` on `respond` with full text | Client sees dump at terminal | Emit ticks from composer stream chunks; `completed` repeats final |
| Buffered SSE (no `X-Accel-Buffering` / `setNoDelay` / `flush`) | Proxy holds body; whole turn at `end` | Flush headers + flush after each write |
| Delayed client paint / debounce / `setTimeout` hide Markdown | Hides real ticks | `flushSync` (or equiv) per `response_streaming` before next SSE read |
| Client typewriter to fake server stream | Lies about latency; masks broken server stream | Paint cumulative `message` as received |

## Extended anti-patterns

For Dead prompt copies, State/memory, Reliability, Graph structure, MCP/tools, LLM, Ops, Process, Agent without rules: read `references/anti-patterns-extended.md`.
