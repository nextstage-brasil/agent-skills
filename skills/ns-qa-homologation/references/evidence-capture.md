# Evidence capture (Q6)

Every lane. Ledger + lanes: `execution-lanes.md`; browser tool capabilities: `browser-tools.md`.

| Step | Command |
| ---- | ------- |
| Capture | Tool writes raw file under `<run_dir>/raw/` (never directly into `evidence/`) |
| Normalize + hash + ledger | `python3 scripts/qa_evidence.py add --run-dir <run_dir> --profile docs/context/qa-profile.md --scenario S-<n> --kind <screenshot\|console\|network\|runner_video\|assertion> --file <raw> --label "<what it shows>" [--pii-masked <selector>]... --ledger <run_dir>/qa-ledger.json` |
| Verify + index | `python3 scripts/qa_evidence.py index --run-dir <run_dir> --ledger <run_dir>/qa-ledger.json` → `evidence/index.md` |

- Name `evidence/S-<n>-<seq>-<slug>.<ext>`; JUnit `results/<round>/<name>.xml` (before 0.9.0 also `results/<name>.xml`). Gate rejects other layouts.
- **PII** (closed by default): before each screenshot hide every profile `evidence.pii_fields` selector in DOM (script channel of tool); pass each masked (or absent) selector as `--pii-masked`. No OCR. Selector not masked, or `pii_fields` `[]` / absent → `pii_scrubbed: false` → withheld at Q9, kept locally (`publication.md`, `cleanup.md`). `none_on_screens` → `pii_scrubbed: true`.
- Kind outside `evidence.capture` → refused (`assertion` always allowed: not capture). Symlinks, unsafe labels, content not matching extension → refused (exit 2).
