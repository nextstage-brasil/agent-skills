# Q9 publication guards

Detail behind `publication.md`. All checks in `scripts/qa_publish_plan.py` (exit 2 = refused).

## `report.md` guard (preview)

Non-empty; no marker prefix `ns-qa:run=`. Run created by 0.7.0+ (`run.json` `skill_version`) → `report.md` = its rendering (`qa_report.py check`: slots aside, slot rules, balanced `<details>`; `report-rendering.md`). Headings `## 1.` and `## 8.` present (numbered heading: ATX = ≤ 3 spaces, 1–6 `#`, number (leading zeros ok), `.` or `)`; or setext = numbered line over `===`/`---`; fenced code / HTML comments never headings; missing → refused).

Everywhere **except title line** (first H1 before any numbered heading: issue text) **and the §2–§7 spans between first `## 1.` and first `## 8.`** (rest of title area, §1, §8, §9+, footer, out-of-order §2–§7 scanned), after normalization (entities decoded, NFKC, invisible chars + emphasis + link targets removed): **no** `x/10`, `x%` / `x percent` / `x por cento`, verdict line (`verdict:` / `veredito:` …) or verdict label in `en` or profile `language` (`templates/qa-report-i18n.json`; case-insensitive, except labels equal to scenario status word — `Blocked`, `Bloqueado` — case-sensitive), whatever value. Words merely containing label (`Prehomologated`) fine. Script summary block = single source of verdict, confidence, score; guard = safety net behind renderer.

## Below the bar

| Judge loop | Comment | Result status |
| ---------- | ------- | ------------- |
| `passed` | yes | yes |
| `ended_below_min` + answer `publish_anyway` | yes | no (preview Status row: none + reason) |
| `ended_below_min` + answer `publish_with_status` | yes | yes |
| `complement` | refused: run round | — |
| `blocked` (verdict Blocked, no actionable gap) | refused: Q10 outcome `blocked` | — |

Both answers L2+ only (`below_min_score` pause). Latest answer wins; new answer → `preview` again.

## Result status guard (`status-check`)

Issue status may change during run (person, newer run). Result status overwrites only side's `*_running`: QA issue `qa_running` (`--side qa`, default), dev issue `dev_running` (`--side dev`, profile sets `tracker.dev_result`).

1. Run created by 0.8.0+ and preview names status → `preview --current-status <label read from target>`; preview row `Current status` shows `current → new` for human.
2. After every comment part posted: read target status label again + every `ns-qa:run=` marker on target comments.
3. `qa_publish_plan.py status-check --run-dir … --profile … --side qa|dev --current-status <label> [--seen-run <run_id>]...` → `{side, set_status, reason, status}`; records `run.json` `publication.status_guard` (qa) / `dev_status_guard` (dev) `{current, decision set|skipped, reason, preview_sha256, at}`.
4. `set_status: true` → `set_issue_status`. `false` → no status call; reason in chat; comment stays.

| Decision | When |
| -------- | ---- |
| `skipped` | side's `*_running` label unknown; current ≠ that label (changed since Q1); `--seen-run` id of same dev issue with later timestamp |
| `set` | current = side's `*_running` and no newer run |

`record --state published` with side's preview status, no `status-check` of that side on this approved preview → refused (qa: runs 0.8.0+; dev: always). `publish.json` `status_applied` / `dev_status_applied` = guard decisions.

## Partial publication

MCP cannot edit notes. Part k fails after parts 1..k-1 posted:

1. `record --state partial --published-part 1 … --published-part <k-1>` → `run.json` `publication.published_parts [{part, sha256 of body, at}]`. Outcome `partial` replaceable (Q9 not passed).
2. Fix cause; `preview` again. Any posted part whose body changed → refused: keep its text (change only unposted parts, or post correction comment after run).
3. Approve → payload → publish: marker skip (`publication.md` step 4.1) leaves posted parts alone → `record --state published`.

`--published-part` without `--state partial` → refused; part outside 1..N → refused.

## Batch size

`tracker.attachments.max_per_comment` 1–10 (schema maximum = MCP limit). Above → profile invalid.
