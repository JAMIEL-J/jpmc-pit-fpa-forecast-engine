# Design Spec: JPMC Point-in-Time FP&A Forecast & Variance Engine

**Repository Slug:** `jpmc-pit-fpa-forecast-engine`  
**Date:** 2026-12-27  
**Author:** Jamiel J  
**Target Role Alignment:** FP&A Analyst, Financial Analyst, Banking BI/Data Analytics  
**Status:** Draft for Review  
**Version Scope:** v1 = JPMorgan Chase (US GAAP / CECL); Schema engineered for v2 = HSBC / Standard Chartered (IFRS 9)  
**Deliverables:** `JPMC_FY25_FY26_FPA_Model.xlsx`, `bank_fpa.duckdb`, Python pipeline + `pytest` suite, and a 2-page Executive Variance Memo (`README.md` / PDF).

---

## 1. Objective & Scope

Build an auditable, point-in-time (PiT) corporate FP&A forecasting and variance engine for **JPMorgan Chase & Co. (NYSE: JPM)** using only publicly filed SEC EDGAR and Federal Reserve (FRED) data, with a bank-agnostic schema ready to extend to HSBC (`20-F` / IR PDFs) and Standard Chartered (UK/HK reports).

The project proves two core FP&A capabilities without relying on black-box ML extrapolation:
1. **FY25 Blind Out-of-Sample Backtest (Calibration Proof):** Lock all inputs strictly to data filed on or before **December 31, 2024** (plus January 2025 full-year guidance), forecast Q1–Q4 FY25 bottom-up, and decompose every dollar of miss against actual reported FY25 results using a **Rate / Volume / Mix** variance bridge.
2. **FY26 9+3 Rolling Forecast (Live FP&A Execution):** Lock **Q1–Q3 FY26 reported actuals** (9M FY26), forecast **Q4 FY26 only**, and produce a full-year **Base / Bull / Bear** range for Net Income, Efficiency Ratio, PPNR, and ROTCE—ready to be reconciled against actuals upon Q4 FY26 earnings release.

**Out of Scope (v1):**
- Interactive web/Streamlit UI (Excel is the engine of record for FP&A stakeholders).
- Multi-bank ingestion adapters for HSBC / Standard Chartered (schema supports them; adapters deferred to v2).
- Intraday market data, trading book VaR, or security-level price prediction.
- Unaudited third-party consensus scraping (if used for benchmarking, must be manually logged with public citation date).

---

## 2. System Architecture & Data Flow

```text
SEC EDGAR (10-K, 10-Q, 8-K Supplements) + FRED Macro API
                        │
                        ▼
        [1] Python Ingestion & PiT Tagger
            (tags every row with filing_date, period_end, entity_id)
                        │
                        ▼
        [2] bank_fpa.duckdb (Multi-Bank-Ready Single Source of Truth)
            ├── raw_sec_line_items
            ├── raw_fred_macro
            ├── pit_snapshots (cutoff views: 2024-12-31, 2026-10-31)
            └── forecast_runs & variance_bridge
                        │
                        ▼
        [3] Driver Engine & Pytest Reconciliation Suite
            (bottom-up P&L, deposit beta NII, expense drivers, CECL)
                        │
                        ▼
        [4] JPMC_FY25_FY26_FPA_Model.xlsx
            (openpyxl generation + LibreOffice headless recalc)
```

---

## 3. DuckDB Schema (Multi-Bank-Ready & Point-in-Time Enforced)

```sql
CREATE TABLE raw_sec_line_items (
    entity_id       VARCHAR NOT NULL DEFAULT 'JPM',      -- 'JPM', 'HSBC', 'STAN'
    accounting_std  VARCHAR NOT NULL DEFAULT 'US_GAAP',  -- 'US_GAAP', 'IFRS'
    reporting_ccy   VARCHAR NOT NULL DEFAULT 'USD',      -- 'USD', 'GBP'
    metric_id       VARCHAR NOT NULL,   -- e.g., 'NII', 'NIR_IB', 'NIE_COMP', 'NIE_TECH', 'PCL'
    line_item_name  VARCHAR NOT NULL,
    segment         VARCHAR DEFAULT 'CONSOLIDATED',      -- CCB, CIB, AWM, CORP, CONSOLIDATED
    period_end      DATE NOT NULL,      -- Fiscal quarter end (e.g., 2024-12-31)
    fiscal_year     INTEGER NOT NULL,
    fiscal_quarter  INTEGER NOT NULL,
    value_ccy_m     DOUBLE NOT NULL,    -- Stored strictly in Millions of reporting_ccy
    filing_type     VARCHAR NOT NULL,   -- '10-K', '10-Q', '8-K', '20-F', 'IR_SUPP'
    filing_date     DATE NOT NULL,      -- CRITICAL: Prevents look-ahead bias
    source_url      VARCHAR NOT NULL,
    PRIMARY KEY (entity_id, metric_id, segment, period_end, filing_date)
);

CREATE TABLE raw_fred_macro (
    series_id       VARCHAR NOT NULL,   -- e.g., 'DFF', 'DGS10', 'UNRATE', 'CPIAUCSL'
    obs_date        DATE NOT NULL,
    release_date    DATE NOT NULL,      -- Vintage/release date for strict PiT
    value           DOUBLE NOT NULL,
    PRIMARY KEY (series_id, obs_date, release_date)
);

CREATE TABLE forecast_runs (
    run_id          VARCHAR NOT NULL,   -- e.g., 'JPM_FY25_BLIND_BACKTEST', 'JPM_FY26_9P3_BASE'
    entity_id       VARCHAR NOT NULL DEFAULT 'JPM',
    cutoff_date     DATE NOT NULL,      -- Max allowed filing_date / release_date
    scenario        VARCHAR NOT NULL,   -- 'BASE', 'BULL', 'BEAR'
    target_period   DATE NOT NULL,
    metric_id       VARCHAR NOT NULL,
    forecast_ccy_m  DOUBLE NOT NULL,
    PRIMARY KEY (run_id, entity_id, scenario, target_period, metric_id)
);
```

---

## 4. Core P&L & Driver Structure

### A. Revenue Drivers
- **Net Interest Income (NII):** Carried over from existing deposit beta & asset yield attribution framework (average earning assets × yield minus interest-bearing liabilities × rate, using Fed Funds path).
- **Noninterest Revenue (NIR):** Split into Investment Banking fees, Markets (Fixed Income & Equity), Card/Service fees, and Asset & Wealth Management fees. Modeled via trailing 4-quarter seasonality × macro/activity growth factor.

### B. Noninterest Expense (Primary FP&A Focus)
- **Compensation & Benefits:** Tied to headcount trend × avg. compensation inflation + variable revenue-linked comp ratio.
- **Technology, Communications & Equipment:** Sticky run-rate + guided strategic tech spend growth.
- **Occupancy & Marketing:** Baseline inflation + seasonal Q4 campaign step-ups.
- **Legal / FDIC / Other:** Normalized baseline (excluding unforecastable one-off litigation shocks, isolated explicitly in the variance bridge as *Non-Operating / One-Time*).

### C. Credit & Capital Tie-Out
- **Provision for Credit Losses (PCL):** Net Charge-Offs (NCOs tied to unemployment/card delinquency assumptions) + Reserve Build/Release (simplified CECL sensitivity; mapped to IFRS 9 ECL in v2).
- **Taxes & Profitability:** Effective tax rate applied to Pre-Tax Income -> Net Income -> Preferred Dividends -> Net Income Applicable to Common -> **ROTCE** & **Efficiency Ratio**.

---

## 5. Banking Compliance, Security & Governance Validation

To ensure strict alignment with banking norms and core security compliance, this project enforces the following five control layers:

| Control Domain | Applicable Standard / Norm | How This Project Complies (Strict Rules) |
| :--- | :--- | :--- |
| **Data Privacy & PII** | GLBA, GDPR, Bank Data Classification | **Public data only.** Zero customer PII, zero account numbers, zero employee-level payroll records, zero internal/scraped login data. All inputs come from public SEC EDGAR & FRED endpoints. |
| **Market Integrity & MNPI** | SEC Reg FD / Insider Trading Policies | **Zero MNPI.** Only publicly filed `10-K`/`10-Q`/`8-K` and public press releases are ingested. Every row carries a verifiable `source_url` and `filing_date`. |
| **Model Risk Management (MRM)** | **Federal Reserve SR 11-7** | Implements core SR 11-7 pillars: (1) **Conceptual soundness** (driver-based formulas, not blind ML), (2) **Independent verification** (`pytest` suite checking subtotals & identities), (3) **Outcome analysis** (FY25 blind backtest vs. actuals), and (4) **Limitations disclosure** (explicitly stating CECL/legal shock blind spots in the memo). |
| **Accounting & Regulatory Integrity** | **US GAAP**, **ASC 326 (CECL)**, **Basel III / CET1** | Maintains strict banking accounting identity: `Net Revenue = NII + NIR`; `PPNR = Net Revenue - NIE`; `Pre-Tax Income = PPNR - PCL`. Reserves and CET1/ROTCE terminology follow SEC filing definitions (no conflating cash flow with GAAP accrual income). |
| **Code & Artifact Security** | OWASP / Reproducible Analytics | **Zero hardcoded credentials or API keys** (FRED key read strictly via `.env` / environment variables, `.gitignore` enforced). **No Excel macros (`.xlsm`) or executable VBA**—pure `.xlsx` formulas only, preventing macro-security blockers in bank email/laptop environments. |

---

## 6. Excel Deliverable Specification (`JPMC_FY25_FY26_FPA_Model.xlsx`)

Strictly `.xlsx` (macro-free), color-coded per Wall Street / FP&A convention (**Blue** = hardcoded/ingested input, **Black** = same-sheet formula, **Green** = cross-sheet link):
1. **`01_Exec_Summary`** — Executive KPI table (Net Income, PPNR, Efficiency Ratio, ROTCE), FY25 Forecast vs. Actual variance bridge chart, FY26 9+3 Base/Bull/Bear comparison.
2. **`02_Historical_Actuals`** — Locked reported actuals (FY22 Q1 – FY26 Q3) imported from `bank_fpa.duckdb`.
3. **`03_Drivers_Assumptions`** — Scenario selector switch (`BASE` / `BULL` / `BEAR`) controlling Fed Funds path, loan growth, deposit beta, comp/tech inflation, and NCO rate.
4. **`04_Model_Forecast`** — Bottom-up quarterly P&L (FY25 Blind Backtest Q1–Q4 + FY26 9M Actuals / Q4 Forecast).
5. **`05_Variance_Bridge`** — Automated **Rate / Volume / Mix** decomposition of FY25 Forecast vs. Actuals (dollars and bps).
6. **`06_Checks`** — Automated pass/fail audit sheet verifying: `Assets/Revenue subtotals tie`, `Zero #REF!/#VALUE!/#DIV/0!`, `PiT cutoff respected`, `Balance Sheet/P&L consistency`. Recalculated headlessly via LibreOffice before commit.

---

## 7. Automated Testing & Acceptance Criteria (`pytest`)

The project is complete only when all checks pass:
- `test_pit_integrity`: Asserts zero rows used in `JPM_FY25_BLIND_BACKTEST` have `filing_date > '2024-12-31'` (or `release_date > '2024-12-31'`), except explicitly tagged Jan 2025 full-year guidance inputs.
- `test_gaap_ties`: Asserts modeled historical `NII + NIR == Reported Net Revenue` and `PPNR - PCL == Pre-Tax Income` within `$1M` rounding tolerance.
- `test_excel_zero_errors`: Loads LibreOffice-recalculated `JPMC_FY25_FY26_FPA_Model.xlsx` via `openpyxl(..., data_only=True)` and asserts zero error tokens (`#REF!`, `#DIV/0!`, `#VALUE!`, `#NAME?`, `#N/A`).
- `test_no_secrets`: Verifies `.gitignore` excludes `.env`, raw temp dumps, and no API keys exist in committed source files.