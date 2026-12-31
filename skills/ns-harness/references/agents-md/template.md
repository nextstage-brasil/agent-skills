# Project agents — {project_name}

{one_line_project_summary}

## First action (before any work)

Obey this file (`AGENTS.md`) — already in host context; **do not** tool-Read it.

1. If `agents.local.md` exists at the same directory as `AGENTS.md` (case-insensitive filename), read it **once** — local overrides apply after this file.
2. Note the **GitLab MCP server** named in Project notes (or in `agents.local.md`) — use only that server for GitLab tools.

**Before implementation**, read `.nextstage-harness/rules/architecture-rules.md` when it exists. If missing or still the harness stub, run `/ns-harness` architecture-rules then `npx @nextstage-brasil/harness sync`.

## How to start

| Mode | When | Entry |
| ---- | ---- | ----- |
| Planning | New feature, version, or SDD scope | `/ns-spec-driven` or SDD chain below |
| Implementation | Approved plan, handoff, or GitLab issue | Implementation routing table below |
| Ad-hoc | Quick fix, script, small diff — no version lifecycle | `/ns-coder` |

## Layout

Present: {rules path or absent}, `.agents/skills/`, `agents.local.md` {present|not present}, `docs/context|specs|versions` {present paths only}.

## Installed skills

Group by role. Exact names from `.agents/skills/`.

| Role | Skills |
| ---- | ------ |
{role_rows}

Invoke via Skills menu / slash **or** harness project subagents below. Skills = workflow SoT; subagents bind YAML `model`, then run the skill.

## Project subagents

When `.nextstage-harness/manifest.json` has `subagents`, include this table (name / skill / cursor model). Omit section if none.

Invoke via Cursor/Claude project agents — **exact** `name` from this table, per the spawn gate in `ns-harness` → `subagent-dispatch.md`: everything runs in the current session, except the closure review; other bridges only on user request. **FORBIDDEN:** child Task `inherit` / `coder` / `reviewer` / `generalPurpose` / `general-purpose` as stand-in (parent model leaks).

| Agent | Skill | Model (cursor) |
| ----- | ----- | -------------- |
{subagent_rows}

## Implementation routing

Priority scan **1 → 5**; first match wins. When `ns-qa-homologation` installed: scan **0 → 5**, row 0 = explicit homologation keyword + issue URL/IID (not a bare `ISSUE_URL`). Full handoffs: installed `ns-harness` → `references/code-skill-routing.md`.

| Priority | Signal | Skill |
| -------- | ------ | ----- |
| 0 | *(only when `ns-qa-homologation` installed)* Explicit homologation keyword ("homologate" / "homologar" / "acceptance QA" / `/ns-qa-homologation`) + issue URL or IID — not a bare `ISSUE_URL` | `ns-qa-homologation` |
| 1 | GitLab `ISSUE_URL`, issue reference (`#123`), or "implement this issue" | `ns-execution-gitlab-issue` |
| 2 | Feature / version / SDD / multi-day scope | `ns-spec-driven` |
| 3 | Autonomous local plan, no issue | `ns-autonomous` |
| 4a | Product bug report — screen story; then `G` (URL) or `C`, unless diagnose-only | `ns-bug-report-diagnosis` |
| 4b | Root-cause only — stack/CI/log, no implement | `ns-investigator` |
| 5 | Default — quick fix, small ad-hoc diff | `ns-coder` |

{qa_note — only when `ns-qa-homologation` installed, one line: keyword-only start; dev delivery never starts it; in-session; `qa-agent` only by name; `qa-agent` reply ending `PAUSED: <reason> <path>` = human pause → show `<path>` verbatim, re-invoke with human's literal reply; never answer/approve for human}

## Review gate

Applies to every code, PR, or issue review: asked by the human, or required to close an implementation.

- Load the `ns-reviewer` `SKILL.md` before reviewing. No findings, score, or `Code Review:` line without it in context.
- Host built-in review commands, skills, and personas do not replace it, unless the human names one for this run.
- Closure review runs in `reviewer-agent`. This is a standing user request to spawn it: do not ask again. Cannot spawn: review in-session and report `Review mode: self-review ({reason})`.
- `Code Review: Approved` needs the evidence table and the `Review receipt:` line. `Delivery Review: Approved` needs the `AC proof:` and `Judge receipt:` lines. Step not executed: say so; no `Approved`.
- Two harness instructions conflict: stop and report both. Never pick one silently.

## Workflows

### SDD planning chain

{sdd_chain_tailored_to_installed_skills}

### Brownfield / context (when applicable)

| Artifact | Path | Skill |
| -------- | ---- | ----- |
| Architecture constitution | `.nextstage-harness/rules/architecture-rules.md` | `/ns-harness` → `architecture-rules-generator.md` |
| Brownfield map | `docs/context/brownfield-map.md` | `/ns-harness` → `bootstrap-brownfield.md` |
| Business reverse spec | `docs/context/system-reverse-spec.md` | `/ns-harness` → `codebase-reverse-spec.md` |
| Business reverse index (agents) | `docs/context/system-reverse-spec.agent.md` | Prefer when present |

## Hard stops / FORBIDDEN

- Do not invent folders, skills, or agent personas not listed here (harness `*-agent` bridges in Project subagents are allowed).
- Do not skip `architecture-rules.md` before implementation.
- Do not commit, push, or mutate GitLab state unless the active skill explicitly allows it for this run.
- GitLab `ISSUE_URL` or issue reference to implement → `ns-execution-gitlab-issue` — never ad-hoc coder on the main checkout. Exception (only when `ns-qa-homologation` installed): homologation keyword + issue URL → `ns-qa-homologation`.
- Do not fabricate `{version_san}` or `docs/versions/` unless the active skill's workflow requires it.

## Engineering guardrails

- **Ask before:** new dependency; abstraction without 2 concrete uses; DB schema or shared contract change; CI/deploy/infra config; moving files across packages.
- **Never:** secrets/keys/connection strings in versioned files; default-tier tests depending on network/live services/real LLM (fixtures/fakes; real calls → opt-in live tier); weakening/deleting/skipping a test to make it pass; type escape hatch without justifying comment; parentheses in `.env*` comments (INI parsers reject the file and the app fails to boot).
- **Rule:** when docs/rules diverge from real library API, follow the library and report the drift.

## Rules and sync

- Canonical rules: `.nextstage-harness/rules/*.md` — edit here
- Regenerate adapters: `npx @nextstage-brasil/harness sync`
- Refresh this file: `npx @nextstage-brasil/harness agents-md --force` (overwrites) or `/ns-harness agents-md` (keeps custom sections)
- Skills: `.agents/skills/` (canonical; Cursor reads here) — `.claude/skills/` symlinked for Claude Code

See installed `ns-harness` (`session-boot.md`, `rules-sync.md`).

## Docker and testing

- **MUST NOT** restart/stop/recreate or `docker compose up`/`down` without asking the user first.
- **Test tiers** — include verbatim `### Test tiers` from `../docker-and-testing.md` (default deterministic; live opt-in; agents never run live unless human asks this run).
- {test_evidence — only when recon finds it: e.g. Vitest on host; or test container name + command}
- {phpunit_block — include verbatim PHPUnit subsection from `../docker-and-testing.md` ONLY if PHP/PHPUnit evidenced; otherwise omit}
- {acceptance_tier_block — include verbatim `../acceptance-tier.md` as its own `## Acceptance tier` section after this one ONLY if `ns-qa-homologation` installed; otherwise omit}

## Project notes

- Routes agents to skills/rules; stack/constraints → `architecture-rules.md`.
- {language_policy — default English for code/docs unless repo states otherwise}
- {evidence_based_bullets — GitLab MCP server name, protected branches, monorepo quirks; mark inferred}
