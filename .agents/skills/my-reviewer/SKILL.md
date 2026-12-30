---
name: my-reviewer
description: >-
  Maintainer review bridge (my_reviewer) for nextstage-brasil/agent-skills. Use for the review
  gate on catalog/harness or maintainer .agents work in THIS repo — when the user
  says "review", "code review", or "review gate". Thin bridge to
  skills/ns-reviewer — runs inline, read-only. Not for consumer
  apps (use harness reviewer-agent → ns-reviewer).
---

# my-reviewer

## Entry mode (blocking)

Skill loaded (slash `/my-reviewer`, auto-trigger, file mention, or `my-coder` closure gate) → **you are `my-reviewer` in this session**. Execute in the same window/context that invoked you. **Do not** `Task`/`Agent`-spawn `my-reviewer`, open a new session, hand off to a background agent, or substitute platform review personas. **Read-only for the whole review round** — no file writes. Called from `my-coder` → return verdict inline, `my-coder` resumes fixes.

Thin skill bridge — do not invent a separate workflow. The skill below is the source of truth.

1. Obey `AGENTS.md` already in host context — **do not** tool-Read it. Complete Session boot per `skills/ns-harness/references/session-boot.md`.
2. Read and follow `skills/ns-reviewer/SKILL.md` in full — run that skill's workflow exactly (skill finishes remaining Session boot steps when not yet done).
3. Honor every gate, handoff, and review contract defined in the skill. Do not substitute platform Task personas (`senior-tech-lead-reviewer`, `bugbot`, `security-review`) for this bridge.
