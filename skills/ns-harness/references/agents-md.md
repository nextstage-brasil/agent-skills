# Agents.md Generator

Produce **project entry document** for coding agents: `AGENTS.md` from installed skills + detected repo — not generic harness scaffold. Then write `CLAUDE.md` (Step 5 boot template).

## Design principles

1. **Evidence-based** — list only existing skills, paths, workflows. Mark `inferred` when guessing.
2. **Entry pointer, not constitution** — stack/layout/constraints in `architecture-rules.md`. `AGENTS.md` routes to files + skills.
3. **No harness template copy-paste** — `agents-md/template.md` skeleton + recon fill.
4. **Lean** — **~95–110 lines** (hard max **130**). Link `docs/context/` + harness refs.
5. **Agent-first** — pre-save `./agent-artifact-compress.md`.
6. **Refresh-safe** — preserve hand-edited sections unless recon proves wrong.

## Session boot

`./session-boot.md` + `./rules-sync.md`.

| Output | Path |
| ------ | ---- |
| Project agents entry | `AGENTS.md` |
| Claude pointer | `CLAUDE.md` |

## Supporting skills (read-only)

| Skill | Recon use |
| ----- | --------- |
| `architecture-rules-generator.md` | Constitution exists/stub? Link, don't duplicate |
| `bootstrap-brownfield.md` | Link `brownfield-map.md` when present |
| `codebase-reverse-spec.md` | Link `system-reverse-spec.md` + `.agent.md` when present |

## When to use

| Trigger | Action |
| ------- | ------ |
| After `harness init` (CLI ran `agents-md`) | **Refine** — don't duplicate CLI baseline |
| Brownfield / monorepo / README conventions | **Generate** or **refresh** |
| Hand-edited `AGENTS.md` + AI merge | **Refresh** preserving custom sections |
| Skill list from disk only | `npx @nextstage-brasil/harness agents-md` — no AI; `--force` overwrites existing `AGENTS.md` |
| `init` / `update` warn: `AGENTS.md` lacks `## Review gate` | **Refresh** (or `agents-md --force`) — agents may review without loading `ns-reviewer` |
| `init` / `update` warn: `AGENTS.md` lacks `ns-qa-homologation` routing | **Refresh** (or `agents-md --force`) — old file sends "homologate <URL>" to dev flow |

## Workflow

### Step 1 — Anchor

Session boot; note `.nextstage-harness/`. **Create** vs **refresh**; read existing `AGENTS.md`. Note `agents.local.md` beside `AGENTS.md` (case-insensitive) — rule in output; don't copy contents.

### Step 2 — Reconnaissance

`agents-md/reconnaissance-checklist.md`. Read-only. Minimum: list `.agents/skills/`; detect harness paths; skim `README.md`; note `docs/context/` artifacts.

**Checkpoint (recommended):** Present skills + SDD chain; confirm before write. Skip on autonomous run.

### Step 3 — Draft AGENTS.md

`agents-md/template.md` skeleton. Writing rules:

- **First action** — obey `AGENTS.md` (no tool-Read), then `agents.local.md` when present (case-insensitive), then GitLab MCP from project notes.
- **How to start** — Planning / Implementation / Ad-hoc table with skill entry points. Entry skill absent (here, routing table, hard stops) → suffix `_(not installed)_`.
- **Implementation routing** — priority 1–5 from `code-skill-routing.md`; link `ns-harness` for handoffs. `ns-qa-homologation` installed → row 0 (homologation keyword + issue URL/IID) + one-line QA note (incl. `qa-agent` `PAUSED` relay).
- **Hard stops / FORBIDDEN** — no invented personas; no skip architecture-rules; ISSUE_URL → gitlab-issue (exception: homologation keyword + URL → `ns-qa-homologation`, only when installed); no speculative version folders.
- **Engineering guardrails** — Ask before (deps, abstractions, schema/contract, CI/infra, cross-package moves); Never (secrets in VCS; default-tier live/LLM; weaken/skip tests; unjustified type escapes); library API wins over drifted docs — report drift.
- **Local overrides** — `agents.local.md` (case-insensitive) after `AGENTS.md`; mark present/absent in Layout; never inline.
- **Installed skills** — exact `.agents/skills/` names, **grouped by role**. SDD chain from installed only.
- **Project subagents** — from `manifest.json` `subagents` when present (name, skill, cursor model). Link spawn gate (`subagent-dispatch.md`); exact `{name}` so YAML `model` applies; **FORBIDDEN** Task `inherit` / platform `coder`/`reviewer` stand-in. Do not omit when bridges exist.
- **Review gate** — `agents-md/template.md` section **verbatim** when `ns-reviewer` installed; omit otherwise. Always-in-context rule: holds when agent never opens the skill.
- **Layout** — compact present/absent: rules, skills, local, docs/context|specs|versions.
- **No Workflows → Implementation** — routing table covers it.
- **Ownership + Language + Project notes** — ≤5 bullets.
- **Docker and testing** — MUST NOT compose/restart without ask. Include verbatim **Test tiers** from `./docker-and-testing.md`. Include `./acceptance-tier.md` verbatim **only** when `ns-qa-homologation` installed. Host vs container evidence from recon. PHPUnit block **only** when PHP evidenced.
- **Do not** inline architecture rules.
- English only.

**Pre-save:** `./agent-artifact-compress.md` (caveman ultra). ~95–110 lines; max 130.

### Step 4 — Write AGENTS.md

Write post-compress. Don't modify application source unless asked. If `architecture-rules.md` still stub, note run `architecture-rules-generator.md`.

### Step 5 — Write CLAUDE.md

**Exactly:**

```markdown
# Claude Code entry

@AGENTS.md

`AGENTS.md` (imported above) is the project contract — follow its First action, routing, and hard stops.

- Project rules from `.nextstage-harness/rules/` reach Claude Code through `.claude/rules/`: always-on rules are already in context, path-scoped ones load when you touch matching files. Read a canonical rule file only when its `.claude/rules/` adapter is missing.
- When `AGENTS.local.md` exists beside `AGENTS.md` (any case), read it once at session start; it overrides `AGENTS.md`.
- Project subagents live in `.claude/agents/`. When to spawn: AGENTS.md → Project subagents and Review gate.
- If a file that AGENTS.md requires is missing, ask the human before continuing.
```

No other content. Replace entirely unless user asked to preserve something. Matches the CLI stub (`packages/harness/src/agentsLayout.js` → `CLAUDE_MD_CONTENT`). The `@AGENTS.md` line is required: Claude Code loads `CLAUDE.md`, not `AGENTS.md`.

### Step 6 — Report

3–5 bullets: root, skills detected, next skill (`architecture-rules-generator.md` if constitution missing), create vs refresh.

## Refresh mode

Preserve **Project-specific notes**, language, GitLab/MCP names if accurate. Replace skills/layout/workflows from evidence. Re-write `CLAUDE.md` if drifted.

## Quality bar

- [ ] `agent-artifact-compress.md` applied
- [ ] First action, How to start, routing 1–5, Review gate, FORBIDDEN + Engineering guardrails present
- [ ] Ownership/language/notes collapsed; no Workflows echo
- [ ] Local overrides rule (`agents.local.md`, case-insensitive); not harness template copy
- [ ] Every skill exists under `.agents/skills/`; grouped by role; no personas
- [ ] Layout repo-relative; Docker MUST NOT; Test tiers verbatim; PHPUnit only if PHP evidenced
- [ ] SDD chain from installed skills only
- [ ] `CLAUDE.md` exact Step 5 — no compress
- [ ] No stack deep-dive; ≤130 lines (ideally 95–110)

## Related

`architecture-rules-generator.md` | `bootstrap-brownfield.md` | `codebase-reverse-spec.md` | `session-boot.md` | `artifact-layout.md`
