# JPM, GS & MS Point-in-Time FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements a point-in-time (PiT) corporate FP&A forecasting and variance engine for **JPMorgan Chase (`JPM`)**, **Goldman Sachs (`GS`)**, and **Morgan Stanley (`MS`)** (**US GAAP Peer Set**) using public **SEC EDGAR** (`10-K`/`10-Q`/`10-K/A`/`10-Q/A` XBRL Company Facts), **ALFRED** real-time macro vintages (`alfredgraph.csv`), and a **manually curated `significant_items` table** sourced from `10-Q`/`10-K`/earnings disclosures.

Every forecast line in `output/JPMC_FY25_FY26_FPA_Model.xlsx` (JPM detailed workbook) is parity-verified against DuckDB `forecast_runs` within **$1.0M** via automated self-tests (`pytest`).

---

## 2. 3-Bank Peer Comparison & Backtest Results (`JPM`, `GS`, `MS`)

All entity-year backtests are benchmarked against a **Naive Trailing-4Q Core Persistence** baseline (repeating the trailing 4-quarter Core mean).

### FY25 Actuals & FY24 / FY25 Core `BASE` vs. Naive Persistence

| Entity | FY25 Actual `NET_REV` ($M) | Eff Ratio (`NIE/NET_REV`) | Comp Ratio (`NIE_COMP/NET_REV`) | Credit Cost (`PCL/NET_REV`) | FY24 `BASE` Err | FY24 Naive Err | FY25 `BASE` Err | FY25 Naive Err |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 182,447.0 | 52.4% | 29.9% | 7.8% | -15.9% | -16.0% | -11.7% | -10.3% |
| **GS** | 58,283.0 | 64.4% | 32.4% | -1.9% | -38.2% | -39.5% | -25.0% | -26.4% |
| **MS** | 70,645.0 | 68.4% | 41.4% | 0.5% | -24.8% | -26.4% | -29.3% | -30.7% |

### FY25 Core Scenario Range vs. Naive Persistence (`NET_INC`, $M)

| Entity | FY25 `BEAR` ($M) | FY25 `BASE` ($M) | FY25 `BULL` ($M) | Naive Persistence ($M) | FY25 Reported Actual ($M) |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 43,274.2 | 50,363.5 | 54,348.5 | 51,185.8 | 57,048.0 |
| **GS** | 10,321.1 | 12,877.0 | 14,640.4 | 12,647.0 | 17,176.0 |
| **MS** | 9,703.8 | 12,032.4 | 13,738.0 | 11,801.8 | 17,025.0 |

*Core-vs-Core check for JPM FY25 (stripping Q4 '25 `$2,200M` Apple Card provision from actuals, `Core Actual = $58,717.9M`):* `BASE` Forecast error is **`-14.0%`** vs. Naive **`-12.5%`**.

### Why the Driver Model Underperformed Naive Persistence on JPM FY25

| Metric | FY25 Core `BASE` Fcst ($M) | FY25 Reported Actual ($M) | Actual − Forecast ($M) | Driver Diagnosis |
| :--- | ---: | ---: | ---: | :--- |
| `NII` | 92,399.4 | 95,443.0 | +3,043.6 | `DFF` rate-cut drag formula penalized NII; actual asset/mix resilience held NII higher |
| `NIR` | 74,343.3 | 87,004.0 | +12,660.7 | Fixed `3%` growth on ex-Visa Core baseline missed 2025 IB & Markets rebound |
| `NET_REV` | **166,742.7** | **182,447.0** | **+15,704.3** | Revenue miss drove the entire Net Income gap |
| `NIE_COMP` | 51,692.4 | 54,487.0 | +2,794.6 | Actual compensation exceeded the 50/50 comp-ratio + 3% wage blend |
| `NIE_OTHER` | 39,115.0 | 41,153.0 | +2,038.0 | Actual non-comp exceeded Core ex-FDIC/Foundation baseline + 2.5% inflation |
| `PCL` | 11,234.6 | 14,212.0 | +2,977.4 | Includes Q4 '25 `$2,200M` Apple Card forward-purchase provision |
| `TAX` | 14,175.3 | 15,547.0 | +1,371.7 | Higher taxable income |
| **`NET_INC`** | **50,525.4** | **57,048.0** | **+6,522.6** | **Reconciled exactly by `variance_bridge` (`$0.0M` residual)** |

---

## 3. Excluded US Peers (Data Integrity Gates)

Two major US banks were probed against SEC EDGAR `companyfacts` and **excluded** rather than bypassing GAAP tie tests:

- **`BAC` (Bank of America, CIK `0000070858`):** Excluded because Q1 2023 `PCL` (`$931.0M` reported vs. `$797.0M` standard `us-gaap` tags in `companyfacts`) uses a custom `bac:` XBRL extension tag (**`$134.0M` gap**) not exposed by SEC EDGAR `companyfacts`.
- **`C` (Citigroup, CIK `0000831001`):** Excluded because `CIK0000831001.json` in `companyfacts` stops at `2025-12-31` (zero 2026 rows) and omits multi-tag HTM/AFS/HFS credit-loss components (**`$41M–$188M/qtr` GAAP tie gap**).

---

## 4. Architecture, Excel Parity & Governance (SR 26-2 Reference)

- **ALFRED Real-Time Vintages:** `src/ingest_fred.py` pulls `alfredgraph.csv` at `vintage_date` (`2023-12-31`, `2024-12-31`, `2025-12-31`, `2026-11-06`) over complete calendar quarters (`DFF` and `UNRATE` only; no unused macro series).
- **Excel Live-Formula Workbook (`output/JPMC_FY25_FY26_FPA_Model.xlsx`):**
  - Blue inputs only on `02_Historical_Actuals` and `03_Drivers_Assumptions`; all calibration anchors, forecast lines, variance bridge, and `06_Checks` are **live Excel formulas** recalculated via LibreOffice (script exits non-zero if LibreOffice is unavailable unless `--allow-uncalculated` is passed).
  - `06_Checks` enforces `ISERROR` guards, GAAP/bridge ties, Block 2 & Block 1 positive NI plausibility, valid scenario selection, and parameter bounds across all drivers (`12` checks).
  - Automated self-tests (`pytest -v`) verify **Python-vs-Excel parity within `$1.0M`** across JPM `FY25_PSEUDO_OOS` and `FY26_9P3_ROLLING`, monotonic credit stress (`PCL_BEAR >= PCL_BASE >= PCL_BULL`), and strict `<= $0.1M` JSON bridge parity.
- **Governance Reference (Federal Reserve SR 26-2):** Uses **SR 26-2** (April 17, 2026, superseding SR 11-7) as a conceptual governance reference—framing deterministic driver spreadsheets with transparent assumptions, naive-benchmark outcome analysis, and explicit limitations (not formal regulatory compliance).

---

## 5. Known Limitations & `UNSCREENED` Periods (v1)

1. **Manual Significant Items Curation & `UNSCREENED` Periods:** `significant_items` are manually curated from SEC filings/earnings releases rather than auto-parsed from XBRL footnotes.
   - **`MS` `UNSCREENED` periods:** `2022`, `2023 Q1–Q3`, `2024 Q2–Q4`, `2025`, `2026` (only Q4 '23 FDIC `$286M` + legal `$249M` and Q1 '24 FDIC `$42M` are screened).
   - **`GS` `UNSCREENED` periods:** `2022`, `2024 Q2–Q4`, `2025`, `2026` (screened Q2–Q4 '23 GreenSky/FDIC and Q1 '24 FDIC).
2. **US GAAP Consolidated Only:** Covers `JPM`, `GS`, and `MS` only (`MS` uses `ProfitLoss` for `NET_INC` to tie `PTI - TAX`, whereas `NetIncomeLoss` excludes ~$38M–$56M/qtr NCI). IFRS 9 banks (`HSBC`, `STAN`) are out of scope for v1.
3. **Un-calibrated Driver Coefficients:** `nii_rate_sens_per_pp` (`0.035`) and `pcl_unrate_mult` (`0.35`) are heuristic parameters rather than balance-sheet repricing or ASC 326 vintage loss models.

---

## 6. Quickstart & Verification

```powershell
python src/db.py
python src/ingest_fred.py
python src/ingest_sec.py --entity ALL
python src/model_engine.py
python src/variance_bridge.py
python src/build_excel.py
pytest -v
```
