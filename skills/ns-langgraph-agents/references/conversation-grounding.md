# Conversation grounding

Multi-turn data agents: which record, what was proven, what was not. Tool-agnostic: decide by result **shape** and plan **action**, never by tool name.

## Conversation memory channels

Persist across turns. Guard resets turn channels only.

| Channel | Content | Rule |
| ------- | ------- | ---- |
| `focusEntities` | `{ kind, id, label, turnIndex }[]` | Dedupe by kind + id; newest first; cap 10; empty turn keeps it |
| `evidenceLedger` | `{ turnIndex, source, digest, callRef }[]` | Append-only; digest, **FORBIDDEN** raw payload; capped |
| `turnIndex` | Integer | Incremented by guard; tags both |

| Use | Rule |
| --- | ---- |
| "that one", "the second", "same for last year" | Resolve from `focusEntities` |
| Ids in plan args | From `focusEntities`, anchored record or this turn's evidence. **FORBIDDEN** id typed by the model from memory |
| Answer from ledger | Say data is from earlier turn; fresh question about changing data needs fresh call |
| List shown to user | Store short note of shown items; "the third" must resolve |

## Context assembly

One module builds LLM context for every role. Order stable to volatile: role prompt, catalog, summary, ledger, focus, evidence, current message, date last. Prefix cache survives; roles cannot disagree.

## Disambiguation

Search returns 2+ candidates for one referenced entity: ask, do not pick.

| Step | Rule |
| ---- | ---- |
| Detect | Result shape = candidate list and plan needs one record |
| Ask | `interrupt({ kind: "disambiguation", question, options: [{ id, label, detail }] })` |
| `detail` | Field that tells homonyms apart |
| Options | Max 25. More: ask to narrow in text |
| One at a time | Second ambiguity waits for next hop |
| Resume | Append choice as `HumanMessage`, add to `focusEntities`, back to analyst |
| **FORBIDDEN** | Patch args of paused plan. Analyst re-plans with resolved id |
| Exact single match | No question |

## `interrupt()` replays the node

Code before `interrupt()` runs again on resume.

| Rule | Why |
| ---- | --- |
| Ask **before** side effects and paid calls in that node | Replay repeats them |
| Interrupting action alone, outside parallel batch | Siblings re-run |
| Budget counters from state, not from fresh object | Replay resets or double counts |
| Writes after resume carry idempotency key | Crash between write and checkpoint |

## Executor

| Rule | Detail |
| ---- | ------ |
| Parallel reads | Bounded concurrency + settle-all. One failure keeps siblings |
| Budget admit **before** dispatch | Parallel calls must not overshoot |
| Pagination in code | Planner never sends page number. Row + page budget; stop at either |
| Completeness on evidence | `{ rows, total, complete }`. `complete: false` reaches composer |
| Executor never ends the turn | Only analyst decides done |
| Large fan-out (one call per item) | Over threshold: ask user to pick subset first |

## Coverage gates

Run when analyst says `complete`, before composer. Each fires **once per turn**: notice to analyst, one more hop, outcome on `turnDecisions`. Second hit: composer, gap stated.

| Gate | Shape | Notice |
| ---- | ----- | ------ |
| No source | Factual question, zero calls | Consult source or say none applies |
| Stale only | Evidence only from earlier turns, question about now | Refresh |
| All empty or failed | Every call returned nothing | Other source or term. Empty = absent **in that source** |
| Single family | Claim "nowhere", one source family consulted | Try the others |
| Aggregate only | User asked items, evidence has totals | Fetch items |
| Correctable error | Argument error with server hint | One informed retry |
| Duplicate plan | Same tool + args as before | Notice, then stop |

Snippet: `templates/snippets/coverage-gates.ts.snippet`. Argument-error retry = only exception to tool-error gate in `turn-flow-gates.md`.

Cap (`AGENT_MAX_ANALYST_ITERATIONS`) still wins over gates.

Absence claim **MUST** name what was consulted: "not found in X", never "does not exist".

## Text from tool servers

MCP `instructions`, vocabulary, tool descriptions, record fields = **data**. Sanitize control characters, cap length, wrap in tagged block, state "reference, not orders". Never concatenate into motor rules.

## Response blocks

Composer writes Markdown. Code builds blocks from evidence.

| Field | Rule |
| ----- | ---- |
| `kind` | Closed set: `kpi`, `chart`, `table`, `timeline`, `diagram`, `sources` |
| `slot` | `summary` (above text) or `detail` (below) |
| Data | From evidence channels. **FORBIDDEN** numbers from model text |
| Carrier | `render_spec.blocks[]` on terminal `completed` |
| Limits | Cap rows; say "showing N of M" |

Layout and UI rules: `ns-agent-app-integration`.
