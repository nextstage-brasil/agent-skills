# Agent and application integration — {{PRODUCT_NAME}}

> Locked contract between the application and agent-api. Code must match this file; change both in the same delivery.
> Graph, tools and state: `graph-spec.md`. This file covers the hop, the session, the conversation and the chat UI.

| Field | Value |
| ----- | ----- |
| Status | draft \| locked |
| `graph-spec.md` | {{path}} |
| agent-api version | {{version or commit}} |
| Application stack | {{backend, streaming support, worker model}} |

## Evidence

`Source` is a file path, or `assumed` until someone checks it.

| Finding | Value | Source |
| ------- | ----- | ------ |
| Session mechanism | {{cookie / JWT / …}} | `{{path}}` |
| Token library, audience support | {{…}} | `{{path}}` |
| Permission check for screens and API | {{…}} | `{{path}}` |
| Streaming: proxy chain, buffering, session lock | {{…}} | `{{path}}` |
| Frontend host and build | {{…}} | `{{path}}` |

## Identity

| Credential | Issuer | Accepted on | Lifetime |
| ---------- | ------ | ----------- | -------- |
| Session token | {{application login}} | Every route except the tool route | {{…}} |
| Service key | Server config | agent-api | Until rotated |
| Agent token (`aud: agent`) | {{issuer code path}} | {{tool route}}, {{session check route}} | {{15 min}} |
| Tool server key | Server config | {{tool server}} | Until rotated |

Permissions required to chat: {{list}}. License or module flag: {{flag or none}}.

## Routes

### Browser to application

| Method | Path | Purpose | Errors |
| ------ | ---- | ------- | ------ |
| GET | {{/agents}} | Available agents | |
| GET | {{/conversations}} | List and filters | |
| GET | {{/conversations/:id}} | Messages, `turn_running`, `read_only_reason` | 404 |
| POST | {{/conversations/messages}} | Send; creates the conversation on the first message; SSE | 401 403 404 409 422 429 503 |
| POST | {{/conversations/:id/resume}} | `{ choice }` or `{ answer }`; SSE | 404 409 422 |
| POST | {{/conversations/:id/cancel}} | Stop | 404 |

### Application to agent-api

| Method | Path | Body |
| ------ | ---- | ---- |
| POST | `/threads` | `{ agent: { id }, subject_id? }` |
| POST | `/threads/:id/message` | `{ message, agent: { id, system_prompt }, subject_id? }` |
| POST | `/threads/:id/resume` | `{ decision }` or `{ answer }`, plus the same agent and subject |
| POST | `/threads/:id/cancel` | `{}` |

Headers on every call: `X-Agent-Key`, `X-Tenant-Id`, `X-User-Id`, `Authorization: Bearer {agent token}`.

## Conversation

| Item | Value |
| ---- | ----- |
| Tables | {{agents, suggestions, conversations, messages — real names}} |
| Turn lock | {{columns}}; conditional update |
| Concurrent turns per user | {{2}} |
| On client disconnect | {{turn continues}} |
| Retention and deletion | {{…}} |

## Timeout ladder

LLM silence {{45 s}} < turn budget {{60 s}} < relay idle {{75 s}} < stale lock {{135 s}}. Proxy read timeout: {{…}}. Agent token lifetime: {{…}}.

## Agents

| Agent | Kind | Needs a record | System | Available |
| ----- | ---- | -------------- | ------ | --------- |
| {{name}} | general \| subject | yes \| no | yes \| no | yes \| coming soon |

Who edits personas: {{role}}.

## HITL

| Kind | When | Who may answer | Expiry |
| ---- | ---- | -------------- | ------ |
| {{tool_approval}} | {{…}} | {{…}} | {{…}} |
| {{disambiguation}} | {{…}} | Conversation owner | {{none}} |

## Surfaces

| Surface | In scope | Entry point |
| ------- | -------- | ----------- |
| Page or window | {{yes}} | {{…}} |
| Side panel in a host record | {{yes/no}} | {{…}} |
| Mobile | {{yes/no}} | {{…}} |

Panel messages: {{ready, open-record, open-file, unauthorized, close / set-subject}}.

## Audit events

{{List. Ids only; never question or answer text.}}

## Gaps and decisions

| # | Gap or decision | Choice | Reason |
| - | --------------- | ------ | ------ |
| 1 | {{…}} | {{…}} | {{…}} |

## Slices

| # | Slice | Status |
| - | ----- | ------ |
| 1 | Identity and tool route | |
| 2 | Conversation data | |
| 3 | Relay, Stop, reconnect | |
| 4 | HITL bridge | |
| 5 | Chat UI | |
| 6 | Several agents | |
| 7 | Embedded panel | |
| 8 | Audit and limits | |
