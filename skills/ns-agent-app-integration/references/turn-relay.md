# Turn relay

Application backend between UI and agent-api. Forwards, watches, persists. Never rewrites content.

Plain pipe fails one of two ways. Abort propagated: closing tab kills turn. Not propagated: Stop kills nothing and answer is not saved. Relay separates both: agent-api sees one client, the application, which stays connected until terminal.

## Before first byte

Errors here are ordinary HTTP. Order:

| # | Check | Fail |
| - | ----- | ---- |
| 1 | Body valid, message length | `422` |
| 2 | Session, permission, module | `401` / `403` |
| 3 | Conversation belongs to user | `404` |
| 4 | Not archived; agent active; subject exists | `409` / `422` + reason |
| 5 | User under concurrent turn limit | `429` |
| 6 | Turn lock taken | `409` |
| 7 | User message saved; title if first | `500`; lock released |
| 8 | Agent stream opened | Down `503`, refused `502`; lock released; message stays with "send again" |

SSE headers only after step 8: agent failure is still plain HTTP.

## Headers sent

Only SSE from here.

| Rule | Detail |
| ---- | ------ |
| Forward whole frames, at once | Split on blank line. No half frame reaches client |
| Unchanged | Envelope = contract; no field mapping |
| Hold terminal frame | Persist first, then send. UI refetch finds the answer |
| Persist failed | Send `failed` instead; log |
| Stream ended without terminal | Synthesize `failed` `AGENT-NO-TERMINAL` |
| Transport error, idle timeout | Synthesize `failed`, stable code |
| Client gone | Keep reading until terminal; writes become no-op |
| Every exit path | Lock cleared |

| Terminal | Saved | Lock |
| -------- | ----- | ---- |
| `completed` | Assistant message, blocks, `error_code` | Clear |
| `interrupted` | Assistant message = question + `interrupt` | Clear |
| `cancelled`, `failed` | No assistant message; `error_code` on user message | Clear |

Code: `templates/reference-code/run-turn.ts` (checks, lock, save), `relay-turn.ts` (stream).

## Timeout ladder

Inner expires first, so each layer reports its own failure.

```
LLM silence < turn budget < relay idle < stale lock
```

| Layer | Typical | Measures |
| ----- | ------- | -------- |
| LLM silence | 45 s | One call without text |
| Turn budget | 60 s; long agents more | Whole turn in agent-api |
| Relay idle | Turn budget + 15 s | Silence between frames; **no** cap on total |
| Stale lock | Relay idle + 60 s | Time since `turn_seen_at` |
| Agent token | Over turn budget | Expiry |
| Proxy read timeout | Over relay idle | Each proxy in path |

`turn_seen_at` refreshed on frame activity, at most every few seconds. Lock measured from start without refresh = healthy long turn looks dead; second turn enters.

## Platform traps

| Trap | Fix |
| ---- | --- |
| Session lock held during stream (file or DB sessions) | Read user, close session, then stream; else every other request of the user waits |
| DB transaction or connection held during stream | Short transactions before and after |
| Proxy, gzip or framework buffering | `X-Accel-Buffering: no`, `Cache-Control: no-cache, no-transform`, compression off, flush per frame |
| Process dies when client leaves | Platform setting to continue after disconnect |
| One worker per open stream | Size pool: concurrent turns + normal traffic; per-user limit |
| Max execution time | Raise for this route only |
| HTTP client default timeout | Connect short; total none; idle per ladder |

| Platform | Continue after disconnect | Watch |
| -------- | ------------------------- | ----- |
| PHP-FPM | `ignore_user_abort(true)` | `session_write_close()` before stream; `set_time_limit`; output buffers off; one worker per stream |
| Node | Do not abort upstream on response `close` | Guard writes after close; `res.flush()` with compression |
| Python ASGI | Turn in own task; response generator reads a queue | Generator is cancelled on disconnect; blocking client stalls event loop |
| Python WSGI, Ruby threaded | Turn in thread or worker | One worker per stream; server timeout |
| JVM servlet | Async response; turn on separate executor | Write after close throws; catch, keep reading |
| .NET | Do not pass `RequestAborted` to upstream | Response buffering off |

Platform kills detached requests (serverless): run turn in worker, stream from shared channel.

## Stop

1. UI calls application cancel; keeps reading stream.
2. Application checks owner, calls agent-api cancel **with full identity contract**: service key, tenant, user, agent token.
3. Response checked and logged. Silent `4xx` here = Stop that does nothing.
4. Agent ends stream with `cancelled`; relay persists, clears lock.
5. Agent unreachable: clear lock, tell user.

UI aborting its own fetch alone stops nothing: relay continues by design.

## Reload and second tab

Get conversation returns `turn_running` (lock fresh). UI shows "answering", polls every 3 s, stops on clear, loads messages. Stale lock treated as free on read.

## Health and limits

Health probe for the UI, cached few seconds. Agent down: history stays readable, input disabled with reason.
