# JPM & GS Point-in-Time FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements a point-in-time (PiT) corporate FP&A forecasting and variance engine for **JPMorgan Chase (`JPM`)** and **Goldman Sachs (`GS`)** (**US GAAP only**) using public **SEC EDGAR** (`10-K`/`10-Q`/`10-K/A`/`10-Q/A` XBRL Company Facts), **ALFRED** real-time macro vintages (`alfredgraph.csv`), and a **manually curated `significant_items` table** sourced from `10-Q`/`10-K`/earnings disclosures.

Every forecast line in `output/JPMC_FY25_FY26_FPA_Model.xlsx` is parity-verified against DuckDB `forecast_runs` within **$1.0M** via automated self-tests (`pytest`).

---

## 2. Rolling-Origin & Pseudo-Out-of-Sample Backtest Results (Model vs. Naive Persistence)

All four entity-year backtests are benchmarked against a **Naive Trailing-4Q Core Persistence** baseline (repeating the trailing 4-quarter Core mean). **Key takeaway:** On JPM FY25, the driver model underperformed naive persistence (`-11.4%` vs. `-10.0%` against Reported Actuals; `-14.0%` vs. `-12.5%` against Core Actuals excluding the `$2.2B` Apple Card provision), while on GS it improved on naive persistence by ~1.3–1.4 percentage points across large absolute misses (`-25.9%` in FY25, `-38.3%` in FY24).

| Entity | Backtest Period (Cutoff) | `BASE` Core Forecast ($M) | Naive Persistence ($M) | Reported Actual ($M) | `BASE` Err vs. Reported | Naive Err vs. Reported |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | FY24 (`2023-12-31`) | 48,858.8 | 48,833.9 | 58,471.0 | -16.4% | -16.5% |
| **JPM** | FY25 (`2024-12-31`) | 50,525.4 | 51,350.3 | 57,048.0 | -11.4% | -10.0% |
| **GS** | FY24 (`2023-12-31`) | 8,802.9 | 8,615.1 | 14,276.0 | -38.3% | -39.7% |
| **GS** | FY25 (`2024-12-31`) | 12,730.8 | 12,503.3 | 17,176.0 | -25.9% | -27.2% |

*Core-vs-Core comparison for JPM FY25 (stripping Q4 '25 `$2,200M` Apple Card provision from actuals, `Core Actual = $58,717.9M`):* `BASE` Forecast error is **`-14.0%`** vs. Naive **`-12.5%`**.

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

## 3. FY26 9+3 Rolling Forecast (`JPM` & `GS`)

| Entity | 9M FY26 Actual ($M) | FY26 `BEAR` ($M) | FY26 `BASE` ($M) | FY26 `BULL` ($M) |
| :--- | ---: | ---: | ---: | ---: |
| **JPM** | 52,954.0 | 65,435.9 | 67,346.6 | 68,504.4 |
| **GS** | 17,552.0 | 21,420.2 | 21,945.4 | 22,363.1 |

*PiT Note:* Q4 FY26 driver calibration (`v_pit_2026_10_31` and complete ALFRED macro quarters through `2026-09-30`) strictly excludes filings after `2026-10-31`. JPM's Q3 FY26 `10-Q` (filed `2026-11-03`) and GS's Q3 FY26 `10-Q` (filed `2026-11-02`) are used strictly for the reported 9M actual baseline.

---

## 4. Architecture, Excel Parity & Governance (SR 26-2)

- **ALFRED Real-Time Vintages:** `src/ingest_fred.py` pulls `alfredgraph.csv` at `vintage_date` (`2023-12-31`, `2024-12-31`, `2025-12-31`, `2026-10-31`) over complete calendar quarters.
- **Excel Live-Formula Workbook (`output/JPMC_FY25_FY26_FPA_Model.xlsx`):**
  - Blue inputs only on `02_Historical_Actuals` and `03_Drivers_Assumptions`. All PiT calibration anchors (`BASE_NII`, `COMP_RATIO`, `NIR_W1..W4`, `DFF_DELTA`, `UNRATE_DELTA`), forecast lines, variance bridge, and `06_Checks` are **live Excel formulas** recalculated via LibreOffice.
  - `06_Checks` enforces `ISERROR` guards, GAAP/bridge ties, positive NI plausibility, valid scenario selection, and parameter bounds (`deposit_beta` and `comp_blend` in `[0, 1]`, `tax_floor <= tax_cap`).
  - Automated self-tests (`pytest -v`) verify **Python-vs-Excel parity within `$1.0M`** across every forecast line.
- **Governance (Federal Reserve SR 26-2):** Aligned with **SR 26-2** (April 17, 2026, superseding SR 11-7): deterministic driver spreadsheets fall under materiality-based governance with transparent assumptions, naive-benchmark outcome analysis, and explicit limitations.

---

## 5. Known Limitations (v1)

1. **Manual Significant Items Curation:** `significant_items` are manually curated from SEC filings/earnings releases rather than auto-parsed from XBRL footnotes, and GS's 2023–2025 consumer/CRE items may omit smaller adjustments.
2. **US GAAP Consolidated Only:** Covers `JPM` and `GS` only; segment-level drivers (`CCB`, `CIB`, `AWM`) and IFRS 9 banks (`HSBC`, `STAN`) are out of scope for v1.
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
