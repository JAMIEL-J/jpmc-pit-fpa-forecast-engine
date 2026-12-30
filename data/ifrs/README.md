# IFRS 9 Manual IR Data-Pack Sourcing (`HSBC` & `STAN`) — **v2 Placeholder Templates (0 Populated Rows)**

> **Status (v1):** `hsbc_quarterly.csv` and `stan_quarterly.csv` are **v2 placeholder templates (0 populated rows)** and are **not** active populated datasets. Only US GAAP peers (`JPM`, `GS`, `MS`) are ingested in v1.

## Why IFRS 9 Banks Are Not Auto-Fetched via SEC `companyfacts`
- **Standard Chartered (`STAN`):** Listed on LSE / HKEX (not an SEC `10-K`/`10-Q` filer), so it does not file in SEC EDGAR `companyfacts`.
- **HSBC (`HSBC`):** Files Form `20-F` (IFRS taxonomy, annual) with the SEC and publishes quarterly results via LSE/HKEX IR Data Packs rather than standardized quarterly US-GAAP `10-Q` XBRL `companyfacts`.
- To avoid brittle PDF scraping and preserve strict Point-in-Time (`filing_date`) and `source_url` provenance, IFRS 9 actuals are designed for future (v2) ingestion from validated CSV templates populated directly from official Investor Relations (IR) Data Packs and Form `20-F` releases.

## Planned v2 Workflow & Update Cadence
1. **Quarterly Cadence:** Upon each bank's Q1/H1/Q3/FY IR Data Pack release, transcribe consolidated USD ($M) figures into `hsbc_quarterly.csv` or `stan_quarterly.csv` (currently header-only v2 placeholder templates with 0 populated rows) with the exact `filing_date` (public release date) and `source_url`.
2. **ECL Stage Integrity:** Populate `ECL_STAGE1`, `ECL_STAGE2`, `ECL_STAGE3`, and `ECL_TOTAL` (Stage 1: 12-month ECL; Stage 2 & 3: lifetime ECL under IFRS 9).
3. **FX Translation:** Both HSBC and Standard Chartered report in `USD`. Document any constant-currency vs. reported FX notes in `fx_translation_note`.
4. **Ingest & Validate:** Run `python src/ingest_ifrs_csv.py` to enforce arithmetic ties (`±$1.5M`) before upserting into `output/jpmc_fpa.duckdb`.
