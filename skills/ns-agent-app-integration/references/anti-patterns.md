# Anti-patterns

Critical = blocks delivery.

## Critical

| Anti-pattern | Hurts | Fix |
| ------------ | ----- | --- |
| Browser calls agent-api | No permission, no history, no audit | Relay |
| Session token forwarded to agent | Leak = full account | Agent token, own audience |
| Agent token valid on ordinary routes | Agent bug becomes account access | Audience per route, default deny |
| Tool route uses technical user | Everyone sees everything through chat | User from token |
| User or tenant id taken from tool arguments | Model chooses identity | Token only |
| Foreign conversation reachable by id | Data leak | Owner filter, `404` |
| Missing HITL decision treated as approval | Unapproved write | Explicit approve only |
| `postMessage` with `*` or without origin check | Any page drives panel | Single door |
| Secret, persona or agent-api address in bundle or injected config | Public | Server only |

## Reliability

| Anti-pattern | Hurts | Fix |
| ------------ | ----- | --- |
| HTTP error after SSE headers | Client hangs or shows garbage | Synthesized `failed` |
| Terminal shown before persisted | Refetch misses answer | Persist, then send |
| Turn dies with browser tab | Lost answer, paid tokens | Continue after disconnect |
| Stop only aborts browser fetch | Agent keeps running | Cancel route to agent |
| Cancel call without identity, result ignored | Looks like it works | Full contract, check status |
| Lock from start time, shorter than relay idle | Two turns in one thread | Refresh on activity, ladder |
| Read-then-write lock | Race | Conditional update |
| Session lock held while streaming | Whole app freezes for that user | Close session first |
| Total timeout on relay | Cuts healthy long turn | Idle timeout |
| History read from checkpointer | Breaks on compaction, no query | Application DB |

## UX

| Anti-pattern | Fix |
| ------------ | --- |
| Progress as chat bubbles | One status line |
| Append cumulative stream | Replace |
| Late event painted in another conversation | Conversation key |
| Switching agent inside thread | New conversation |
| Welcome text saved as message | Client-side |
| One deploy per persona | Registry |
| Chat inherits host CSS | Own app |
| Panel with own copy of turn logic | Shared engine |
| Messages in `localStorage` | Storage policy |
