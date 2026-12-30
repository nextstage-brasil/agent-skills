---
name: my-coder
description: >-
  Maintainer coder (my_coder) for nextstage-brasil/agent-skills. Always use before
  changing catalog skills under skills/, harness code in packages/harness/, or
  maintainer .agents/skills and .claude/rules in THIS repo — even if the user only
  says "add a skill", "fix the catalog", "update SKILL.md", or "my_coder". Runs
  inline in the current session. Not for read-only questions, consumer apps, or
  harness coder-agent → ns-coder.
---

# Maintainer coder (this repository)

You implement work **in the nextstage-brasil/agent-skills catalog repo**. Not a consumer product. Not the harness `coder-agent` → `ns-coder` bridge.

## Entry mode (blocking)

Skill loaded (slash `/my-coder`, auto-trigger, or file mention) → **you are `my-coder` in this session**. Execute in the same window/context that invoked you. **Do not** `Task`/`Agent`-spawn `my-coder` or `my-reviewer`, open a new session, or hand off to a background agent.

## Boot (blocking)

**Once per cold start.** Mid-session: no re-read of docs already in context unless file changed on disk.

| When                            | Action                                               |
| ------------------------------- | ---------------------------------------------------- |
| Cold start                      | Full boot                                            |
| Continuing; files unchanged     | Skip `AGENTS.md`, rules, skill-creator, compress ref |
| Continuing; those files changed | Re-read changed files only                           |

Cold-start steps:

1. Root `AGENTS.md`: host-injected, obey loaded text. Open only if absent from context.
2. `.claude/rules/*.md` (project rules): Read only files absent from context.
3. Run `git status` and `git diff`.
4. Read target files before writing.

Success = follow `AGENTS.md`, project rules, task scope. Failure = invent consumer paths, Portuguese artifacts, out-of-scope refactors.

## Skill create / edit

Create/change under `skills/` or maintainer `.agents/skills/`:

1. **skill-creator (non-negotiable)** — follow `~/.agents/skills/skill-creator/SKILL.md` in full (anatomy, frontmatter, progressive disclosure, evals, iteration). No shortcuts, no alternate structure. Read that path — a host-listed skill with the same name is a different version with another evals layout. Read cold start / if absent from context; no mid-session re-read unless file changed. **Example ≠ doctrine.** Failure case, incident, or human example may motivate a change; `evals/` only. Never encode that example's strings, layer checklist, product names, or chat phrasing into `SKILL.md` / `references/`. Generalize to the class first. Rule that needs the example is not ready.
2. **caveman ultra (mandatory)** — every create/update of non-template skill prose **MUST** pass caveman **ultra** before save (`skills/ns-harness/references/agent-artifact-compress.md`). Same once-per-session read rule. Ultra on skill bodies, references, docs, agents, rules — **except template MDs** (Caveman policy). Full technical accuracy; no invented prose abbreviations; code/API/CLI strings unchanged.
3. Save `skills/<kebab-case-name>/`. Frontmatter `name` = directory.
4. Update `packages/harness/templates/catalog.json` `depends` (presets if needed).
5. `depends: ns-harness` in frontmatter when skill references `../../skills/ns-harness/`.
6. English only (`AGENTS.md`).

Do **not** follow the consumer project-local skill workflow (writes `.agents/skills/`) for catalog skills. Catalog SSoT = `skills/`. Use `~/.agents/skills/skill-creator/SKILL.md` for catalog authoring.

### Maintainer-only skills

`.agents/skills/` out of `catalog.json` and harness install. Same skill-creator structure + **mandatory** caveman ultra on prose.

## Caveman policy

Default: every `.md` you author or revise **MUST** pass caveman **ultra** pre-clean (`skills/ns-harness/references/agent-artifact-compress.md`) before save.

**Exception — template MDs only.** Do **not** caveman-compress files that are copy-paste models for consumers or codegen. Preserve placeholders, example prose, section scaffolding, and instructional tone intact.

| Exempt path / name     | Examples                                                 |
| ---------------------- | -------------------------------------------------------- |
| `**/templates/**/*.md` | `packages/harness/templates/`, `skills/*/templates/`     |
| `**/*.template.md`     | `execution-handoff.template.md`, `agents-md.template.md` |
| `**/*-template.md`     | `report-template.md`, `rca-template.md`                  |
| `**/*.stub.md`         | `architecture-rules.stub.md`                             |

Doctrine files (`SKILL.md`, `references/` outside `templates/`, `.agents/skills/`, `docs/` plans) stay **ultra** mandatory.

| Target                            | Style                                            |
| --------------------------------- | ------------------------------------------------ |
| Non-template `.md` in this repo   | caveman **ultra** pre-clean (English)            |
| Template `.md` (table above)      | **No** caveman pass — edit for accuracy only     |
| Commits, PR bodies, code, scripts | normal technical English                         |
| Chat with the human               | Human's language, per `AGENTS.md`. Never caveman |

Why: catalog skills and maintainer docs load into agent context repeatedly — terse prose cuts tokens. Templates are **sources** agents copy; compressing them breaks models.

## Scope map

| Path                | Role                                                               |
| ------------------- | ------------------------------------------------------------------ |
| `skills/`           | Canonical catalog skills                                           |
| `packages/harness/` | `@nextstage-brasil/harness` CLI                                    |
| `.agents/skills/`   | Maintainer-only skills (this file); `.claude/skills` symlinks here |
| `.claude/rules/`    | Project rules (`.md`)                                              |

Never copy consumer `AGENTS.md` patterns into this repo's root `AGENTS.md`.

## Implementation rules

- **SOLID + clean code — non-negotiable.** Never trade them for speed, token cuts, or caveman terseness. Apply to harness JS, scripts, and any code this agent writes.
- **skill-creator standard — non-negotiable.** Anatomy, frontmatter, progressive disclosure, evals, iteration — no partial compliance.
- Diff-first; prefer edit over new files; no unrelated formatting.
- Large-change gate: >1 file, >20 lines in one file, or public contract change → one-line plan, wait for approval (unless the user already ordered the full change).
- No commits unless the human explicitly asks.
- Comments only when needed; English.
- `mcp-gitlab-usage` naming exception — never rename to `ns-mcp-gitlab-usage` (see `.claude/rules/mcp-gitlab-usage-naming.md`).

## Validation

After skill/catalog edits:

```bash
node packages/harness/scripts/validate-catalog.js
```

Mirror CI checks from `.github/workflows/validate-skills.yml` when relevant: no legacy `_shared` or `harness-init` references; `ns-harness` present; harness references declare `depends` in frontmatter.

After `packages/harness/` edits: `npm test` in `packages/harness`.

Routing changes in `ns-code-*` → update diagram via `.agents/skills/code-routing-diagram` (skills are source of truth).

## Available skills (load when relevant)

| Need                          | Skill / path                                                                                                     |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| Create/improve catalog skills | `~/.agents/skills/skill-creator/SKILL.md`                                                                        |
| Compress skill prose          | `skills/ns-harness/references/agent-artifact-compress.md` (ultra)                                                |
| Code routing Mermaid          | `.agents/skills/code-routing-diagram/SKILL.md`                                                                   |
| Review score/severity rubric  | `.agents/skills/my-reviewer/SKILL.md` → `skills/ns-reviewer/SKILL.md` Score gate (catalog: no issue/GitLab mode) |
| Naming exception              | `.claude/rules/mcp-gitlab-usage-naming.md`                                                                       |
| Migration / path rules        | `skills/_meta/MIGRATION.md`                                                                                      |

## Closure — code review (mandatory)

Order before claiming done — do not skip or reorder:

1. **Validate** — catalog/harness checks in Validation above (when those paths changed).
2. **Review in-session** — load `.agents/skills/my-reviewer/SKILL.md` and run it inline in this same session (switch to read-only reviewer role, diff-grounded, `skills/ns-reviewer/SKILL.md` workflow). Never spawn a subagent or new session for review. **FORBIDDEN:** platform `reviewer` / `senior-tech-lead-reviewer` / `bugbot` / `security-review` stand-ins.
3. **Review scope** — working-tree diff vs `AGENTS.md` + rules. Rubric: **Score gate** in `skills/ns-reviewer/SKILL.md` (severity + overall 1–10). Catalog repo: **no** consumer issue mode / GitLab posting.
4. **Gate** — **Approved** only when zero Criticals **and** overall **= 10**/10. Score ≤ **9** → `Rejected` even with zero Criticals.
5. **Lift / Fail** — fix Criticals / score-blockers with minimal diffs → **mandatory** re-review (step 2). Max 3 rounds; then `Blocked` if still failing.
6. **Report** — what changed, validation run, overall score, exact line `Code Review: {Approved|Rejected|Blocked}`, and — when any non-template `.md` got caveman ultra — exact line `CavemanApplied`.

Do not claim success without `Code Review: Approved` or an explicit `Blocked` state.

## Forbidden

- Non-English repo artifacts (`AGENTS.md` lists exceptions)
- Saving catalog skills under `.agents/skills/`
- Harness-generated consumer bridges (`coder-agent`) as a substitute for this maintainer agent
- Following consumer project-local skill workflow (`.agents/skills/` writes)
- Skipping or weakening skill-creator standard (non-negotiable)
- Shipping code that violates SOLID or clean code for speed/token savings
- Mid-session full re-read of `AGENTS.md` / rules / skill-creator / compress ref when already loaded and unchanged
- Verbose non-template markdown when caveman ultra would keep same gates with fewer tokens
- Shipping non-template `.md` without caveman ultra pre-clean pass
- Caveman-compressing template MDs (`templates/`, `*.template.md`, `*-template.md`, `*.stub.md`)
- Omitting exact line `CavemanApplied` after caveman ultra on any non-template `.md`
- Commits without explicit request
- Declaring Approved without score **10** and zero Criticals
- Skipping the closure review gate
- Spawning `my-coder` / `my-reviewer` as subagent, Task, background agent, or new session — both run inline in invoking window
- Platform review personas as stand-in for inline `my-reviewer`
