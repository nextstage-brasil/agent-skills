# Unknowns register — {version_san}

**Version:** `{version_san}`
**Date:** {ISO date}

> Critical unknowns must be 0 before Specify, unless a recorded waiver marks them accepted-with-risk.

## Open unknowns

| ID | Category | Detector | Severity | Question | Blocking? |
| -- | -------- | -------- | -------- | -------- | --------- |
| U1 | {category from clarify-strict} | D1 \| D2 \| D3 \| D4 | critical \| major \| minor | {question} | yes \| no |

## Waived / accepted-with-risk

| ID | Category | Waiver text (quote) | Accepted by | Date |
| -- | -------- | ------------------- | ----------- | ---- |
| W1 | | {verbatim human skip / accept} | {who} | {date} |

## Closed this session

| ID | Resolution | Evidence |
| -- | ---------- | -------- |
| U1 | answered \| assumed (see clarify-contract) \| waived | {pointer} |

## Reused-path evidence (D4)

One row for each D4 hit (`clarify-strict.md` D4). Severity and exemptions: `clarify-strict.md` D4 + Criticality. **Files opened** may be the evidence path already recorded on a Capability coupling row (`clarify-strict.md` D4 recorded coupling). That citation is the open. Do not re-read the path.

| Criterion | Path claim | Files opened | Current behavior | Survives? | Unknown ID |
| --------- | ---------- | ------------ | ---------------- | --------- | ---------- |
| {acceptance or criterion} | {same / existing / reuse claim} | {repo paths opened} | {what that code does now} | yes \| no \| unknown | {U-id, or — if none} |

## Counts

- Critical open: {n}
- Major open: {n}
- Waived critical: {n}
- D4 rows missing: {n}
