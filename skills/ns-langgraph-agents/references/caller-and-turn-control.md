# Caller identity and turn control

agent-api side of the hop. Application side (token mint, relay, history, UI): `ns-agent-app-integration`.

Template: `src/http/caller.ts`, `turn-binding.ts`, `active-turns.ts`, `thread-routes.ts`.

## Two credentials

| Credential | Header | Proves | Lives in |
| ---------- | ------ | ------ | -------- |
| Service key | `X-Agent-Key` | Caller = application backend | env, both sides |
| User token | `Authorization: Bearer` | This user, for tool calls | `RunCtx.userToken` only |

| Rule | Why |
| ---- | --- |
| Key compare in constant time | Timing leak |
| `NODE_ENV=production` without `AGENT_SERVICE_KEY` = refuse to start | Open runtime lets anyone claim any user |
| Valid key still needs `X-Tenant-Id` + `X-User-Id` | Missing identity = `400`, never a default tenant |
| User token **FORBIDDEN** in state, `configurable`, checkpointer, logs, traces | Callbacks and tracers see `configurable` |
| Tools call the application with the user token | Access control stays in one place: the application |
| Inbound service key ≠ key agent uses to reach tool servers | One leak must not open both directions |
| Guard or first tool gets token rejected | Normal answer + `error_code`; no retry loop |

## Thread ownership

`threads` row = `(tenant_id, user_id, agent_id, subject_id)`. Written once on `POST /threads`. Id = UUID made by agent-api.

| Check | Fail | Code |
| ----- | ---- | ---- |
| Thread exists and owner = caller | `404` (not `403`: no existence leak) | `AGENT-THREAD-NOT-FOUND` |
| `agent.id` + `subject_id` = thread binding | `409` | `AGENT-THREAD-BINDING-MISMATCH` |
| No running turn on thread | `409` | `AGENT-TURN-IN-PROGRESS` |

Omitted agent or subject on bound thread = mismatch. Silent omission runs wrong persona.

Unknown id never creates a thread. `POST /threads` never runs the graph.

## Many personas, one graph

| Item | Rule |
| ---- | ---- |
| Persona | `agent.system_prompt` in body, every turn; `configurable.product_system_prompt`; appended by `composeSystemPrompt` |
| Persona power | Tone, focus, vocabulary. **MUST NOT** add tools, waive HITL, change limits |
| Anchored record | `subject_id`; payload section "Anchored record"; planner uses id, no search |
| Anchored record access | Tool still checks permission with user token |
| New persona | Application row, not deploy |
| Different tools, graph or data boundary | Real second agent: `ns-agent-architecture` |

## Cancel

`POST /threads/:id/cancel` returns `{ cancelled }`, idempotent. Same identity contract as every route.

Turn aborts on: cancel, client disconnect, `TURN_LATENCY_BUDGET_MS`. One signal: `RunCtx.turnSignal`. Pass to every LLM, tool and MCP call.

| Trap | Rule |
| ---- | ---- |
| Listen `close` on the request | Fires when body is read. Listen on the **response** |
| Catch that degrades to fallback | `rethrowIfTurnAborted(err)` first line; else Stop triggers another LLM call |
| Cancel registry in process memory, 2+ replicas | Route by thread id, or shared store |

## Deadlines

| Env | Default | Measures | On expiry |
| --- | ------- | -------- | --------- |
| `LLM_SILENCE_TIMEOUT_MS` | 45000 | One LLM call without new text | `LlmDeadlineError`; node degrades |
| `TURN_LATENCY_BUDGET_MS` | 60000 | Whole turn | `failed` + `AGENT-LATENCY-BUDGET` |

Silence deadline **MUST** be shorter than turn budget and than relay idle timeout: agent explains failure before the relay gives up. Empty keep-alive chunks do not restart it. Reasoning models with long silent thinking: raise both, same order.

## Failure text

`failed` carries safe copy + stable `AGENT-*` code. Raw error text: server log only. Provider and driver codes map to `AGENT-INTERNAL`.

`completed` may carry `error_code` (guard refusal, LLM fallback) and `guard { category, reason }` for application audit.

## Tests

- Wrong key, missing identity, other user, other tenant
- Second turn while first runs; cancel ends first
- Client disconnect aborts graph and frees thread
- Thrown secret text absent from SSE
