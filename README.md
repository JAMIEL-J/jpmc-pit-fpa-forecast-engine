# Vintageline

**Point-in-Time Bank FP&A Forecast & Variance Engine** · [Live App](https://vintageline.pages.dev/)

Most multi-bank financial models break the moment you put a US bank next to a UK bank.

You can't subtract US GAAP CECL provisions from IFRS 9 credit losses and pretend they measure the same thing. You also can't translate a GBP bank's income statement and balance sheet at the same FX rate without warping every ratio in the table.

I built **Vintageline** to handle those gaps properly. It pulls filings across **11 G-SIB peers** (6 US GAAP, 5 UK IFRS 9) over **19 quarters** (`2022-03-31` to `2026-09-30`), keeps accounting regimes and currencies separated, builds formula-auditable 6-tab Excel models, and runs automated weekly checks via GitHub Actions.

## What's Inside

- **11 banks x 19 quarters (209 bank-quarters)** across P&L, Balance Sheet, and standardized CET1 ratios.
- **US Big-6 (`US_GAAP` / CECL):** `JPM`, `BAC`, `C`, `WFC`, `GS`, `MS`.
- **UK IFRS 9 (USD):** `HSBC`, `STAN`.
- **UK IFRS 9 (GBP to USD via FRED `DEXUSUK`):** `BCS`, `LYG`, `NWG`. Quarterly average rates translate Income Statement flows. Quarter-end spot rates translate Balance Sheet stocks. Ratios stay in native GBP so FX swings don't distort operating performance.
- **Formula-auditable Excel workbooks:** 6-tab `output/*_FY25_FY26_FPA_Model.xlsx` files recalculated in headless LibreOffice and checked against DuckDB `forecast_runs`.
- **Zero-server web viewer (`web/`):** React, Vite, TypeScript, Tailwind CSS, and Recharts reading pre-computed JSON. Includes Live Workbook formula inspection, Peer Matrix, Backtest & Bridge, Audit Log, and Head-to-Head bank comparison (`Compare Banks`).
- **Automated weekly pipeline (`.github/workflows/refresh-data.yml`):** Pulls SEC EDGAR, ALFRED macro vintages, and IFRS IR Data Packs (best-effort, non-blocking). Gates commits and notifications on semantic data changes only.

## Coverage & Data Sources

| Cohort | Entities | Standard | Native CCY | Primary Sources |
| :--- | :--- | :--- | :--- | :--- |
| US Big-6 | `JPM`, `WFC`, `GS`, `MS` | `US_GAAP` (CECL) | USD | SEC EDGAR `companyfacts` XBRL (`src/ingest_sec.py`, `src/ingest_bs_sec.py`, `src/ingest_us_cet1.py`) |
| US Big-6 (fallback) | `BAC`, `C` | `US_GAAP` (CECL) | USD | SEC `FilingSummary.xml` and `R*.htm` tables (`src/ingest_sec_xbrl.py`) |
| UK Global (USD) | `HSBC`, `STAN` | `IFRS_9` | USD | Official IR Excel Data Packs (`src/parse_ifrs_datapack.py`, `src/fetch_ifrs_datapacks.py`) |
| UK Domestic (GBP) | `BCS`, `NWG` | `IFRS_9` | GBP | Official IR Excel Data Packs translated via FRED `DEXUSUK` (`src/parse_gbp_ifrs.py`) |
| UK Domestic (GBP) | `LYG` | `IFRS_9` | GBP | SEC Form `6-K` IMS HTML translated via FRED `DEXUSUK` (`src/ingest_lyg_sec.py`) |
| Macro & FX | All 11 | N/A | USD / GBP | ALFRED real-time vintages (`DFF`, `UNRATE`, `DEXUSUK`) via `src/ingest_fred.py` |

No missing disclosures are backfilled with guesses. If a quarterly line isn't disclosed (such as `NIE_COMP` for UK IFRS 9 peers), the engine stores `NULL` and renders `N/A` in the UI.

## Accounting & Tie-Out Rules

Every ingested bank-quarter runs through strict `pytest` checks before anything updates:

- **Income Statement (US GAAP):** `$0.0000M` historical tie residuals within a `$1.5M` gate (`NII + NIR = NET_REV`, `NET_REV - NIE - PCL = PTI`, `PTI - TAX = NET_INC`).
- **Income Statement (IFRS 9):** Explicit `OTHER_IMPAIRMENT` and `ASSOCIATES_JV` pre-`PTI` bridge lines so native statements reconcile cleanly.
- **Balance Sheet & Capital:** `abs(TOTAL_ASSETS - (TOTAL_LIABILITIES + TOTAL_EQUITY)) <= $5.0M` across all 11 banks x 19 quarters. Standardized CET1 ratios show zero QoQ jumps above `1.5pp` across all 209 cells.
- **Cross-regime comparisons:** In the Compare Banks view, switching between US GAAP and IFRS 9 automatically flags the CECL vs. IFRS 9 provisioning difference and points users to **PPNR** (`NET_REV - NIE`). It also tags `GS` and `MS` as `IB & Wealth` so smaller loan books don't make credit cost ratios look misleading next to universal lenders.
- **Excel vs. DuckDB parity:** LibreOffice-recalculated `FY25_PSEUDO_OOS` and `FY26_9P3_ROLLING` lines match DuckDB within `$0.00005M` on `PCL` and `NET_INC` (test gate `<= $0.5M` / `$1.0M`).

## US Big-6 FY25 Actuals & Core Backtest Summary

Benchmarked against a Naive Trailing-4Q Core Persistence baseline (`SPLE_CORE` in `model_benchmarks`).

| Entity | FY25 `NET_REV` ($M) | Eff. Ratio | Comp Ratio | Credit Cost (`PCL/Rev`) | FY24 `BASE` Err | FY24 Naive Err | FY25 `BASE` Err | FY25 Naive Err |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **JPM** | 182,447.0 | 52.4% | 29.9% | 7.8% | -16.5% | -16.0% | -10.7% | -10.3% |
| **BAC** | 113,097.0 | 61.7% | 37.4% | 5.0% | -0.5% | +13.1% | -25.7% | -15.4% |
| **C** | 85,225.0 | 64.7% | 34.8% | 12.0% | +1.9% | +6.9% | -36.8% | -33.0% |
| **WFC** | 83,699.0 | 65.5% | 43.3% | 4.4% | -17.6% | -9.1% | -11.0% | -6.7% |
| **GS** | 58,283.0 | 64.4% | 32.4% | -1.9%* | -38.4% | -39.5% | -24.7% | -26.4% |
| **MS** | 70,645.0 | 68.4% | 41.4% | 0.5% | -25.0% | -26.4% | -29.1% | -30.7% |

*\*`GS` FY25 Credit Cost reflects the Q4 '25 Apple Card transition reserve release (`-$2,480.0M`, offset by a `-$2,260.0M` `NIR` markdown in FY25 10-K `0000886982-26-000091`).*

## FY25 Scenario Range vs. Naive Persistence (`NET_INC`, $M)

| Entity | Standard / CCY | `BEAR` | `BASE` | `BULL` | Naive | Reported Actual |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| **JPM** | US GAAP / USD | 33,144.5 | 50,946.6 | 55,037.6 | 51,185.8 | 57,048.0 |
| **BAC** | US GAAP / USD | 12,679.0 | 22,675.5 | 24,982.3 | 25,823.0 | 30,509.0 |
| **C** | US GAAP / USD | -1,869.1 | 9,135.3 | 11,094.9 | 9,679.3 | 14,455.0 |
| **WFC** | US GAAP / USD | 11,012.0 | 19,016.6 | 20,838.8 | 19,937.4 | 21,358.0 |
| **GS** | US GAAP / USD | 6,686.5 | 12,926.1 | 14,698.4 | 12,647.0 | 17,176.0 |
| **MS** | US GAAP / USD | 6,615.5 | 12,077.6 | 13,791.3 | 11,801.8 | 17,025.0 |
| **HSBC** | IFRS 9 / USD | 16,734.7 | 24,704.2 | 26,770.3 | 24,636.0 | 23,131.0 |
| **STAN** | IFRS 9 / USD | 3,000.0 | 4,711.7 | 5,171.9 | 4,454.0 | 5,097.0 |
| **BCS** | IFRS 9 / GBP to USD | 2,217.4 | 6,622.6 | 7,664.0 | 6,736.7 | 9,489.8 |
| **NWG** | IFRS 9 / GBP to USD | 4,494.5 | 5,887.5 | 6,226.4 | 6,001.5 | 7,704.6 |
| **LYG** | IFRS 9 / GBP to USD | 3,683.0 | 5,458.8 | 5,860.3 | 6,357.7 | 6,270.4 |

## Architecture

```
SEC EDGAR XBRL / 6-K + Official IR Data Packs + FRED ALFRED (DFF, UNRATE, DEXUSUK)
  -> DuckDB (output/jpmc_fpa.duckdb, centralized cutoff in src/config.py)
  -> Model & Variance Bridge Engines (src/model_engine.py, src/variance_bridge.py)
  -> 6-Tab Excel Workbooks (openpyxl + LibreOffice headless recalc)
  -> JSON Export (src/export_excel_preview.py, src/export_web_json.py)
  -> Zero-Server React/Vite App (web/)
  -> pytest Arithmetic, Balance Sheet, PiT & Readiness Gates
```

## Known Limitations

1. **Restated UK comparatives:** Official UK IR Data Packs carry restated comparative quarters published after the original cutoff. As a result, UK `FY24_ROLLING_ORIGIN` and `FY25_PSEUDO_OOS` backtests aren't strict filing-date Point-in-Time runs like the US Big-6.
2. **Manual `significant_items` curation:** One-offs (FDIC special assessments, Apple Card transition items) are curated from SEC filings and earnings releases. Some quarters remain flagged `UNSCREENED`.
3. **Heuristic macro sensitivities:** `nii_rate_sens_per_pp` and `pcl_unrate_mult` are parameterized assumptions rather than loan-level vintage loss models.
4. **Governance reference:** Uses Federal Reserve **SR 26-2** (April 2026) as a conceptual reference, not formal regulatory compliance.

## Quickstart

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

cd web
pnpm install
pnpm run build
```

To check if a new quarter's filings are ready across all 11 banks before advancing the cutoff in `src/config.py`:

```powershell
python src/check_cutoff_ready.py
```
