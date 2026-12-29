# JPMC Point-in-Time FP&A Forecast & Variance Engine (`jpmc-pit-fpa-forecast-engine`)

## 1. Executive Summary

This repository implements an auditable, point-in-time (PiT) corporate FP&A forecasting and variance engine for **JPMorgan Chase & Co. (NYSE: JPM)** built strictly from public **SEC EDGAR** (`10-K`/`10-Q` XBRL Company Facts) and **Federal Reserve (FRED)** data. In a **FY25 Blind Out-of-Sample Backtest** locked strictly to filings on or before **December 31, 2024**, the `BASE` model forecasted **$53,353.1M** ($53.35B) in FY25 Net Income versus **$57,048.0M** ($57.05B) reported actuals—an under-forecast of **$3,694.9M** (-6.5% miss, +6.9% actual upside). For the **FY26 9+3 Rolling Forecast**, locking 9M FY26 actuals (**$52,954.0M**) and calibrating Q4 FY26 strictly at the **October 31, 2026** PiT cutoff yields a full-year FY26 Net Income range of **$65,359.3M (BEAR)** / **$67,256.4M (BASE)** / **$68,490.4M (BULL)**.

---

## 2. FY25 Variance Story (Blind Backtest vs. Actuals)

### Full-Year P&L Comparison ($ Millions)

| Metric | FY25 Forecast (`BASE`) | FY25 Actual | Actual − Forecast ($M) | Variance (%) |
| :--- | ---: | ---: | ---: | ---: |
| Net Interest Income (`NII`) | 92,394.7 | 95,443.0 | +3,048.3 | +3.3% |
| Noninterest Revenue (`NIR`) | 82,480.3 | 87,004.0 | +4,523.7 | +5.5% |
| **Net Revenue (`NET_REV`)** | **174,875.0** | **182,447.0** | **+7,572.0** | **+4.3%** |
| Compensation & Benefits (`NIE_COMP`) | 51,717.4 | 54,487.0 | +2,769.6 | +5.4% |
| Other Noninterest Expense (`NIE_OTHER`) | 43,855.7 | 41,153.0 | -2,702.7 | -6.2% |
| **Total Noninterest Expense (`NIE`)** | **95,573.1** | **95,640.0** | **+66.9** | **+0.1%** |
| **PPNR** | **79,302.0** | **86,807.0** | **+7,505.0** | **+9.5%** |
| Provision for Credit Losses (`PCL`) | 10,809.0 | 14,212.0 | +3,403.0 | +31.5% |
| Pre-Tax Income (`PTI`) | 68,493.0 | 72,595.0 | +4,102.0 | +6.0% |
| Income Tax Expense (`TAX`) | 15,139.8 | 15,547.0 | +407.2 | +2.7% |
| **Net Income (`NET_INC`)** | **53,353.1** | **57,048.0** | **+3,694.9** | **+6.9%** |

### Additive Net Income Variance Bridge ($ Millions)

| Bridge Component | Net Income Impact ($M) | Driver Interpretation |
| :--- | ---: | :--- |
| `NII_VAR` | +3,048.3 | Asset yields & deposit mix outperformed rate-cut drag |
| `NIR_VAR` | +4,523.7 | Stronger IB/Markets & fee activity above trailing 4Q run-rate |
| `NIE_COMP_VAR` | -2,769.6 | Higher revenue-linked variable compensation on +$7.57B revenue beat |
| `NIE_OTHER_VAR` | +2,702.7 | Lower non-comp operating/legal run-rate vs. trailing 4Q baseline |
| `PCL_VAR` | -3,403.0 | Higher credit reserve build / charge-offs vs. benign baseline |
| `TAX_VAR` | -407.2 | Higher taxable income partially offset by effective tax rate |
| **Total Bridge** | **+3,694.9** | **Exact reconciliation to Actual − Forecast Net Income ($0.0M residual)** |

> **Key FP&A Insight:** Total Noninterest Expense landed within **$66.9M (+0.07%)** of forecast, which on the surface looks like near-perfect cost predictability—but the variance bridge reveals a **$2,769.6M Compensation overrun** (driven by revenue-linked variable pay) almost completely masked by **$2,702.7M of Non-Comp expense favorability**.

---

## 3. FY26 9+3 Rolling Forecast

| Scenario | 9M FY26 Actual ($M) | Q4 FY26 Forecast ($M) | Full-Year FY26 9+3 ($M) |
| :--- | ---: | ---: | ---: |
| **BEAR** | 52,954.0 | 12,405.3 | **65,359.3** |
| **BASE** | 52,954.0 | 14,302.4 | **67,256.4** |
| **BULL** | 52,954.0 | 15,536.4 | **68,490.4** |

*Note on PiT Governance:* Q4 FY26 driver calibration (`v_pit_2026_10_31` and FRED `obs_date <= 2026-10-31`) strictly excludes filings after October 31, 2026. JPM's Q3 FY26 10-Q (`2026-09-30`, filed `2026-11-03`) is used strictly to complete the reported 9M FY26 actual baseline.

---

## 4. Architecture & Workbook Auditability

```text
SEC EDGAR (CIK 0000019617) + FRED CSVs
        │  [src/ingest_sec.py, src/ingest_fred.py]
        ▼
output/jpmc_fpa.duckdb (Single Source of Truth)
  ├── raw_sec_line_items (Q4 derived as FY - 9M; zero YTD mixing)
  ├── raw_fred_macro     (DFF, DGS10, UNRATE, CPIAUCSL)
  ├── v_pit_2024_12_31 / v_pit_2026_10_31 (strict filing_date views)
  └── forecast_runs / variance_bridge
        │  [src/model_engine.py, src/variance_bridge.py]
        ▼
output/JPMC_FY25_FY26_FPA_Model.xlsx (6-tab macro-free workbook)
```

- **Institutional Color Coding:** **Blue (`#0000FF`)** = hardcoded/ingested inputs (`02_Historical_Actuals`, `03_Drivers_Assumptions`); **Black (`#000000`)** = same-sheet formulas; **Green (`#008000`)** = cross-sheet links.
- **Formula Compatibility & Recalculation:** All forecast lines, subtotals, ratios, and audit checks use standard Excel/LibreOffice formulas (`INDEX`/`MATCH`, `SUM`, `SUMPRODUCT`, `IF`, `ABS`, `MIN`, `MAX`) with zero `XLOOKUP`/`LET`/`LAMBDA`/`FILTER` and zero buried constants. Cached values are populated via headless LibreOffice (`soffice --headless --convert-to xlsx`).

---

## 5. Banking Compliance & Model Risk Governance (SR 11-7)

| Control Domain | Standard | Implementation |
| :--- | :--- | :--- |
| **Data Privacy & PII** | GLBA / GDPR | Public SEC EDGAR & FRED data only; zero customer or employee PII. |
| **Market Integrity** | SEC Reg FD / MNPI | Zero MNPI; every SEC row carries `filing_date`, `filing_type`, and `source_url`. |
| **Model Risk (SR 11-7)** | Federal Reserve SR 11-7 | Transparent driver formulas, independent `pytest` verification, FY25 blind backtest outcome analysis, and explicit v1 limitations. |
| **Accounting Integrity** | US GAAP / ASC 326 | Enforces `NET_REV = NII + NIR`, `PPNR = NET_REV - NIE`, `PTI = PPNR - PCL`, `NET_INC = PTI - TAX` within `$1.5M`. |
| **Artifact Security** | OWASP / Bank IT | Zero hardcoded credentials, `.gitignore` enforced, macro-free `.xlsx` (no VBA/macros). |

---

## 6. Known Limitations (v1)

1. **Macro Vintage Approximation:** Public FRED CSV endpoints lack ALFRED release vintages, so `release_date` is approximated as `obs_date`.
2. **Unforecastable One-Off Shocks:** Litigation settlements, FDIC special assessments, and discrete CECL macro regime shifts are not explicitly modeled and flow through variance attribution.
3. **Consolidated Scope Only:** v1 models consolidated JPM US-GAAP (`USD`); segment-level (`CCB`, `CIB`, `AWM`) drivers and IFRS 9 multi-bank adapters (`HSBC`, `STAN`) are slated for v2 via the existing `entity_id` / `accounting_std` / `segment` schema.

---

## 7. Quickstart & Verification

```powershell
# 1. Initialize DuckDB schema and PiT views
python src/db.py

# 2. Ingest public FRED macro series & SEC EDGAR Company Facts
python src/ingest_fred.py
python src/ingest_sec.py

# 3. Run PiT forecasts, variance bridge, and Excel build (with LibreOffice recalc)
python src/model_engine.py
python src/variance_bridge.py
python src/build_excel.py

# 4. Run full automated audit suite
pytest -v
```
