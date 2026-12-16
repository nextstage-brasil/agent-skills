# HITL bridge

Graph pauses; application keeps the question; user answers whenever.

## Path

| # | Where | What |
| - | ----- | ---- |
| 1 | agent-api | Terminal `interrupted` + `interrupt { kind, question, options[], always_escalate? }` |
| 2 | Relay | Saves assistant message with question + interrupt |
| 3 | UI | Options as cards; free text only when kind allows |
| 4 | Application | Validates answer against **saved** interrupt, not request |
| 5 | Application | Saves user message with human text (option label), then `resume` |
| 6 | agent-api | Validates again, resumes; same SSE as message |

Pending = last message of conversation has `interrupt` and no reply after it. Derived, no extra flag. Survives reload, other device, days.

## Request from browser

```json
{ "choice": "option-id" }
```
or
```json
{ "answer": "free text" }
```

Nothing else. Tool name, arguments, approver never come from browser.

## Mapping to agent-api

| Kind | Browser sends | Application sends |
| ---- | ------------- | ----------------- |
| `tool_approval` | `choice` | `decision`: approve or reject id |
| `disambiguation` | `choice` | `decision`: candidate id |
| Open question | `answer` | `answer` |

Always with agent id, persona, subject: same binding as message.

`always_escalate`: application adds `approver_id`, `approver_role` from session and checks role **before** resume. User without role sees question, no approve option, who can approve.

## Rules

| Situation | Behavior |
| --------- | -------- |
| User types instead of choosing | Disambiguation: send as `answer` if contract allows, else input disabled with hint |
| Double click, second tab | Turn lock: one wins, other `409` |
| Missing or unknown decision | Never approval |
| agent-api says nothing pending | Drop pending state, tell user, allow new message |
| Pending too long | Contract sets expiry; expired = reject + new turn |
| Resume pauses again | Same path; new question |
| Permission lost meanwhile | Refuse at step 4 |

Approval question **MUST** show what will happen: action, target, main values. Built in code from plan arguments, not model text.
