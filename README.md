# JPM, GS, MS & WFC Point-in-Time FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements a cutoff-filtered corporate FP&A forecasting and variance prototype for **JPMorgan Chase (`JPM`)**, **Goldman Sachs (`GS`)**, **Morgan Stanley (`MS`)**, and **Wells Fargo (`WFC`)** (**US GAAP Peer Set**) using public **SEC EDGAR** (`10-K`/`10-Q`/`10-K/A`/`10-Q/A` XBRL Company Facts), **ALFRED** real-time macro vintages (`alfredgraph.csv` at 4 discrete snapshots), and a **manually curated `significant_items` table** sourced from `10-Q`/`10-K`/earnings disclosures.

Per-bank `FY25_PSEUDO_OOS` and `FY26_9P3_ROLLING` Excel Block 2 lines in `output/{JPM,GS,MS,WFC}_FY25_FY26_FPA_Model.xlsx` match DuckDB `forecast_runs` within **$0.5M** for `PCL` and `NET_INC` (**$1.0M** across all lines) when recalculated in LibreOffice.

---

## 2. 4-Bank Peer Comparison & Backtest Results (`JPM`, `GS`, `MS`, `WFC`)

All entity-year backtests are benchmarked against a **Naive Trailing-4Q Core Persistence** baseline (and `SPLY_CORE` in `model_benchmarks`).

### FY25 Actuals & FY24 / FY25 Core `BASE` vs. Naive Persistence

| Entity | FY25 Actual `NET_REV` ($M) | Eff Ratio (`NIE/NET_REV`) | Comp Ratio (`NIE_COMP/NET_REV`) | Credit Cost (`PCL/NET_REV`) | FY24 `BASE` Err | FY24 Naive Err | FY25 `BASE` Err | FY25 Naive Err |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 182,447.0 | 52.4% | 29.9% | 7.8% | -16.5% | -16.0% | -10.7% | -10.3% |
| **GS** | 58,283.0 | 64.4% | 32.4% | -1.9%* | -38.4% | -39.5% | -24.7% | -26.4% |
| **MS** | 70,645.0 | 68.4% | 41.4% | 0.5% | -25.0% | -26.4% | -29.1% | -30.7% |
| **WFC** | 83,699.0 | 65.5% | 43.3% | 4.4% | -17.6% | -9.1% | -11.0% | -6.7% |

*\*`GS` FY25 Credit Cost (`-1.9%`) reflects an unscreened Q4 '25 `PCL` of `-$2,123.0M` (reserve release); in `model_engine.py`, negative `base_pcl` is floored at `$0` in `BASE`/`BULL` and stressed at `2%` of `NET_REV` in `BEAR` so a downturn never books credit-loss gains.*

### FY25 Core Scenario Range vs. Naive Persistence (`NET_INC`, $M)

| Entity | FY25 `BEAR` ($M) | FY25 `BASE` ($M) | FY25 `BULL` ($M) | Naive Persistence ($M) | FY25 Reported Actual ($M) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 33,144.5 | 50,946.6 | 55,037.6 | 51,185.8 | 57,048.0 |
| **GS** | 6,686.5 | 12,926.1 | 14,698.4 | 12,647.0 | 17,176.0 |
| **MS** | 6,615.5 | 12,077.6 | 13,791.3 | 11,801.8 | 17,025.0 |
| **WFC** | 11,012.0 | 19,016.6 | 20,838.8 | 19,937.4 | 21,358.0 |

*Core-vs-Core comparison for JPM FY25 (stripping Q4 '25 `$2,200M` Apple Card provision net of 21% tax, `Core Actual = $58,786.0M`):* `BASE` Forecast (`$50,946.6M`) error is **`-13.3%`** vs. Naive (`$51,185.8M`) **`-12.9%`**.

### JPM FY25 Variance Bridge: Core Operational vs. One-Offs ($M)

| Bridge Component | Net Income Impact ($M) | Basis & Driver Diagnosis |
| :--- | ---: | :--- |
| `NII_VAR` | +2,159.0 | Core Actual `$95,443.0M` − Core `BASE` Fcst `$93,284.0M` |
| `NIR_VAR` | +12,660.7 | Fixed `3%` growth on ex-Visa Core baseline missed 2025 IB & Markets rebound |
| `NIE_COMP_VAR` | -2,659.0 | Actual compensation (`$54,487.0M`) − Core `BASE` Fcst (`$51,828.0M`) |
| `NIE_OTHER_VAR` | -2,038.0 | Actual non-comp (`$41,153.0M`) − Core `BASE` Fcst (`$39,115.0M`) |
| `PCL_VAR` | -777.4 | Ex-Apple-Card Core `PCL` (`$12,012.0M`) − Core `BASE` Fcst (`$11,234.6M`) |
| `TAX_VAR` | -1,505.8 | Core Tax (`$16,009.0M`) − Core `BASE` Fcst (`$14,503.2M`) |
| **Core Operational Miss** | **+7,839.4** | **Core Actual `$58,786.0M` − Core `BASE` Fcst `$50,946.6M`** |
| `ONE_OFF_VAR` | -1,738.0 | Q4 '25 `$2,200M` Apple Card provision net of 21% tax (`-$2,200M × 0.79`) |
| **Total Bridge** | **+6,101.4** | **Reported Actual `$57,048.0M` − Core `BASE` Fcst `$50,946.6M`** |

---

## 3. Excluded US Peers (Data Integrity Gates)

Two major US banks were probed against SEC EDGAR `companyfacts` and **excluded** rather than bypassing GAAP tie tests:

- **`BAC` (Bank of America, CIK `0000070858`):** Excluded because Q1 2023 `PCL` (`$931.0M` reported vs. `$797.0M` standard `us-gaap` tags in `companyfacts`) uses a custom `bac:` XBRL extension tag (`$134.0M` gap) not exposed by SEC EDGAR `companyfacts`.
- **`C` (Citigroup, CIK `0000831001`):** Excluded because `CIK0000831001.json` in `companyfacts` stops at `2025-12-31` (zero 2026 rows) and omits multi-tag HTM/AFS/HFS credit-loss components (`$41M–$188M/qtr` GAAP tie gap).

---

## 4. Architecture, Excel Parity & Governance (SR 26-2 Reference)

- **ALFRED Real-Time Vintages:** `src/ingest_fred.py` pulls `alfredgraph.csv` at `vintage_date` (`2023-12-31`, `2024-12-31`, `2025-12-31`, `2026-11-06`) over complete calendar quarters (`DFF` and `UNRATE` only). Note: October 2025 `UNRATE` (`2025-10-01`) was never published by BLS due to the Oct–Nov 2025 federal government shutdown, so Q4 '25 `UNRATE` averages Nov–Dec 2025 (`cnt = 2`).
- **Per-Bank Excel Live-Formula Workbooks (`output/JPM_FY25_FY26_FPA_Model.xlsx`, `output/GS_FY25_FY26_FPA_Model.xlsx`, `output/MS_FY25_FY26_FPA_Model.xlsx`):**
  - Generated via `python src/build_excel.py --entity ALL` (mirrors `pos_hist_pcl.median()` fallback for negative trailing `PCL` via static `MEDIAN_POS_PCL` inputs on `03_Drivers_Assumptions` without `_xlfn.` functions).
  - `FY25_PSEUDO_OOS` anchors reference PiT-isolated `*_V24` rows (`filing_date <= 2024-12-31`) on `02_Historical_Actuals` so post-2024 restatements cannot leak into the 2025 backtest.
  - `06_Checks` enforces `ISERROR` guards, GAAP/bridge ties, Block 1 & Block 2 NI plausibility (`$1B` floor for `JPM`, `$100M` for `GS`/`MS`), valid scenario selection, and tight per-driver bounds (`12` basic formula/bound checks; partial coverage).
  - `build_excel.py` exits non-zero if LibreOffice headless recalculation fails (unless `--allow-uncalculated` is passed), and exports formula-bar preview JSONs to `web/public/data/preview/{JPM,GS,MS}.json`.
- **Read-Only Web Formula-Bar Preview App (`web/`):**
  - Static Vite + React + TypeScript + Tailwind CSS app reading only pre-computed `web/public/data/*.json` and `web/public/data/preview/*.json` (zero client-side P&L or variance math).
  - Provides sheet tabs (`01_Exec_Summary`–`06_Checks`), a clickable formula bar with precedent chips and same-sheet highlighting, peer comparison with excluded `BAC`/`C` callouts, backtest leaderboard, additive NI variance bridge, and exact EDGAR links.
- **Governance Reference (Federal Reserve SR 26-2):** Uses **SR 26-2** (April 17, 2026, superseding SR 11-7) as a conceptual governance reference—not formal regulatory compliance.

---

## 5. Known Limitations & `UNSCREENED` Periods (v1)

1. **Manual Significant Items Curation & `UNSCREENED` Periods:** `significant_items` are manually curated from SEC filings/earnings releases.
   - **`MS` `UNSCREENED` periods:** `2022`, `2023 Q1–Q3`, `2024 Q2–Q4`, `2025`, `2026`.
   - **`WFC` `UNSCREENED` periods:** `2022`, `2023 Q1–Q3`, `2024 Q2–Q4`, `2025`, `2026`.
   - **`GS` `UNSCREENED` periods:** `2022`, `2024 Q2–Q4`, `2025`, `2026` (including Q4 '25 `PCL = -$2,123.0M`).
   - **`JPM`:** Manually reviewed for major items (`2023–2026`); not guaranteed exhaustive.
2. **US GAAP Consolidated Only (`JPM`, `GS`, `MS`, `WFC`):** `MS` uses `ProfitLoss` and `WFC` uses `IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest` for `NET_INC` to tie `PTI - TAX` (`NetIncomeLoss` excludes NCI). IFRS 9 (`HSBC`, `STAN`) files `data/ifrs/hsbc_quarterly.csv` and `data/ifrs/stan_quarterly.csv` are **v2 placeholder templates (0 populated rows)** — not active datasets.
3. **Un-calibrated Driver Coefficients:** `nii_rate_sens_per_pp` (`0.035` in `BULL`/`BEAR`, `0.0` in `BASE`) and `pcl_unrate_mult` (`0.35`) are heuristic parameters rather than balance-sheet repricing or ASC 326 vintage loss models.

---

## 6. Quickstart & Verification

```powershell
python src/db.py
python src/ingest_fred.py
python src/ingest_sec.py --entity ALL
python src/model_engine.py
python src/variance_bridge.py
python src/build_excel.py --entity ALL
python src/export_excel_preview.py --entity ALL
python src/export_web_json.py
pytest -v
cd web; pnpm install; pnpm run build
```
