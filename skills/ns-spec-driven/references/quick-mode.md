# Quick mode (Small)

Bypass PM planning chain for **tight, local changes**.

## Entry criteria (all must hold)

- Scope fits in **one sentence**.
- **≤3 files** expected to change (estimate; upgrade if wrong).
- No new version folder or formal acceptance criteria needed.
- No `execution-handoff.md` for this work (handoff exists for version: use normal Execute routing).

## Workflow

1. Read `architecture-rules.md`.
2. Load `docs/context/` files relevant to layer (UI: `design-brief.md` if present).
3. Soft-check complements (`skill-integrations.md`) — UI/docs/security signals only.
4. **Cheap execute** — follow **`ns-coder`** in-session with `{task_description}`. **MUST NOT** spawn (spawn gate — `../../ns-harness/references/subagent-dispatch.md`).
5. Optional: user asks for review — run `ns-reviewer` per spawn gate. Not automatic.

## Do not

- Create `requirements.md` or task files.
- Run clarify / specify / task-generator.
- Auto-run `/ns-harness prepare`.

## Upgrade triggers

During implementation:

- File count will exceed 3,
- New API surface or migration appears,
- User expands scope to a "feature",

**Stop.** Announce upgrade to Medium pipeline. Read `requirements-generator.md` and downstream references.

## Examples

| Request | Quick? |
| ------- | ------ |
| Fix null pointer in checkout handler | Yes |
| Add `aria-label` to submit button | Yes |
| Build notification system with email + in-app | No. Medium+ |
| Implement version 2.0 from existing handoff | No. Execute path |
