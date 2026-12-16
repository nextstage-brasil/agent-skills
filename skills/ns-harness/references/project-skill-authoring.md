# Project-local skill authoring

Create/improve **project-local** agent skills in harness consumer — not `nextstage-brasil/agent-skills` catalog.

## Tooling — no third-party install

Harness never installs third-party skills. Follow workflow below. Host already ships skill-authoring skill (built-in, or human reviewed + installed at pinned commit) → may use it for evals/description tuning; path overrides + post-create sync still apply. Never install upstream skill on own initiative.

## Workflow

1. **Intent** — what skill does, when trigger, expected output. Ask human only for gaps.
2. **Draft** — `SKILL.md` < 500 lines; workflow in body, detail in `references/`, deterministic steps in `scripts/`.
3. **Description** — trigger contexts + near-miss exclusions; slightly pushy (under-trigger common).
4. **Evals** — `evals/evals.json`, 2–3 realistic prompts + expected outcome. Run each with skill vs without (or vs previous version); compare outputs.
5. **Iterate** — generalize from failures; no overfit to eval strings. Repeat 4–5 until human satisfied.

## Path overrides (consumer)

| Artifact | Path | Notes |
| -------- | ---- | ----- |
| New/edited skill | `.agents/skills/<kebab-case-name>/` | `name` frontmatter = directory |
| `SKILL.md` | `.agents/skills/<name>/SKILL.md` | English unless `AGENTS.md` says otherwise |
| `references/`, `scripts/`, `evals/` | Under skill dir | `evals/evals.json` — 2–3 prompts when useful |
| Eval workspace | `<name>-workspace/` (gitignored) | `iteration-N/eval-<id>/` |

**Never** save project skills to repo-root `skills/` — maintainer catalog only.

## Frontmatter

```yaml
---
name: my-skill-name
description: What it does and when to trigger (pushy).
depends:
  - ns-harness
---
```

`depends:` only when referencing other installed skills.

## Post-create — harness sync

```bash
npx @nextstage-brasil/harness sync
```

Regenerates Claude skill symlinks. Cursor reads `.agents/skills/` directly.

`harness sync --check` after canonical rule edits before commit.

Report sync results. Do not claim discoverable until sync succeeds.

## Skill precedence

Official / vendor **framework** skills win on framework idiom (Laravel, Cypress, LangGraph, …). Project-local skills describe **project decisions** only — stack choices, paths, invariants — not restate framework docs.

## Description optimization

Stable skill → test description with should-trigger / should-not-trigger prompts; tighten wording. Update frontmatter, then `harness sync` if adapters need refresh.
