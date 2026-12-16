# System reverse spec — agent index

**Paired with:** `system-reverse-spec.md` (human-readable executive body).
**Audience:** agents only. Prefer this file over the prose body when planning or implementing.
**Language:** English only (same hard rule as the human body).

## Entities

| Entity | Meaning (1 line) | Key states | Relations |
| ------ | ---------------- | ---------- | --------- |
| {name} | {business meaning} | {a → b → c or —} | {links} |

## Use cases

| ID | Title | Actor | Goal | Outcome |
| -- | ----- | ----- | ---- | ------- |
| UC-01 | {title} | {actor} | {goal} | {result} |

## Business rules

Group by domain. Pattern: `When [condition] → [behavior] (unless [exception])`.

### {Domain}

- When … → … (unless …)
- …

## Access

| Role | Can | Cannot |
| ---- | --- | ------ |
| {role} | {capabilities} | {blocks} |

## Integrations

| Name | Purpose | If down |
| ---- | ------- | ------- |
| {name} | {why} | {block / degrade / manual} |

## Negative rules

- Cannot {X} without {Y}
- …

## Capability coupling

Product can enable or disable capabilities. One row per surface a later spec can name. No such switches: one row, Surface `n/a`, reason in Owner. Do not omit this section.

| Surface | Owner | Off with owner | Survives neighbor off | Save gate | Config store | Evidence | Confidence |
| ------- | ----- | -------------- | --------------------- | --------- | ------------ | -------- | ---------- |
| {screen, scheduled routine, public integration, embedded entry, or permission editor} | {capability that controls it} | {what stops} | {neighbor + what keeps running} | {role or permission. Note when the gate sits on a different capability than the screen} | {existing settings document, dedicated records, or `schema decision`} | {repo-relative path} | confirmed \| inferred \| ambiguous |

Behavior cells stay true if rebuilt on another stack. Evidence path stays anyway. Routines with no capability owner: Owner `always`.

Inactive capability called by a screen or integration: one negative rule above. State whether that refusal differs from a permission refusal.

## Validate with humans

- {inferred / ambiguous / possible bug — one line each}
