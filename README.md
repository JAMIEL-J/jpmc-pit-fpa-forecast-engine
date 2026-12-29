# JPMC & GS Point-in-Time Core FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements an auditable, point-in-time (PiT) corporate FP&A forecasting and variance engine for **JPMorgan Chase (`JPM`)** and **Goldman Sachs (`GS`)** built strictly from public **SEC EDGAR** (`10-K`/`10-Q`/`10-K/A`/`10-Q/A` XBRL Company Facts) and **ALFRED** real-time macro vintages (`alfredgraph.csv`).

To prevent one-off gains and charges from distorting run-rates and seasonal weights, the engine separates **Reported GAAP** from **Core P&L** via a `significant_items` table (stripping JPM's Visa gains, First Republic bargain purchase gain, FDIC special assessments, Foundation contribution, and Apple Card provision, as well as GS's FDIC special assessments).

- **FY25 Pseudo-Out-of-Sample Backtest (Cutoff `2024-12-31`):**
  - **JPM:** Core `BASE` Forecast Net Income = **$50,173.0M** vs. Reported Actual = **$57,048.0M** (-12.1% vs. Naive Trailing-4Q Core Persistence **$51,350.3M** / -10.0%).
  - **GS:** Core `BASE` Forecast Net Income = **$12,701.5M** vs. Reported Actual = **$17,176.0M** (-26.1%, outperforming Naive Trailing-4Q Core Persistence **$12,503.3M** / -27.2%).
- **FY26 9+3 Rolling Forecast (Q4 calibrated at `2026-10-31`):**
  - **JPM** (`9M Actual = $52,954.0M`): **$65,841.6M (BEAR)** / **$67,727.4M (BASE)** / **$68,897.7M (BULL)**
  - **GS** (`9M Actual = $17,552.0M`): **$21,481.5M (BEAR)** / **$22,003.0M (BASE)** / **$22,422.5M (BULL)**

---

## 2. JPM FY25 Variance Story (Core `BASE` Forecast vs. Reported Actuals)

| Metric | FY25 Core Forecast (`BASE`) | FY25 Reported Actual | Actual − Forecast ($M) |
| :--- | ---: | ---: | ---: |
| Net Interest Income (`NII`) | 91,866.4 | 95,443.0 | +3,576.6 |
| Noninterest Revenue (`NIR`) | 74,343.3 | 87,004.0 | +12,660.7 |
| **Net Revenue (`NET_REV`)** | **166,209.7** | **182,447.0** | **+16,237.3** |
| Compensation & Benefits (`NIE_COMP`) | 51,610.7 | 54,487.0 | +2,876.3 |
| Other Noninterest Expense (`NIE_OTHER`) | 39,115.0 | 41,153.0 | +2,038.0 |
| **Total Noninterest Expense (`NIE`)** | **90,725.7** | **95,640.0** | **+4,914.3** |
| **PPNR** | **75,484.0** | **86,807.0** | **+11,323.0** |
| Provision for Credit Losses (`PCL`) | 11,234.6 | 14,212.0 | +2,977.4 |
| Pre-Tax Income (`PTI`) | 64,249.4 | 72,595.0 | +8,345.6 |
| Income Tax Expense (`TAX`) | 14,076.4 | 15,547.0 | +1,470.6 |
| **Net Income (`NET_INC`)** | **50,173.0** | **57,048.0** | **+6,875.0** |

**Additive Net Income Variance Bridge ($M):** `NII_VAR` **+$3,576.6M** + `NIR_VAR` **+$12,660.7M** + `NIE_COMP_VAR` **-$2,876.3M** + `NIE_OTHER_VAR` **-$2,038.0M** + `PCL_VAR` **-$2,977.4M** + `TAX_VAR` **-$1,470.6M** = **+$6,875.0M** ($0.0M residual).

> **Key FP&A Insight:** Stripping one-off charges from the 2024 baseline reveals that both Compensation (-$2.88B) and Non-Comp Expense (-$2.04B) ran above Core run-rate as JPM scaled into higher-than-expected 2025 revenue, while Q4 '25 PCL includes the $2.2B Apple Card forward-purchase provision.

---

## 3. Multi-Bank Peer Comparison (`JPM` vs. `GS`, FY25 Actuals)

| Entity | FY25 Actual Net Rev ($M) | Efficiency Ratio (`NIE / NET_REV`) | Comp Ratio (`NIE_COMP / NET_REV`) | Core `BASE` Err | Naive Err |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 182,447.0 | 52.4% | 29.9% | -12.1% | -10.0% |
| **GS** | 58,283.0 | 64.4% | 32.4% | -26.1% | -27.2% |

---

## 4. Architecture, Excel Auditability & Model Risk Governance (SR 26-2)

- **ALFRED Real-Time Vintages:** `src/ingest_fred.py` pulls `alfredgraph.csv` snapshots at `vintage_date` (`2023-12-31`, `2024-12-31`, `2025-12-31`, `2026-10-31`) so `UNRATE`, `DFF`, and `DGS10` reflect exact values known on each cutoff date.
- **Excel Live-Formula Architecture (`output/JPMC_FY25_FY26_FPA_Model.xlsx`):**
  - **Blue:** Reported SEC actuals, `significant_items`, ALFRED macro series (`02_Historical_Actuals`), and editable scenario parameters (`03_Drivers_Assumptions`).
  - **Green / Black:** All PiT calibration anchors (`BASE_NII`, `COMP_RATIO`, `NIR_W1..W4`, `DFF_DELTA`, `TERM_SPREAD`, `UNRATE_DELTA`), forecast lines, variance bridge, and `06_Checks` are **live Excel formulas** (`INDEX/MATCH`, `SUM`, `SUMPRODUCT`, `IF(ISERROR(...))`, `MIN`, `MAX`). Recalculated headlessly via LibreOffice.
  - **Hardened `06_Checks`:** Requires all 8 checks (GAAP ties, bridge tie, positive NI plausibility, valid scenario, zero errors) to explicitly equal `"PASS"`.
- **Governance (Federal Reserve SR 26-2):** Aligned with **SR 26-2** (issued April 17, 2026, superseding SR 11-7): deterministic driver spreadsheets sit under materiality-based governance while maintaining sound development, independent `pytest` verification, rolling-origin / naive-benchmark outcome analysis, and explicit v1 limitations.

---

## 5. Known Limitations (v1)

1. **Consolidated Scope & US-GAAP Only:** v1 covers consolidated `JPM` and `GS`; segment-level drivers (`CCB`, `CIB`, `AWM`) and IFRS 9 multi-bank adapters (`HSBC`, `STAN`) are slated for v2.
2. **Q3 FY26 Filing Timing:** JPM's Q3 FY26 `10-Q` (`2026-09-30`) was filed `2026-11-03` (GS `2026-11-02`), 2–3 days after the `2026-10-31` cutoff; Q4 calibration strictly uses `<= 2026-10-31`, while the 9M baseline includes Q3 reported actuals.
3. **NII & PCL Structural Simplification:** Rate sensitivity (`0.035`) and `UNRATE` PCL multiplier (`0.35`) are calibrated heuristics rather than balance-sheet-level repricing / ASC 326 vintage loss curves.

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
