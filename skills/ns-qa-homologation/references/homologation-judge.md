# Q7b Homologation judge

Score 0–10 of **homologation itself**: can verdict be trusted? Verdict judges product (Q7); this judges test work. Script dominates; only LLM part = scenario ↔ AC adherence, recorded in ledger before script runs (same session). Engine: `scripts/qa_judge_rules.py`; CLI `scripts/qa_judge.py`.

## 1. Adherence (agent)

Per executed scenario (`pass`/`fail`/`flaky`) × each AC in `covers`: do steps + evidence really show that AC's behavior? Append to ledger `adherence[]` `{scenario, ac, adherent, reason, cites}` — reason always. `adherent: true` → `cites` ≥ 1 (required for runs created by 0.8.0+; checked whenever present):

| `kind` | `ref` | Check |
| ------ | ----- | ----- |
| `junit_case` | JUnit file or round of this scenario | test case tagged `@S-n` + `@AC-n` (0.9.0–0.12.x: `@<iid>:S-n` + `@<iid>:AC-n`; 0.13.0+: from declared spec, or title in its `cases`) (gate) |
| `spec_line` | `<spec path>:<line>` | path = `spec` this scenario ran (gate); file in run's E2E worktree (else `e2e_root`); line asserts (`expect(`, `.should(`, `assert…`, `.toHave…(`, `.toBe…(`) (`qa_judge.py`) |
| `evidence` | capture of this scenario (non-JUnit, non-assertion) | listed in scenario `evidence` (gate) |
| `assertion` | assertion record of this scenario | listed in scenario `evidence`, `match: true` (gate) |

Cite what proves AC behavior, not only that scenario ran. Non-adherent = scenario leaves that AC (coverage, depth, impact) + appears in `missing_for_10`. `--check-ledger` rejects: duplicate pair, unknown scenario, AC not in `covers`, decision on non-executed scenario.

## 2. Score

`python3 scripts/qa_judge.py --run-dir <run_dir> --profile docs/context/qa-profile.md [--repo .]` → `<run_dir>/qa-judgment.json` (`../templates/qa-judgment.schema.json`). Needs `run.json` valid with `profile_sha256` = current profile (mid-run policy edit → exit 2), ledger passing `--check-ledger`, `plan.yml`, every adherence pair (missing → exit 2 per pair).

Score = Σ weight × ratio, rounded half up to 2 decimals. Weights `judge.weights` (default coverage 3 · depth 2 · impact 1.5 · evidence 1.5 · data_realism 1 · stability 1; sum 10). "Adherent" = executed + adherence true.

| Dimension | Ratio |
| --------- | ----- |
| `coverage` | Σ AC weight × (≥1 adherent scenario) / Σ AC weight (`verdict.criticality_weights`) |
| `depth` | Σ AC weight × (required types with adherent scenario / required) / Σ weight. Required = `test-design.md` minimum (critical/high: positive + negative + business_rule; medium/low: positive). Waived type = missing |
| `impact` | `plan.yml` areas with ≥1 scenario adherent to one of its ACs / areas. No area (no diff) = 1 |
| `evidence` | Executed scenarios with every screenshot `pii_scrubbed` and (browser lane) tool lacking none of `console`/`network` that `evidence.capture` asks / executed |
| `data_realism` | Mean over executed: `real` 1 · `db_fixture` 0.5 · `response_intercept` 0 (never caps verdict, costs here) |
| `stability` | Mean over executed: `flaky` 0 · passed after ≥1 `spec_fix` run 0.5 · else 1 |

No executed scenario → evidence / data_realism / stability = 0. Machine evidence + hashes already enforced by ledger gate. Upload status is outside judge: Q7b precedes Q9; failed upload shows as Q9 reservation + `evidence_upload: partial`.

## 3. Missing for 10

`missing_for_10[]` `{dimension, ref, reason, actionable}` — every point lost.

| Actionable (round can close it) | Not actionable |
| --------------------------------- | -------------- |
| AC / type / area with `not_run` or non-adherent scenario, or no scenario of that type | Covering scenario(s) `blocked` (cap exhausted, no browser tool, interrupted) |
| Screenshot not PII-masked (re-capture) | Type waived in `plan.yml` |
| Mocked data without `mock_reason` | Mocked data with ledger scenario `mock_reason` (real data impossible) |
| | Flaky; spec fixes used; browser tool lacks capture capability |
| | Any gap while ledger `blocked_reasons` non-empty (verdict Blocked) |

## 4. Completion loop

`loop.state`, first match:

| State | When | Do |
| ----- | ---- | -- |
| `blocked` | verdict Blocked (Q7) and no actionable gap | No pause, nothing published; Q10 outcome `blocked` |
| `passed` | score ≥ `judge.min_score` (default 8.5) and every AC has ≥ 1 executed adherent scenario | Q7b `passed` |
| `ended_below_min` | no actionable gap, **or** last round raised no score | `below_min_score` pause (below), every level |
| `complement` | else | Round: Q4 plan **only** actionable gaps → Q5 (seed if needed) → Q6 → Q7 `--verdict` → adherence for new scenarios → `qa_judge.py --record-round [--added <gap item>]...` |

Score ≥ min with AC lacking executed adherent scenario never passes: only its coverage gaps count as actionable; reason opens `AC-x without an executed adherent scenario (score N >= min not enough)`.

Rounds follow checkpoint + stall rules (`failure-triage.md`). `--record-round` appends ledger `judge_rounds` `{round, score_before, score_after, added[, resume]}` (`added` default = scenario ids new since last judgment). `qa-judgment.json` stores sha256 of `judge_rounds` + `adherence` + ledger fingerprint. Script refuses: `judge_rounds` differing from previous judgment's (hand edit) or present without previous judgment; with `--record-round`: no previous judgment, previous `passed`, nothing changed, nothing added, previous `ended_below_min` without human `continue` (then `resume: true`); without it: ledger or adherence changed since last judgment. Interrupted `--record-round` (ledger round written, judgment not): re-run (with or without `--record-round`) → script checks ledger holds exactly that one valid round over previous judgment, then writes judgment only. Ledger gate: round numbers 1..n, `score_before` = previous `score_after`, round without gain is last unless next has `resume: true`.

**`below_min_score` pause (every level, `ended_below_min`):** publish nothing (no comment, no status). `run.json` pause `{reason: below_min_score, phase: Q7b}`; show score, rounds, remaining gaps; wait indefinitely; delete nothing (Q10 `paused`). Q7b passes only after answer allowing it:

| Answer | Effect |
| ------ | ------ |
| `publish_anyway` | L2+ only (`--check-run` rejects at L1): Q7b `passed` (note); Q9 posts comment, **no** result status |
| `publish_with_status` | L2+ only: as `publish_anyway` + result status (`publication-guards.md`) |
| `continue` | Human names fix → round with `resume: true` |
| `stop` | End without publishing; run incomplete (Q10 `incomplete`, keep all) |

L1 below min: `continue` or `stop` only → never full success; Q10 keeps all. Cleanup planner proves Q7b from `qa-judgment.json` beside `run.json` (same `run_id`, equal to recomputation with pinned profile): `passed`, or `ended_below_min` + latest answer `publish_anyway` / `publish_with_status`. Loop `blocked` → only outcome `blocked`.

`qa_publish_plan.py` refuses any preview below `min_score` without latest `below_min_score` answer `publish_anyway` / `publish_with_status`, and while `loop.state` = `complement` / `blocked`.

## 5. Report

Score, per-dimension points, rounds (before → after, added), `missing_for_10` split actionable / not, mocked scenarios → report §8 (+ published comment at L2+).
