# IFRS 9 IR Data-Pack Sourcing (`HSBC` & `STAN`) — 19 Quarters (`2022-03-31` → `2026-09-30`)

Populated directly from official Investor Relations Quarterly Data Packs (`.xlsx`) in `data/ifrs/raw/` via [`src/parse_ifrs_datapack.py`](../../src/parse_ifrs_datapack.py) and ingested into DuckDB via [`src/ingest_ifrs_csv.py`](../../src/ingest_ifrs_csv.py). The 6 active US GAAP banks (`JPM`, `BAC`, `C`, `WFC`, `GS`, `MS`) remain untouched.

## Official Sources & Backfill Provenance

### HSBC Holdings (`HSBC`) — `Group income statement` tab (`19` quarters, `171` rows)
| Local Raw File | Source URL | Publication / `filing_date` | Quarters Used |
| :--- | :--- | :--- | :--- |
| `hsbc_4q2022.xlsx` | [4Q 2022 Data Pack](https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2022/annual/pdfs/hsbc-holdings-plc/230221-4q-2022-data-pack-excel.xlsx) | `2023-02-21` | `Q1'22`–`Q4'22` |
| `hsbc_4q2023.xlsx` | [4Q 2023 Data Pack](https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2023/annual/pdfs/hsbc-holdings-plc/240221-4q-2023-data-pack-excel.xlsx) | `2024-02-21` | `Q4'22`–`Q4'23` (IFRS 17 restated `Q4'22`) |
| `hsbc_4q2024.xlsx` | [4Q 2024 Data Pack](https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2024/annual/pdfs/hsbc-holdings-plc/250219-4q-2024-data-pack-excel.xlsx) | `2025-02-19` | `Q4'23`–`Q4'24` |
| `hsbc_4q2025.xlsx` | [4Q 2025 Data Pack](https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2025/annual/pdfs/hsbc-holdings-plc/260225-4q-2025-data-pack-excel.xlsx) | `2026-02-25` | `Q4'24`–`Q4'25` |
| `hsbc_datapack.xlsx` | [3Q 2026 Data Pack](https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2026/3q/pdfs/hsbc-holdings-plc/261027-3q-2026-data-pack-excel-file.xlsx) | `2026-10-27` | `Q3'25`–`Q3'26` |

### Standard Chartered (`STAN`) — (`19` quarters, `190` rows)
| Local Raw File | Source URL | Publication / `filing_date` | Tabs & Quarters Used |
| :--- | :--- | :--- | :--- |
| `stan_fy2022.xlsx` | [FY 2022 Data Pack](https://www.sc.com/en/uploads/sites/66/others/standard-chartered-plc-full-year-2022-data-pack.xlsx) | `2023-02-16` | `Statement of results` (statutory) + `Net interest margin` (`Q1'22`–`Q4'22`) |
| `stan_datapack.xlsx` | [Q3 2026 Data Pack](https://www.sc.com/en/uploads/sites/66/others/standard-chartered-plc-q3-2026-data-pack.xlsx) | `2026-10-29` | `Income statement` (`Q1'23`–`Q3'26`) |

## Schema, Sign Convention & Reconciling Bridge Lines

- **Long-format CSV schema:** `entity_id,accounting_regime,currency,period_end,fiscal_year,fiscal_quarter,filing_date,metric_id,value_m,source_url,ecl_stage_note`
- **Sign rule:** Expenses (`NIE`, `PCL`/ECL, `TAX`, `OTHER_IMPAIRMENT`) are stored **positive** to match US GAAP conventions. Revenues, `ASSOCIATES_JV`, `PTI`, and `NET_INC` retain natural sign (positive = income/profit, negative = loss).
- **Explicit IFRS bridge (`NET_REV - NIE - PCL - OTHER_IMPAIRMENT + ASSOCIATES_JV == PTI`):**
  - **`HSBC`:** `ASSOCIATES_JV` (*Share of profit in associates and JVs*).
  - **`STAN`:** `OTHER_IMPAIRMENT` (*Other impairment*, non-credit) + `ASSOCIATES_JV` (*Profit/(loss) from associates and JVs*).
- **Strict DuckDB gate (`src/ingest_ifrs_csv.py`):** Enforces `<= $1.5M` on `REV_DIFF`, bridged `PTI_DIFF`, and `NI_DIFF` across every populated quarter. Empty template CSVs (e.g., future `BCS`, `LYG`, `NWG`) are skipped cleanly.
