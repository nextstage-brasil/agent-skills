# Q7b Judge + report

Effective ≥ L1. Out: `qa-judgment.json`, ledger `adherence` + `judge_rounds`, `report.md`. Detail: `../homologation-judge.md`, `../report-rendering.md`.

1. Per executed scenario × covered AC: ledger `adherence[]` `{scenario, ac, adherent, reason, cites}`; `adherent: true` → ≥ 1 cite.
2. `python3 scripts/qa_judge.py --run-dir <run_dir> --profile <md>` → `loop.state`:
   - `passed` → step 3.
   - `complement` → round on actionable gaps only: Q4 → Q5 → Q6 → Q7 → adherence → `qa_judge.py --record-round [--added <item>]...`; each phase recorded passed again.
   - `blocked` (verdict Blocked, no actionable gap) → no pause, no publication; step 3, then Q10 `blocked`.
   - `ended_below_min` (any level) → `below_min_score` pause; nothing published or deleted. L1 answers `continue` / `stop` only.
3. `python3 scripts/qa_report.py render --run-dir <run_dir> --profile <md>` → fill slots `conclusion`, `card-note:S-<n>` → `qa_report.py check`. L1: report local, no comment, no status beyond Q1.

Exit: `qa_run.py phase --set Q7b --state passed` (judgment = recomputation; `passed`, or `ended_below_min` + answer `publish_anyway` / `publish_with_status`).
