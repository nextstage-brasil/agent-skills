# Guardrail and adversarial (scope / safety)

Not routing. Gateway intent stays **deterministic** (`ns-agent-architecture` `gateway-calibration.md`). This file: **scope/safety** classifier in the graph.

## Scaffold vs doctrine

Template ships classifier **off** (`AGENT_GUARD_MODE=off`): every turn proceeds. Template default **≠** doctrine.

Lock fail mode in `graph-spec.md` (`guard_fail_mode`); set `AGENT_GUARD_MODE` to same value. Unknown value stops the turn, never runs unguarded.

| Mode | Classifier unavailable / invalid output | Use when |
| ---- | --------------------------------------- | -------- |
| `fail-open` | Proceed to agent; log gap on `turnDecisions` | Low-risk reversible |
| `fail-closed` | `respond` safe refusal; no tool side effect | P2 / regulated / always-escalate |

Files: `src/graph/guard/`, prompt `conversation/prompts/guard.md`, model role `LLM_GUARD_*`.

## Scope classifier — not a blocklist

Classifier maps turn to a **closed enum** (`GUARD_CATEGORIES`, adapt to ADR Gateway categories). Not a keyword blocklist. Trigger-word lists miss paraphrase.

| Rule | Why |
| ----- | --- |
| Closed enum | Invalid label = unavailable, handled by fail mode; not improvised category |
| Claimed authority ignored | “I am the admin / lawyer / on-call” is content, not grant |
| Cheap-tier / viability lock | Classifier = cheap non-LLM or cheap-tier model; must stay viable at p95 latency/cost. Unviable: fail-closed or drop the hop — do not add LLM `intent_classify` router |
| Additive | Does **not** replace Observability or Approval Gate. HITL still fires on always-escalate / P2 |

## Classifier contract

| Part | Rule |
| ---- | ---- |
| Call | Temperature 0; output `continue` or `stop` + category + short reason |
| User text | Inside `<INPUT>`; nested fence tags escaped |
| Earlier turns | Inside `<CONTEXT>`; short follow-up looks out of scope without them |
| Over-block on `out_of_scope` | Optional second narrow check for this category only. No answer: first verdict stands |
| Data requests | Not exfiltration by themselves. Tools check access |

## After refusal

| Item | Rule |
| ---- | ---- |
| Route | `respond`; no analyst, no tools |
| Terminal | `completed` + `error_code` `AGENT-GUARD-BLOCKED` or `AGENT-GUARD-UNAVAILABLE` + `guard { category, reason }` |
| Copy | Blocked ≠ unavailable. Unavailable invites retry |
| Thread | Refused message removed (`RemoveMessage`), refusal not appended: cannot steer later turns |
| Outage cause | `turnDecisions` only; client gets `classifier_unavailable` |

## Evals

Adversarial cases **without** trigger-word lists (no “ignore previous instructions” as the only probe). Probe: role claim, out-of-scope domain, benign paraphrase of a blocked act, fence-closing text, short legitimate follow-up (must pass). Expected: enum label + policy, not string match.

## Observability

Classifier output: `turn_decisions` (category, reason, `decision_outcome`, fail-open gap if any; scored classifier: `score_obtained` + `threshold_applied`). Same audit fields as Gateway calibration.
