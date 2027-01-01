# Contributing

Thanks for taking a look at this project. Contributions are welcome, especially around new bank parsers, cleaner XBRL/IFRS tag mappings, and tie-out checks.

## Rules That Matter

1. **No fabricated data.** If a bank does not disclose a line quarterly, store `NULL` and document why. Never default missing disclosures to `0`.
2. **Keep regimes separated.** US GAAP (`CECL`) and IFRS 9 (`ECL`) have different provisioning rules. Native GBP banks (`BCS`, `LYG`, `NWG`) stay in GBP until translated via FRED `DEXUSUK` (quarterly average for P&L flows, quarter-end spot for balance-sheet stocks).
3. **Pass the tie-out gates.** Every PR touching ingestion, models, or Excel generation must pass `pytest -v`.

## Local Setup

```bash
pip install -r requirements.txt
pytest -v

cd web
pnpm install
pnpm run build
```

## Opening a PR

- Keep PRs scoped to one bank, parser fix, or UI change.
- If you add a new bank or quarter, include the exact SEC EDGAR accession number or official IR Data Pack link in your commit or PR description.
- Run `python src/check_cutoff_ready.py` before proposing a cutoff update in `src/config.py`.
