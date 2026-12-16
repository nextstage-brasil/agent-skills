# Chat UI states

## Turn state

One pure function derives UI from data; components do not keep own flags. Code: `templates/reference-code/turn-state.ts`.

| Phase | Source | Status line | Input | Button |
| ----- | ------ | ----------- | ----- | ------ |
| `idle` | No turn | None | Enabled | Send |
| `thinking` | Sent, or `thinking` / `tool_*` | Envelope `message`; generic until first | Draft allowed | Stop |
| `responding` | First `response_streaming` | "Responding…" | Draft allowed | Stop |
| `waiting` | Pending interrupt | None; options shown | Per kind | Send when allowed |
| `running elsewhere` | Reload with `turn_running` | "Answering…" + poll | Draft allowed | Stop |
| `read only` | Archived, agent or subject gone | Reason | Hidden | None |
| `unavailable` | agent-api down | Reason | Disabled | Retry |

## Status display

| Rule | Why |
| ---- | --- |
| One line, overwritten in place | Stack of steps looks like answers |
| Text = `message` of envelope, user's language | Says what is being looked up, not tool names |
| Never raw status, tool name, JSON | Internal |
| Line gone on first answer text and on terminal | Answer takes place |
| `aria-live="polite"` | Screen readers |
| Not saved in history | Progress is not content |

## Streaming

| Rule | Detail |
| ---- | ------ |
| `response_streaming` is cumulative | Replace text, never append |
| Paint as received | No fake typing |
| Partial Markdown | Renderer tolerates open table or fence |
| Sanitized Markdown | Links: allowed schemes, `rel="noopener"`; record links through app router |
| Scroll follows only near bottom | User reading above stays; "new content" button |
| `completed` | Same bubble and key; no redraw; refresh metadata only |
| Events carry conversation key | Switch conversation: old events dropped, not painted in new one |

## Response layout

Composer writes text; code builds blocks (`../../ns-langgraph-agents/references/conversation-grounding.md` Response blocks).

| Order | Content |
| ----- | ------- |
| 1 | `summary` blocks: KPIs, at most one chart |
| 2 | Markdown answer |
| 3 | `detail` blocks: table, timeline, diagram |
| 4 | Sources |

Blocks appear at terminal, not during stream: no jumping layout. Unknown `kind`: skipped, logged. Table: cap rows, "showing N of M", export from application data. Saved with message; reload shows same.

Disclaimer near input: AI can be wrong, check important data.

## Errors

| Signal | Show |
| ------ | ---- |
| `409` turn running | "Answer in progress"; start poll |
| `409` archived, `422` | Read-only reason; refetch |
| `429` | Limit + when to retry |
| `401` | Host login flow; draft kept in memory |
| `5xx`, network before stream | Message stays with "send again" |
| `failed` | Text by `error_code` from dictionary; generic fallback; "try again" |
| `cancelled` | Discreet "stopped"; partial text gone after refetch |
| `completed` + `error_code` | Normal bubble, warning style |
| Stream cut without terminal | Not failure yet: refetch, `turn_running` decides |

Never show `error_code` alone or server text.

## HITL card

Question, options as buttons with `label` + `detail`, keyboard reachable. Chosen option stays marked; others disabled. Approve and reject visually distinct; no default focus on approve. Old answered questions: plain text.
