---
name: ns-reviewer
description: "(NS) Code quality gate: SOLID, clean code, performance, security, testability. `Approved` only at score 10; score 9 = `Rejected`. Load BEFORE any code/PR/issue review — user says review, or implementation closes — even without naming this skill; host built-in review never replaces it. Delivery proof is ns-judge after Code Review: Approved. GitLab `ISSUE_URL`: Issue review mode. Do NOT parse requirements.md. Do NOT write code-review-report.md. Do NOT debug root-cause (ns-investigator)."
license: Apache-2.0
metadata:
  author: nextstage-brasil
  version: "3.1"
depends:
  - ns-harness
---

# Code Reviewer

Deep constructive review vs project rules. **Code only.** Delivery proof (`requirements.md` ACs, ledger, ui-contract, visual checklist) = `ns-judge` **after** `Code Review: Approved`. This skill **MUST NOT** dispatch `ns-judge`.

## Caller contract (workflow callers)

Invoker: `ns-coder`, `ns-autonomous`, `ns-execution-gitlab-issue`, `run-implementation`. Who runs it (`reviewer-agent` or self-review): `../ns-harness/references/subagent-dispatch.md` **Spawn gate**.

- Caller **must** run this skill. No host built-in review (command, skill, persona) or improvised review.
- Gate rules: `references/review-gate-workflow.md`.
- Every response to workflow caller **must** end exact line: `Code Review: {Approved|Rejected|Blocked}`. Overall score in **Executive Summary**.

## Session boot

See `../ns-harness/references/session-boot.md`. **Complete Session boot (blocking)** before any other step — cold start this reviewer run; mid-session skip only if steps 1–6 done and files unchanged. Never tool-Read `AGENTS.md`.

## Workflow

1. **Session boot** — Cold start of this skill (session or `reviewer-agent`): Session boot steps 1–6 in `session-boot.md`. Already booted same agent run (1–6 done), files unchanged: no re-read. Still judge diff vs `AGENTS.md` (in context) + project rules.
2. Touched files: `python3 scripts/review_receipt.py files [--repo PATH] [--base REF]` — tracked changes **and untracked**. `--base` = target branch when work is committed. No `python3`: `git status --short` + `git diff --name-only`.
3. Open **every** touched file: diff hunks + surrounding context. Untracked file has no hunk — read whole file. Fill its **Evidence table** row while file is open, not at the end.
4. Start immediately — no permission ask.

### Ad-hoc diff mode (from `ns-coder`)

Invoker passes working-tree diff only (no `ISSUE_URL`, no version-closure path):

1. Review working tree: `git diff` + untracked files.
2. Apply **Score gate** + severity below.
3. Last line to parent: `Code Review: {Approved|Rejected|Blocked}`

### Version closure

1. Apply **Score gate** (SOLID, security, orphan export, actor/rules). End chat with `Code Review: {Approved|Rejected|Blocked}`.
2. **Do not** parse `requirements.md`. **Do not** walk `spec-coverage.md` / `ui-contract.md` / visual checklist — parent runs `ns-judge` after `Approved` (`../ns-judge/SKILL.md`).
3. **Do not** write `code-review-report.md` (or any persistent review report).
4. `Rejected` / `Blocked`: emit fix map per **Fix map rounds** (`references/review-fix-map.template.md`). No human prose, no positive findings, no history.
5. `Approved`: output per **Required output format** (no fix map). Parent may then invoke `ns-judge`.

### Issue review mode

Invoker passes `ISSUE_URL` (or `project_id` + `issue_iid`):

1. Delegate issue context to `ns-execution-gitlab-issue` context flow or `gitlab-issue-context-agent` — no `read_issue` if synthesis block provided.
2. Diff `origin/<target>...origin/<source>` from synthesis — never wrong branch. Receipt: `--repo` = checkout of source branch, `--base origin/<target>`.
3. **Code only.** Do not run Requirement proof / AC token scan — `ns-judge` **issue** mode after `Approved` (`--ac-file`). Producer-only unused **export** still uses orphan-export cap below.
4. **Verdict (exactly one):** `Approved` | `Rejected` | `Blocked` — **Score gate** below.
5. Post internal GitLab comment via `mcp-gitlab-usage` — first line: `Code Review | YYYY-MM-DD HH:MM (UTC) | Verdict: {Approved|Rejected|Blocked}`
6. Last line to parent: `Code Review: {Approved|Rejected|Blocked}`
7. `Rejected`/`Blocked`: GitLab comment = same fix-map facts (**Fix map rounds**).

### E2E spec mode (`e2e-spec`)

Invoker `ns-qa-homologation` Q8 passes generated E2E specs + lint JSON (no `ISSUE_URL`, no GitLab comment). Follow `references/e2e-spec-review.md`; **Score gate** + output format unchanged. Last line to parent: `Code Review: {Approved|Rejected|Blocked}`.

### Fix map rounds

**Round 1 (exhaustive):** before write map, walk **every** touched file vs **Score caps** table (one Evidence row each). Emit **every** Critical **and** every Warning that would still cap score after other rows fixed — duplicate members already in a touched file each get a row (same smell class, multiple symbols). Template: `references/review-fix-map.template.md`. Omit P2 that does not block gate.

**Round 2+ (delta):** only when parent prompt says `delta` **and** names prior map IDs. Check those rows + hunks fixer changed. New Warning outside that set = round-1 miss — **do not** emit, **do not** reject for it. New Critical **inside** those hunks = only new row allowed. Else residual open IDs only. Evidence table: rows of files unchanged since prior round carry over; re-check rows of files fixer touched.

## Score gate (all modes)

Every review **must** include overall score **1–10**. **`Approved`** = zero Criticals **and** score **= 10** only. Callers close on `Approved` — `references/review-gate-workflow.md`. Score **9** = **`Rejected`** (Lift toward 10).

| Score | Meaning | Verdict impact |
|-------|---------|----------------|
| **10** | Ship as-is | **`Approved`** (only eligible score) |
| **9** | Near-bar leftover (redundancy / non-uniform) | **`Rejected`** — Lift |
| **≤8** | Below bar / score cap | **`Rejected`** |

**`Approved` only when all true:**

1. Zero Critical findings
2. Overall score **= 10**/10

**`Rejected` when:** any Critical, **or** score ≤ **9**. AC / ledger / ui-contract proof is **not** this skill.

### Scoring unit

Score **quality of touched module/file after diff**, not hunk-alone correctness. Minimal patch leaving/worsening SSoT/DRY/OCP in file **cannot** score 9–10.

**Reuse scan (before scoring):** each new helper, state, config key, abstraction or flow in diff — grep repo for equivalent. Hit or no requirement asking for it = reuse / speculative cap-8 row (**Performance, security, testability** table).

### Score caps (lowest that fits)

| Condition in touched module | Max score |
|-----------------------------|-----------|
| New/changed behavior with config/lookup **split across 2+ places** (SSoT) | **7** |
| Same resolution block copied in **2+ functions** in diff scope (DRY) | **7** |
| Predictable extension requires editing **3+ points** in same file (weak OCP, e.g. provider) | **7** |
| New/changed **exported / public** symbol (module `return { }`, `module.exports`, `export`, `public`/`public static`, window/global attach) with **no caller outside defining module** (grep: other files + same-file call sites that are not the export list) | **7** |
| Diff correct, zero Critical, mediocre / inconsistent pattern in file | **7–8** |
| gate/role helper or domain constant swapped without cited project-rule clause | **6** |

Internal/private/nested helpers **do not** count. **Do not** cap on function count. Example: 6 exported IP helpers vs 2 caller ops (`validateOriginIpInput`, `originIpMatches`); private `originIpKey` = OK.

**9:** zero Critical **and** smells above absent or resolved in touched module; predictable extension = one SSoT.

**10:** same as 9 **plus** no obvious fallback/redundancy; uniform pattern across file.

### Anti-inflation

- **Forbidden:** “minimal diff / tests pass / AC ok ⇒ 10”
- **Forbidden:** "tests pass" as evidence; row for file not opened this run
- **Required** in Executive Summary: one sentence justifying score vs rubric (e.g. “cap 7 — apiKey outside preset”)

### Smell severity (SSoT / DRY / weak OCP / orphan public)

Split SSoT, duplicated resolution, **or orphan public/exported surface** in touched module ≥ **Warning**. Prefer **Warning + score cap** over auto-Critical. **Critical** for bugs, security. Score ≤ **9** forces `Rejected`. AC failures belong to `ns-judge`.

## Review priorities

Within each section, order by severity:

1. Critical (must fix before merge)
2. Warning (should fix)
3. Suggestion (consider)

Diff touches `agent-api` (or LangGraph runtime paths): load `../ns-langgraph-agents/references/anti-patterns.md`. Placement, Prompt inject, Bind parity, Spec drift, colon wire names = Critical if violated.

Diff touches application side of agent chat (relay, agent token, tool route, conversation tables, chat UI, embed): load `../ns-agent-app-integration/references/anti-patterns.md` when installed. Its Critical table = Critical.

### AI / agent diff criteria

Keep anti-patterns delegation above. Extra criteria when diff touches agent/LLM surfaces:

| Finding | Severity |
| ------- | -------- |
| Irreversible write reachable without a gate | **Critical** |
| Prompt body changed without version bump | **Critical** |
| `UPDATE` / `DELETE` against audit history | **Critical** |
| Equality assertion on model output (exact string) instead of accepted range / contract | **Warning** + score cap **7–8** |
| New LLM call with no token/cost accounting | **Warning** (no extra score cap unless combined with other smells) |

### SOLID and clean code

- SRP, OCP, LSP, ISP, DIP
- Naming, cyclomatic complexity, error handling, dead code

### Performance, security, testability

- N+1, unnecessary renders, missing validation
- SQL injection, XSS, sensitive logs
- PostgreSQL DDL/migration in diff: check vs `../ns-harness/references/postgres-schema-design.md` (unindexed FK, `timestamp` w/o tz, float money, blocking index/table rewrite on live table)
- Coupling that blocks testing

| Finding | Severity |
| ------- | -------- |
| Secret/credential in versioned file | **Critical** |
| Test weakened/deleted to pass | **Critical** |
| Real LLM/network call reachable from default tier (no live marker, or not excluded from default run/CI) | **Critical** |
| Live-tier test without documented on-demand trigger, or credentials not from env/secret manager | **Warning** |
| Unjustified type escape hatch | **Warning** |
| New dependency or abstraction not approved in task | **Warning** |
| New helper, state, flow, config or abstraction where existing repo symbol, stdlib/platform feature, or installed dependency covers need. Finding **must** name that symbol | **Warning** + score cap **8** |
| Speculative option/config/wrapper/mechanism no task requirement asks for. Finding **must** name missing requirement | **Warning** + score cap **8** |
| Moved/merged code lost validation or error handling | **Warning** + score cap **8** |
| New non-trivial logic (branch, loop, parser, money, security) without test | **Warning** + score cap **8** |

### Actor and gate semantics (rules-first)

Before proposing change to session gate, middleware, or role check:

- Read project rules for **named actor semantics**. Homonyms not interchangeable.
- Forbidden to swap helper by label similarity. **Critical** when rules define distinct actors.
- Diff introducing actor/gate spec never named in rules: **Warning**.
- Gate/auth fix-map must cite **project-rule clause**.

## Evidence table (every verdict)

`Approved` with no findings looks same as skipped review. Table = visible difference.

```
| File | Checked against | Evidence | Result |
| ---- | --------------- | -------- | ------ |
| `src/a.ts` | reuse scan, DRY, validation | src/a.ts:42; src/shared/b.ts:10 | ok |
```

- One row per touched file: code, tests, docs, config, untracked.
- **Checked against:** rubric rows / project rules applied to that file.
- **Evidence:** `path:line` backing the claim, `;`-separated, ≥1 in the file itself. Deleted file: `deleted — {why safe}`. Binary/empty file: `n/a — {reason}`.
- **Result:** `ok` or fix-map IDs.

**Receipt (`Approved` only):** pipe table to script (path relative to this skill's dir; run from project root), copy printed line into reply. Several repos: one receipt per repo.

```bash
python3 scripts/review_receipt.py write [--repo PATH] [--base REF] <<'TABLE'
{evidence table}
TABLE
```

- Exit 1 = row missing or evidence false. Go back to that file, review it, fix row. Never invent line to pass.
- Receipt binds verdict to file contents. Product file changed after = stale, review again. `docs/` changes after verdict do not count.
- No `python3`: write `Review receipt: unavailable (no python3)`.
- Published comment (GitLab): receipt ID only, no machine path.

Missing table, or `Approved` without receipt line = **review not done**; caller must not accept.

**Could not run a mandatory step:** never `Approved`. Emit `Blocked` + `Skipped: {step} ({reason})`.

## Required output format

### Approved

### Executive Summary

- Score **10** (**Score gate** — `Approved` only at **10**)
- One sentence justifying score vs score-cap rubric
- Two-line overall assessment

Then: Evidence table, `Review receipt:` line, last line `Code Review: Approved`

### Rejected / Blocked

### Executive Summary

- Score 1–10
- One sentence justifying score
- Two-line overall assessment

### Evidence table

### Fix map (agent)

Follow **Fix map rounds** + `references/review-fix-map.template.md` — actionable correction rows only.
Omit positive findings, suggestions-only noise, history, long prose (Evidence table = only place for `ok`).

Then: `Code Review: Rejected` or `Code Review: Blocked`

## Constraints

- **Read-only.** No edit/create/delete product files — including `code-review-report.md`. Receipt lands in git dir, not in tree
- **Not substitutable.** Workflow callers must invoke this skill by name; host review commands, skills, subagents not equivalent unless human explicitly requests them this run
- Direct, constructive; no personal criticism
- No rewrite unrelated code
- Findings from actual diff + rules read
- Match project conventions visible in codebase
- Fix map audience = **another agent**, not human

## References

| File | When |
| ---- | ---- |
| `references/review-fix-map.template.md` | Rejected/Blocked response body |
| `scripts/review_receipt.py` | List touched files; write receipt; Claude Code `Stop` hook |
| `references/e2e-spec-review.md` | E2E spec mode (Q8 generated specs) |
| `../ns-harness/references/artifact-layout.md` | Artifact paths |
| `mcp-gitlab-usage` | Posting internal review comments |
| `../ns-judge/SKILL.md` | Delivery proof after this skill returns `Approved` |
