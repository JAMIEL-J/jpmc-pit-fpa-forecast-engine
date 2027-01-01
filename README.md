# 11-Bank G-SIB Point-in-Time FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements a cutoff-filtered corporate FP&A forecasting and variance prototype for **11 G-SIB peers** — the **US Big-6** (**`JPM`**, **`BAC`**, **`C`**, **`WFC`**, **`GS`**, **`MS`**; `US_GAAP` / CECL) plus **5 UK IFRS 9 peers** (**`HSBC`**, **`STAN`** in USD; **`BCS`**, **`NWG`**, **`LYG`** in GBP translated to USD via FRED `DEXUSUK`) — using public **SEC EDGAR** (`10-K`/`10-Q`/`10-K/A`/`10-Q/A` XBRL Company Facts plus `FilingSummary.xml` / `R*.htm` fallback for `BAC` and `C`, and Form `6-K` IMS HTML for `LYG`), official IR Excel Data Packs (`HSBC`, `STAN`, `BCS`, `NWG`), **ALFRED** real-time macro vintages (`16` quarterly vintages from `2023-03-31` to `2026-11-06`: `18,164` `DFF` rows, `578` `UNRATE` rows, plus `DEXUSUK` FX), and a **manually curated `significant_items` table** sourced from `10-Q`/`10-K`/earnings disclosures.

Per-bank `FY25_PSEUDO_OOS` and `FY26_9P3_ROLLING` Excel Block 2 lines in all **11** `output/*_FY25_FY26_FPA_Model.xlsx` workbooks match DuckDB `forecast_runs` within **`$0.00005M`** for `PCL` and `NET_INC` (test gate `<= $0.5M`, `$1.0M` across all lines) when recalculated in LibreOffice.

---

## 2. 6-Bank Peer Comparison & Backtest Results (`JPM`, `BAC`, `C`, `WFC`, `GS`, `MS`)

All entity-year backtests are benchmarked against a **Naive Trailing-4Q Core Persistence** baseline (and `SPLY_CORE` in `model_benchmarks`).

### FY25 Actuals & FY24 / FY25 Core `BASE` vs. Naive Persistence

| Entity | FY25 Actual `NET_REV` ($M) | Eff Ratio (`NIE/NET_REV`) | Comp Ratio (`NIE_COMP/NET_REV`) | Credit Cost (`PCL/NET_REV`) | FY24 `BASE` Err | FY24 Naive Err | FY25 `BASE` Err | FY25 Naive Err |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 182,447.0 | 52.4% | 29.9% | 7.8% | -16.5% | -16.0% | -10.7% | -10.3% |
| **BAC** | 113,097.0 | 61.7% | 37.4% | 5.0% | -0.5% | +13.1% | -25.7% | -15.4% |
| **C** | 85,225.0 | 64.7% | 34.8% | 12.0% | +1.9% | +6.9% | -36.8% | -33.0% |
| **WFC** | 83,699.0 | 65.5% | 43.3% | 4.4% | -17.6% | -9.1% | -11.0% | -6.7% |
| **GS** | 58,283.0 | 64.4% | 32.4% | -1.9%* | -38.4% | -39.5% | -24.7% | -26.4% |
| **MS** | 70,645.0 | 68.4% | 41.4% | 0.5% | -25.0% | -26.4% | -29.1% | -30.7% |

*\*`GS` FY25 Credit Cost (`-1.9%`) reflects the reported Q4 '25 `PCL` of `-$2,123.0M`, driven by the disclosed **`-$2,480.0M` Apple Card transition reserve release** (offset by a `-$2,260.0M` `NIR` portfolio markdown/termination obligation, FY25 10-K `0000886982-26-000091`). Both items are now screened in `significant_items`, bringing Core Q4 '25 `PCL` to `+$357.0M`. `C` FY25 `BEAR` `NET_INC = -$1,869.1M` reflects a stressed `BEAR PCL = $21,178.7M` under the `+2.5pp UNRATE` shock on Citigroup's card-heavy credit cost base (`12.0%` of revenue).*

### FY25 Core Scenario Range vs. Naive Persistence (`NET_INC`, $M)

| Entity | FY25 `BEAR` ($M) | FY25 `BASE` ($M) | FY25 `BULL` ($M) | Naive Persistence ($M) | FY25 Reported Actual ($M) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 33,144.5 | 50,946.6 | 55,037.6 | 51,185.8 | 57,048.0 |
| **BAC** | 12,679.0 | 22,675.5 | 24,982.3 | 25,823.0 | 30,509.0 |
| **C** | -1,869.1 | 9,135.3 | 11,094.9 | 9,679.3 | 14,455.0 |
| **WFC** | 11,012.0 | 19,016.6 | 20,838.8 | 19,937.4 | 21,358.0 |
| **GS** | 6,686.5 | 12,926.1 | 14,698.4 | 12,647.0 | 17,176.0 |
| **MS** | 6,615.5 | 12,077.6 | 13,791.3 | 11,801.8 | 17,025.0 |

### UK / IFRS 9 Peers — FY25 Scenario Range vs. Naive Persistence (`NET_INC`, $M, `IFRS_9` / USD)

| Entity | FY25 `BEAR` ($M) | FY25 `BASE` ($M) | FY25 `BULL` ($M) | Naive Persistence ($M) | FY25 Reported Actual ($M) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **HSBC** | 16,734.7 | 24,704.2 | 26,770.3 | 24,636.0 | 23,131.0 |
| **STAN** | 3,000.0 | 4,711.7 | 5,171.9 | 4,454.0 | 5,097.0 |
| **BCS** | 2,217.4 | 6,622.6 | 7,664.0 | 6,736.7 | 9,489.8 |
| **NWG** | 4,494.5 | 5,887.5 | 6,226.4 | 6,001.5 | 7,704.6 |
| **LYG** | 3,683.0 | 5,458.8 | 5,860.3 | 6,357.7 | 6,270.4 |

*Note: All 5 UK IFRS 9 peers (`HSBC`, `STAN`, `BCS`, `NWG`, `LYG`) run via `src/ifrs_pipeline.py` (total-`NIE` inflation path, explicit `OTHER_IMPAIRMENT` & `ASSOCIATES_JV` pre-`PTI` bridge, `Comp Ratio = N/A — not disclosed quarterly`). **GBP → USD FX translation:** `BCS`, `NWG`, and `LYG` report in native **GBP £M** and are translated to USD $M via FRED **`DEXUSUK`** (`fx_avg_usd_per_gbp` for Income Statement flows, `fx_eop_usd_per_gbp` for Balance Sheet stocks; `CET1_RATIO` unscaled). **Restated-basis / non-PiT disclosure:** UK IFRS 9 `FY24_ROLLING_ORIGIN` and `FY25_PSEUDO_OOS` backtests are **not** strict `filing_date <= cutoff_date` Point-in-Time runs because official IR Data Packs carry restated comparatives published after cutoff (`STAN` Q1 '23–Q3 '24 carry `2026-10-29`; `HSBC` Q4 '23–Q3 '24 carry `2025-02-19`, Q4 '22–Q3 '23 carry `2024-02-21` IFRS 17 restated; `BCS`/`NWG` use latest comparative IR packs). All 5 IFRS 9 peers currently have `unscreened_periods: ["ALL"]` (e.g., `HSBC` Q4 '23 `ASSOCIATES_JV = -$2,368.0M`, Q1 '23 `NIR = $11,212.0M`; `STAN` Q3 '23 `OTHER_IMPAIRMENT = $734.0M`). **`LYG` `6-K` pre-`PTI` bridge:** In `src/ingest_lyg_sec.py`, `metric_id = 'ASSOCIATES_JV'` stores Lloyds's *Restructuring + Volatility & other items* pre-`PTI` bridge (documented in `ecl_stage_note`).*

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

## 3. SEC Ingestion Coverage (`0 Excluded US G-SIBs`)

All 6 US G-SIBs pass the strict **`$1.5M`** GAAP tie gate across all 19 quarters (`2022-03-31`–`2026-09-30`) with **`$0.0000M`** historical tie residuals:

- **`JPM`, `WFC`, `GS`, `MS`** via `src/ingest_sec.py` (SEC EDGAR `companyfacts` JSON).
- **`BAC` (`0000070858`) & `C` (`0000831001`)** via `src/ingest_sec_xbrl.py` (`FilingSummary.xml` → Consolidated Statement of Income `R*.htm`), resolving `BAC`'s custom `bac:` `PCL` extension tags (`2022` and `2023–2026`) and `C`'s 2026 `10-Q`s plus full consolidated `c_ProvisionForCreditLossBenefitsAndClaimsExpenseReversal`.

---

## 4. Architecture, Excel Parity & Governance (SR 26-2 Reference)

- **ALFRED Real-Time Vintages:** `src/ingest_fred.py` pulls `alfredgraph.csv` across **16 quarterly ALFRED vintages (`2023-03-31` to `2026-11-06`: `18,164` `DFF` rows, `578` `UNRATE` rows)** over complete calendar quarters (`DFF` and `UNRATE` only). Note: October 2025 `UNRATE` (`2025-10-01`) was never published by BLS due to the Oct–Nov 2025 federal government shutdown, so Q4 '25 `UNRATE` averages Nov–Dec 2025 (`cnt = 2`).
- **Per-Bank Excel Live-Formula Workbooks (`output/{JPM,BAC,C,WFC,GS,MS}_FY25_FY26_FPA_Model.xlsx`):**
  - Generated via `python src/build_excel.py --entity ALL` (mirrors `pos_hist_pcl.median()` fallback for negative trailing `PCL` via static `MEDIAN_POS_PCL` inputs on `03_Drivers_Assumptions` without `_xlfn.` functions).
  - `FY25_PSEUDO_OOS` anchors reference PiT-isolated `*_V24` rows (`filing_date <= 2024-12-31`) on `02_Historical_Actuals` so post-2024 restatements cannot leak into the 2025 backtest.
  - `06_Checks` enforces `ISERROR` guards, GAAP/bridge ties, Block 1 & Block 2 NI plausibility (`$1B` floor for `JPM`/`BAC`/`WFC`, `$100M` for `C`/`GS`/`MS`), valid scenario selection, and tight per-driver bounds (`12` formula/bound checks).
  - `build_excel.py` exits non-zero if LibreOffice headless recalculation fails (unless `--allow-uncalculated` is passed), and exports formula-bar preview JSONs to `web/public/data/preview/{ENTITY}.json`.
- **Read-Only Web Formula-Bar Preview App (`web/`):**
  - Static Vite + React + TypeScript + Tailwind CSS app reading only pre-computed `web/public/data/*.json` and `web/public/data/preview/*.json` (zero client-side P&L or variance math).
  - Warm monochrome minimalist UI (`Google Sans Flex`), full-screen portal, keyboard navigation (`↑↓←→`, `Enter`/`Ctrl+[`, `Backspace`, `N`/`P`, `H`, `V`, `F`/`Esc`, `1–6`), formula verification overlay, crosshair/precedent highlighter, peer comparison, backtest leaderboard, additive NI variance bridge, and exact EDGAR links.
- **Governance Reference (Federal Reserve SR 26-2):** Uses **SR 26-2** (April 17, 2026, superseding SR 11-7) as a conceptual governance reference—not formal regulatory compliance.

---

## 5. Known Limitations & `UNSCREENED` Periods (v1)

1. **Manual Significant Items Curation & `UNSCREENED` Periods:** `significant_items` are manually curated from SEC filings/earnings releases (`FDIC special assessments` screened for Q4 '23 & Q1 '24 across all 6 banks).
   - **`BAC`, `C`, `WFC`, `MS` `UNSCREENED` periods:** `2022`, `2023 Q1–Q3`, `2024 Q2–Q4`, `2025`, `2026`.
   - **`GS` `UNSCREENED` periods:** `2022`, `2024 Q2–Q4`, `2025 Q1–Q3`, `2026` (Q4 '25 Apple Card transition items screened: `PCL -$2,480.0M`, `NIR -$2,260.0M`).
   - **`JPM`:** Manually reviewed for major items (`2023–2026`); not guaranteed exhaustive.
2. **US GAAP Consolidated Only (`NET_INC` & `BAC` Accounting-Change Basis Disclosures):**
   - **`C` and `WFC`** use `IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest` (pre-NCI / continuing ops) and **`MS`** uses `ProfitLoss`, whereas **`JPM`**, **`BAC`**, and **`GS`** use `NetIncomeLoss` so `PTI - TAX == NET_INC` ties exactly across all 19 quarters.
   - **`BAC` Jan 2026 Form 8-K (PAM / ITC Accounting Change):** Effective Q4 2025, Bank of America retrospectively adopted the proportional amortization method (PAM) for affordable housing and eligible wind renewable energy tax-credit investments (reclassifying `~$0.9B–$1.0B/qtr` from `NIR` Other Income to `TAX` Income Tax Expense, immaterial `NET_INC` impact) and changed solar ITC recognition timing. Comparative FY23 Q4 splices are skipped by `ingest_sec_xbrl.py`, and FY25 Q4 pairs FY25 `10-K` (`2026-02-25`) with restated 9M25 (`2026-10-30`). Note that `BAC` `FY25_PSEUDO_OOS` compares the pre-PAM 2024 baseline against post-PAM FY25 actuals (documented in `variance_bridges.json` `basis_note` and `BAC` `01_Exec_Summary`).
   - **`C` comparative row count:** `321` rows (vs. `324` for `JPM`/`WFC`/`MS`) due to 3 omitted comparative rows on an earlier filing; all 19 standalone quarters (`2022-03-31`–`2026-09-30`) are complete and pass `$0.0000M` GAAP ties.
   - **IFRS 9 (`HSBC`, `STAN`, `BCS`, `NWG`, `LYG`):** All 5 peers now have **complete `19/19` quarterly Income Statements (`2022-03-31`–`2026-09-30`)** ingested from official IR Data Packs (`src/parse_ifrs_datapack.py`, `src/parse_gbp_ifrs.py`) and SEC EDGAR Form `6-K` IMS (`src/ingest_lyg_sec.py`) via `src/ingest_ifrs_csv.py`, with full 6-tab live-formula Excel workbooks via `src/ifrs_pipeline.py`.
   - **Balance Sheet & Capital (`raw_balance_sheet_items`):**
     - **All 11 banks (`JPM`, `BAC`, `C`, `WFC`, `GS`, `MS`, `HSBC`, `STAN`, `BCS`, `NWG`, `LYG`):** Complete **`19/19` quarters (`2022-03-31`–`2026-09-30`)** of `TOTAL_ASSETS`, `TOTAL_LIABILITIES`, `TOTAL_EQUITY`, `TOTAL_LOANS`, `TOTAL_DEPOSITS`, and **`CET1_RATIO`** (`$0.00M` / `£0.00M` `A = L + E` ties; Standardized CET1 for US GAAP via `src/ingest_us_cet1.py`, zero QoQ jumps `> 1.5pp` across all 209 cells).
3. **Un-calibrated Driver Coefficients:** `nii_rate_sens_per_pp` (`0.035` in `BULL`/`BEAR`, `0.0` in `BASE`) and `pcl_unrate_mult` (`0.35`) are heuristic parameters rather than balance-sheet repricing or ASC 326 vintage loss models.

---

## 6. Quickstart & Verification

```powershell
python src/db.py
python src/ingest_fred.py
python src/ingest_sec.py --entity ALL
python src/ingest_sec_xbrl.py --entity ALL
python src/ingest_bs_sec.py
python src/ingest_us_cet1.py
python src/ingest_lyg_sec.py
python src/ingest_ifrs_csv.py
python src/model_engine.py
python src/variance_bridge.py
python src/ifrs_pipeline.py
python src/build_excel.py --entity ALL
python src/export_excel_preview.py --entity ALL
python src/export_web_json.py
pytest -v
cd web; pnpm install; pnpm run build
```
