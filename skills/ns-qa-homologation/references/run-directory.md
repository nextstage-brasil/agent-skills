# Run directory

`evidence.dir` from profile (default `docs/qa/{run_id}`, gitignored, never versioned). `run_id` = `<dev iid>-<UTC YYYYMMDDTHHMMZ>`.

| File | Phase | Content |
| ---- | ----- | ------- |
| `run.json` | Q0 | Manifest `../templates/qa-run.schema.json`: `run_id`, `skill_version` (this skill's `metadata.version`), issues, level (declared/effective/caps), `profile_sha256`, `env_cache_sha256` (`auto`: recipe pin), provider (+ `auto` `rediscover`), `phase` (last gate passed), `phases[]`, `mr` (Q1 pin), `created_resources[]` (registered at creation; worktree `repo_root`), `checkpoints[]`, `pauses[]` (resolved: `answer` + `answer_text` verbatim, 0.12.0+), `publication` (Q9 approvals + outcome), `superseded` |
| `intake.md`, `issue-description.md`, `issue-lines.json`, `issue-comments.json`, `handoff.json` (+ `dev-handoff.md`), `status-guard.json` | Q1 | `intake.md`, `status-cycle.md` |
| `acceptance.yml`, `criteria.md` (asked of the human, 0.14.0+) | Q2 | `acceptance-criteria.md` |
| `impact.md`, `diff-plan.json` | Q3 | `impact-mapping.md` |
| `plan.yml` | Q4 | `test-design.md` |
| `env.json`, `env/<command>-<n>.json` | Q5 | `environment.md`, `qa-env-contract.md` |
| `qa-ledger.json`, `results/<round>/*.xml`, `runner/*.json`, `evidence/` (+ `index.md`), `raw/` (+ `raw/spec-fix/`, runner logs `raw/runner-<dir>-run-<n>.log`) | Q6 | `execution-lanes.md`, `evidence-capture.md`, `runner-rounds.md`, `failure-triage.md` |
| `verdict.json` | Q7 | `verdict-rubric.md` |
| `qa-judgment.json`; ledger `adherence`, `judge_rounds` | Q7b | `homologation-judge.md` |
| `report.md` | after Q4 (L0) / Q7b | `scripts/qa_report.py render` + agent slots: `report-rendering.md` (L2+: comment body) |
| `automation/run-<k>/`, `automation/mr.md`; `run.json` `automation` | Q8 | `automation-handoff.md` |
| `preview.md`, `publish.json`, `publish-payload.md` (offline) | Q9 | `publication.md` |
| `cleanup-plan.json`; profile `cleanup.log` (shared, append-only) | Q10 | Plan + one log line per run: `cleanup.md` |
