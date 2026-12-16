---
name: ns-agent-app-integration
description: "(NS) Put a LangGraph agent-api inside an application that controls the session: agent token, SSE relay, history in app DB, HITL bridge, several agents on one screen, decoupled chat UI, embedded panel, Stop. Use for \"chat with our agent in the app\", \"agent must respect user permissions\", \"embed the chat\", \"answer lost on reload\", \"Stop does not work\" — even if only the chat screen or token is named. Do NOT use for graph/tools internals (ns-langgraph-agents) or framework choice (ns-agent-architecture)."
license: Apache-2.0
metadata:
  author: nextstage-brasil
  version: "1.0"
depends:
  - ns-harness
  - ns-langgraph-agents
---

# Agent and application integration

Application owns user, session, permission, conversation. Agent-api owns reasoning for one turn. Browser talks to application only.

```mermaid
flowchart LR
  UI[Chat UI] -- session cookie --> App[Application backend]
  App -- service key + user token --> Agent[agent-api]
  Agent -- user token --> Tools[Application tool route]
  App --- DB[(Conversations)]
  Agent --- CP[(Checkpointer)]
```

Stack-neutral: any backend that streams a response, any frontend. Agent side doctrine: `../ns-langgraph-agents/references/caller-and-turn-control.md`.

## Invariants

| # | Rule |
| - | ---- |
| 1 | Browser never reaches agent-api; never sees `thread_id`, persona prompt, service key, agent token |
| 2 | Browser session token never forwarded. Application mints separate short-lived agent token per call |
| 3 | Agent acts as the logged user. Permission check lives in the application tool route, once |
| 4 | Conversation history = application DB. Checkpointer = agent working memory |
| 5 | Turn survives the browser: closed tab loses nothing |
| 6 | Once SSE headers are sent, every outcome is an SSE event |
| 7 | Every turn ends in one terminal, persisted before it is shown |
| 8 | Adding an agent persona = application data, not deploy |

## Boot (mandatory)

`../ns-harness/references/session-boot.md` — complete Session boot (blocking). Then this skill.

## Routing

| Signal | Action |
| ------ | ------ |
| No agent-api yet | `ns-langgraph-agents` bootstrap first; may draft contract here |
| Agent vs RAG vs prompt not decided | **Stop**: `ns-agent-adaptation` |
| New graph node, tool, guard, MCP | `ns-langgraph-agents` |
| Version with many features | `ns-spec-driven` owns planning; this skill = technical reference |
| Contract locked, write code | Slice by slice through `ns-coder` |
| Question or review only | Answer from Invariants + one matching reference; contract only if work follows |
| One bug (lost answer, dead Stop, repeated approval) | Matching slice reference + `references/acceptance.md`; full contract not required |

## Step 1 — Discover

Read code before asking. Record evidence path per line. No code at hand: mark line `assumed`, list it as first thing to check.

| Find | Why |
| ---- | --- |
| Session mechanism, token library, audience/scope support | Mint agent token with existing library |
| Permission middleware, module or license flag | Same gate on chat routes |
| Streaming support, worker model, session lock, proxy buffering | Relay feasibility |
| Existing tool/API layer agent can call | Tool route |
| DB conventions, tenant column, soft delete | Conversation tables |
| Frontend stack, host page, design tokens | UI surface choice |
| agent-api version: service key, ownership, cancel present? | Missing: fix there first |

## Step 2 — Lock contract

Write `docs/specs/agent-app-integration.md` from `templates/integration-contract.md`. Language: human's first message. Ask only what code cannot answer, one question per turn, with recommendation.

| Decision | Default |
| -------- | ------- |
| Surfaces | Standalone page; embed panel only if users work inside a host record |
| Agents | Registry table even with one agent |
| Anchored record | Off; on when conversation is about one business record |
| Client disconnect | Turn continues; UI polls on return |
| Concurrency | 1 turn per conversation, 2 per user |
| HITL kinds | From `graph-spec.md` |
| Audit | Events with ids; never question or answer text |

Existing integration: fill contract with what **is**; list gaps against Invariants; fix in slice order.

## Step 3 — Build in slices

Order matters: each slice testable alone. Read reference before slice.

| # | Slice | Reference | Done when |
| - | ----- | --------- | --------- |
| 1 | Service key, agent token, tool route | `references/identity-and-session.md` | Agent token works only on tool route; session token never leaves |
| 2 | Conversation tables, agent registry | `references/conversation-model.md` | History readable without agent-api |
| 3 | Turn relay, Stop, reconnect | `references/turn-relay.md` | Kill agent mid-turn: user sees failure, conversation usable |
| 4 | HITL bridge | `references/hitl-bridge.md` | Reload with pending question still answers it |
| 5 | Chat UI, status, response layout | `references/frontend-surfaces.md`, `references/chat-ui-states.md` | All states in table render |
| 6 | Several agents on one screen | `references/multi-agent-workspace.md` | New persona live without deploy |
| 7 | Embedded panel | `references/frontend-surfaces.md` | Host switches record: panel follows |
| 8 | Audit, limits, health | `references/conversation-model.md`, `references/turn-relay.md` | Audit failure does not break turn |

Skip 6–7 when contract excludes them. Registry table stays.

Reference code (port, keep tests): `templates/reference-code/`.

| File | Use |
| ---- | --- |
| `run-turn.ts` | Service around a turn: checks, lock, question saved, agent call, release on failure |
| `relay-turn.ts` | Frame relay, idle timeout, synthesized failure, persist-before-show |
| `turn-state.ts` | Pure UI turn state, drops events of other conversations |
| `embed-bridge.ts` | One guarded `postMessage` door, both directions |

Backend in another language: port algorithm **and** test cases.

## Step 4 — Verify

1. Run `references/acceptance.md`; each line automated or stated as manual with result.
2. Real browser: send, Stop, reload mid-turn, HITL, second tab, logout mid-turn.
3. `ns-reviewer` with `references/anti-patterns.md`.

## Handoff to ns-coder

```markdown
## Integration task
- Contract: docs/specs/agent-app-integration.md
- Slice: [n, name]
- References: [paths]
- Must keep: invariants [n, …]
- Acceptance: lines [n, …] of acceptance.md automated
```

## Stop conditions

| Condition | Action |
| --------- | ------ |
| agent-api has no service key or owner check | Stop; `ns-langgraph-agents` `caller-and-turn-control.md` first |
| Request to let browser call agent-api "for speed" | Refuse; relay adds no buffering when done right |
| Request to reuse browser token in agent | Refuse; mint agent token |
| Platform cannot stream | Say so; poll variant: turn runs in worker, UI polls conversation |
| Contract contradicts `graph-spec.md` | Fix both in same delivery |

## Related skills

| Skill | Owns |
| ----- | ---- |
| `ns-langgraph-agents` | Graph, agent-api, envelope, guard, HITL inside graph |
| `ns-agent-architecture` | Real second agent vs persona; approval policy |
| `ns-agent-platform` | Where it runs, tenant isolation |
| `ns-spec-driven` | `intelligent_saas` conversation hop, feature planning |
| `ns-frontend-design` | Visual language |
| `ns-mcp-shield` | Hardening tool server |
