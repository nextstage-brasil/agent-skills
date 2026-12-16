# Report rendering

`report.md` rendered by script from run artifacts; agent writes only narrative slots. L0: after Q4. L1+: after Q7b (loop `passed` or answered pause). L2+: comment body (`publication.md`). Labels per profile `language`: `templates/qa-report-i18n.json` (`en`, `pt-BR`; other tag → `en` + `--check-profile` warning).

## Commands

| Step | Command |
| ---- | ------- |
| Render | `python3 scripts/qa_report.py render --run-dir <run_dir> --profile docs/context/qa-profile.md` → `report.md`; existing slot text kept; prints `slots`, `empty_slots` |
| Fill slots | Edit text between slot markers only |
| Check | `python3 scripts/qa_report.py check --run-dir <run_dir> --profile docs/context/qa-profile.md` (Q9 `preview` runs it for runs with `skill_version` ≥ 0.7.0) |
| After Q10 (L1) | `render --cleanup-plan <run_dir>/cleanup-plan.json` → §8 kept resources (`cleanup.md`) |

Exit 0 done · 2 refused (ledger gate, `verdict.json` / `qa-judgment.json` stale vs ledger, profile changed since Q0, check failed) · 3 invalid input.

Inputs: `run.json`, `acceptance.yml`, `plan.yml`, profile; L1+: `qa-ledger.json` (Q6 gate), `verdict.json`, `qa-judgment.json` (`ledger_fingerprint` = ledger); optional `env.json` (`data[]` refs; entry `scenarios` list limits it to those scenarios), `commit-ancestry.json`. Never write report by hand; artifact wrong → fix artifact, re-render.

## Slots

`<!-- slot:<name> -->` … `<!-- /slot:<name> -->`. Empty slot = markers only (allowed).

| Slot | Where | Content |
| ---- | ----- | ------- |
| `conclusion` | §1 | What run establishes + what it does not; context script cannot know |
| `card-note:S-<n>` | §2 failure card | Extra observation for that failure |

Rules (`check`): one line, ≤ 300 characters, no `<`, no heading, no `ns-qa:run=`. `conclusion` also: no digit, no verdict label (`en` + profile language). Unknown or duplicate slot → refused. Text outside slots ≠ rendering → refused (line number given).

## Tree

Headings `## 1.` … `## 8.` stay real headings (publication guard). Body detail in `<details>` (blank line after `</summary>` and before `</details>`, no indentation: GitLab). Free text HTML-escaped. Raw enum values only in §7; elsewhere labels.

| § | Title (+ counts) | Content |
| - | ---------------- | ------- |
| 1 | Summary | L1: summary block (verdict + meaning, confidence, test completeness, loop). Counts: criteria proven of total · product defects · environment problems. Next action per role (Dev: fix ids · QA: re-check ids). Issue lines: "n/n covered" (`issue-lines.json`), or free-text note (`checklist: false`). Level downgrade + caps. `conclusion` slot. L0: plan counts, "not executed" |
| 2 | Failures and blockers (N) | Run-level `blocked_reasons`, then one open `<details>` card per `fail` / `blocked` / `flaky` scenario: criteria (+ criticality), where (`entry`), test data (`env.json` refs), steps, expected (AC text + `expect`), got (browser: last unmet assertion record `observed` + source; else last ledger `failure`), why (`blocked_reason`), rerun command (runner lane + `spec`; tag `@S-n`, `@<iid>:S-n` in 0.9.0–0.12.x runs; whole spec when its declared entry lists `cases`), reproduced (failed runs of total; "environment healthy" when every failed run had health `ok`), probable cause (triage label), browser cross-check (when recorded); `card-note` slot; spec fix diffs (collapsed, ≤ 60 lines, redacted); nested Evidence + Technical details |
| 3 | Acceptance criteria (n · k proven) | Table AC · text · result · criticality · source; one `<details>` per AC: covering scenarios + status, assumption |
| 4 | What was tested (m) | Counts per status; Passed table; Not executed table (`not_run_reason`). L0: planned scenarios (data, existing coverage, automate) |
| 5 | Evidence (x screenshots) | Local folder; not publishable list; one `<details>` per scenario: kind, file, sha256 prefix, personal data masked |
| 6 | Affected screens and APIs (k) | Area · change (direct / indirect label) · verified by; raw ids. File list stays in local `impact.md` |
| 7 | Technical details | Collapsed: environment + commit proof (MR commit vs deployed: same / n ahead / not proven, MR files changed after it, E2E commit), issues + MR, run metadata (levels, caps, profile sha256, skill version, browser tools), plan details (waivers, existing coverage), verdict details (reasons, caps, `missing_for_100`, blocked ratio, mocked, judge loop, `missing_for_10` reasons), raw ids + triage history, runner rounds (round, target URL, specs, reused / assertion check), findings, glossary |
| 8 | Test completeness and next steps | Next steps = actionable gaps (dimension · ref); score breakdown (weight, ratio, points); what is missing for 10 (actionable / not); complement rounds; L1 after Q10: kept resources |

§1 + §8 never hold score `x/10`, percentage or verdict label at L2+ (summary block prepended by `qa_publish_plan.py` = single source) → renderer keeps gap reasons in §7.

## Failure card fields

| Field | Source | Written at |
| ----- | ------ | ---------- |
| `entry`, `steps[]`, `expect` | `plan.yml` scenario | Q4 (required when `run.json` `skill_version` ≥ 0.7.0) |
| `failure` | ledger history run | Runner: `junit_to_ledger.py` (first message line of failed case, secrets + e-mails redacted, ≤ 300). Browser: agent writes observed text. Required on failed runs when `skill_version` ≥ 0.7.0 |
| `spec` | ledger history run | `junit_to_ledger.py` (`file` attribute of case or nearest suite; relative, no `..`) |

`--check-ledger` re-derives `failure` + `spec` from cited JUnit: hand edits refused.
