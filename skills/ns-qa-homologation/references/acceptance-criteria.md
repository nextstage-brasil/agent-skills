# Q2 Acceptance criteria

Turn intake into testable `AC-n` with criticality + origin. Output `<run_dir>/acceptance.yml` (shape: `../templates/qa-acceptance.schema.json`). Missing ACs: derive + mark, then the human confirms before anything runs (Criteria confirmation).

## Sources (priority)

Issue = source of truth. Dev handoff never widens or narrows scope alone.

| # | Source | `source` |
| - | ------ | -------- |
| 1 | Issue description AC section / checklist (`issue-lines.json` lines `L-n`, Q1) | `issue` |
| 2 | Human comments amending scope (intake) — later comment wins; cite it | `issue` |
| 3 | Version requirements when issue maps to a version: `docs/versions/<version_san>/sdd/requirements.md` `#### Acceptance criteria:` | `issue` |
| 4 | AC synthesis of `ns-execution-gitlab-issue` (`--ac-file`: checkbox lines under `#### Acceptance criteria:`) | `issue` |
| 5 | Dev handoff `<run_dir>/dev-handoff.md` (Q1 `handoff.json`: local file or `ns-dev:handoff` comment; `stale` still usable) — reuse its `AC-n` id when text matches an AC from 1–4 or 6; verify steps = hints only; criticality suffix = hint, QA may re-rate | as matched AC; handoff-only AC → `derived` (`assumption`: from dev handoff) |
| 6 | Project documents that state expected behavior: PRD, specs, README, `docs/**`, feature files. Search before row 7; list what was read in `documents_searched` | `issue` |
| 7 | Issue intent + bug "expected vs actual" when 1–6 silent | `derived` |

**MR diff is not a source.** It tells where to look (surfaces, data, states), never what is correct: a criterion read off the code passes by construction. Behavior seen only in the diff → `derived` AC, `assumption` phrased as the open question ("diff does X; nobody asked for it in writing").

Same behavior in two sources → one AC; `origin` cites both.

## Issue line completeness

`issue-lines.json` (Q1, `intake.md`) lists every checklist item + list item under a criteria heading of the description. Run created by 0.8.0+, lines present → `--check-plan` requires:

- every `L-n` in ≥ 1 AC `issue_lines`, or in top-level `excluded_lines` `{line, reason, cited_comment?}` (scope removed by a comment, duplicate, not testable) — never both;
- `issue_lines` only on `source: issue` ACs (derived AC citing the issue = error);
- `source: issue` AC without `issue_lines` → `origin` or `source_quote` names its source (comment, requirements, synthesis).

No lines (free-text issue) → no completeness check; ACs from rows 2–7 as usual.

## Origin proof (runs created by 0.14.0+)

`source: issue` AC = `issue_lines`, or `source_quote: {file, text}`: verbatim excerpt (≥ 12 chars, whitespace/case ignored) that states the criterion. `file`:

- run dir: `issue-description.md`; `issue-comments.json` (QA reports + dev handoffs ignored);
- repo: document (`.md .mdx .txt .rst .adoc .feature`) that existed before this run. Refused: source code, `docs/qa/`, symlink, path outside repo.

No quote to give → nobody wrote it → `derived`. `derived` / `confirmed` never cite either field.

## Criteria confirmation (runs created by 0.14.0+, effective ≥ L1)

`python3 scripts/qa_run.py criteria --run-dir <run_dir> --profile <md>` checks origins, then asks when:

- no AC is documented (`issue_lines`, or quote from a comment / project document). Quote of the free-text description alone names the subject, not the expected result → still asks; or
- any `critical` / `high` AC is inferred.

`needed: true` → `criteria.md` + open pause `criteria_approval`: show the file verbatim, wait (bridge mode: `PAUSED: criteria_approval <criteria.md>`). `documents_searched` required then (`[]` = none exist). Medium/low inferred ACs beside documented ones → no pause, half credit.

Record the human's reply: `… criteria … --answer <a> --answer-text "<verbatim>"`.

| Answer | Effect |
| ------ | ------ |
| `approve` | Exactly the list shown (hash of id + text + criticality); `derived` → `confirmed` (script writes it): full credit, no cap |
| `adjust` | Edit `acceptance.yml`, run `criteria` again: new list, new confirmation |
| `plan_only` | Effective L0: plan report, no execution, no verdict. Status set at Q1 stays `*_running`: tell the human |
| `stop` | Run ends incomplete |

Criteria changed after `approve` (Q4, Q6, Q7 gates re-check) → `confirmed` back to `derived`, ask again. Correction in free words = `adjust`, never `approve`. Request text ("homologate it", "just go") is not an answer.

## Rules

- One observable behavior per AC. Split compound ("save and notify" → 2 ACs).
- Ids `AC-1..n` in source order; stable across resumed runs.
- `text`: expected behavior as observable outcome (screen/API/data), not implementation.
- Bug report: AC = expected behavior + "defect no longer reproduces" with original steps.
- `ambiguity: ambiguous` when wording admits >1 test outcome. Pick most literal reading → `assumption`.
- `source: derived` or `ambiguity: ambiguous` → `assumption` REQUIRED (gate checks).
- Derived **critical** AC (runs before 0.14.0) → verdict cap With reservations (`verdict-rubric.md`); report names the assumption.
- Do not invent product rules absent from all sources. No evidence → no AC; note gap in report §7.

## Criticality

| Level | Use when failure means |
| ----- | ---------------------- |
| `critical` | Core flow blocked, data loss/corruption, money, security, permissions |
| `high` | Main path of the change wrong |
| `medium` | Secondary path, edge case, recoverable error |
| `low` | Copy, cosmetic, non-blocking UX |

Weights (verdict confidence, judge coverage/depth): profile `verdict.criticality_weights`.

## Shape

```yaml
acceptance_version: 1
issue: <group/project>#<iid>
criteria:
  - id: AC-1
    text: "<observable expected behavior>"
    source: issue            # issue | derived (confirmed: written by qa_run.py criteria only)
    criticality: critical    # critical | high | medium | low
    ambiguity: clear         # clear | ambiguous
    origin: "<issue section / comment / file>"
    issue_lines: [L-1]       # issue-lines.json ids this AC tests
  - id: AC-2
    text: "<observable expected behavior>"
    source: derived
    criticality: medium
    ambiguity: clear
    assumption: "<what was assumed and why>"
  - id: AC-3
    text: "<observable expected behavior>"
    source: issue
    criticality: high
    ambiguity: clear
    source_quote: { file: docs/<document>.md, text: "<verbatim excerpt>" }
documents_searched: [README.md, docs/<document>.md]
excluded_lines:              # issue lines with no AC
  - { line: L-2, reason: "<why>", cited_comment: "<author, date>" }
```

YAML subset: `profile-schema.md` → YAML subset. Quote any `text` containing `: ` or `#`.

## Gate

Q2: schema + origin proof + confirmation (`qa_run.py phase --set Q2`). Unique ids + assumptions + issue line completeness: with plan, `qa_gate.py --check-plan <run_dir>` (Q4).
