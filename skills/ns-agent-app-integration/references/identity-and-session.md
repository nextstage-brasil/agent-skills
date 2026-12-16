# Identity and session

One logged user, two hops, no shared credential between hops.

| Credential | From, to | Proves | Lifetime |
| ---------- | -------- | ------ | -------- |
| Session token / cookie | Browser, application | User logged in | Application session |
| Service key | Application, agent-api | Caller is the application | Until rotated |
| Agent token | Application, agent-api, tool route | This user, through the agent | Minutes |
| Tool server key | agent-api, tool server | Caller is the agent | Until rotated |

Four distinct secrets. Reuse = one leak opens all.

| Term | Meaning |
| ---- | ------- |
| Tool route | Application endpoint (REST or MCP) agent tools call to read or write business data |
| Session check route | Application endpoint answering "is this agent token still a valid session, and whose" |

## Agent token

Mint with application's existing token library. Never hand-roll.

| Item | Rule |
| ---- | ---- |
| When | Every call to agent-api: create thread, message, resume, cancel |
| Claims | User id, tenant id, session id, `aud: agent`, expiry |
| Expiry | Longest turn + margin; typical 15 min |
| Audience | Inside signed payload. Unknown audience = reject |
| Accepted on | Tool route + session check route. **Every** other route accepts session audience only |
| Reverse | Session token refused on tool route |
| IP binding | None: agent calls from another host. Session token keeps its own |
| Conversion | No route turns agent token into session token |
| Storage | Memory of the turn. **FORBIDDEN** in logs, DB, checkpointer |

Default deny: new route without declared audience refuses agent token.

## Tool route

| Rule | Why |
| ---- | --- |
| Same permission code as screens | User sees through agent exactly what screens show |
| Tenant and user from token; never from arguments | Model writes arguments |
| Denied = structured answer, no record detail | Agent explains; no existence leak |
| Tables and fields by allowlist | New sensitive column stays out by default |
| Reads capped, with `total` | Agent knows list is partial |
| Writes idempotent + HITL in graph | Retry safe |

## Session stays with the application

| Moment | Action |
| ------ | ------ |
| Create thread | Agent validates token with application; invalid = `401` |
| Each turn start | Validate again: user may have logged out or lost permission |
| Session invalid at turn start | Normal answer "session expired" + `error_code`; thread unchanged |
| Session ends mid-turn | Next tool call refused; agent closes with what it has |
| Logout | Application cancels user's running turns, best effort, result logged |
| Permission or module removed | Chat routes refuse on next request |

## Service key

- Server config only. Absent = feature off with clear admin message.
- agent-api on internal network. Key is second lock, not the only one.
- Rotation: agent-api accepts old + new during window, or planned restart.
- Constant-time compare.

## Tests

1. Request captured at fake agent-api: no session token, agent token of logged user
2. Agent token on tool route works; on three ordinary routes refused
3. Session token on tool route refused
4. Tampered, expired, unknown audience refused
5. User without permission gets same denial by screen and by agent
