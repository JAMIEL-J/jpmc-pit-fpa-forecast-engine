"""Ingest JPMorgan Chase US-GAAP quarterly line items from SEC EDGAR Company Facts."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

JPM_CIK = "0000019617"
SEC_COMPANYFACTS_URL = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{JPM_CIK}.json"
SEC_HEADERS = {"User-Agent": "JamielJ-FPA-Research jamieljahirhussain@gmail.com"}
MIN_PERIOD_END = "2022-01-01"

# Map internal metric_id -> (candidate XBRL us-gaap tags in priority order, display name)
METRIC_SPECS: dict[str, tuple[tuple[str, ...], str]] = {
    "NII": (("InterestIncomeExpenseNet", "NetInterestIncome"), "Net Interest Income"),
    "NIR": (("NoninterestIncome",), "Noninterest Revenue"),
    "NET_REV": (("RevenuesNetOfInterestExpense",), "Net Revenue"),
    "NIE": (("NoninterestExpense",), "Noninterest Expense"),
    "NIE_COMP": (("LaborAndRelatedExpense",), "Compensation & Benefits"),
    "PCL": (
        (
            "ProvisionForLoanLeaseAndOtherLosses",
            "ProvisionForCreditLosses",
            "ProvisionForLoanAndLeaseLosses",
        ),
        "Provision for Credit Losses",
    ),
    "PTI": (
        (
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        ),
        "Pre-Tax Income",
    ),
    "TAX": (("IncomeTaxExpenseBenefit",), "Income Tax Expense"),
    "NET_INC": (("NetIncomeLoss",), "Net Income"),
}


def _filing_index_url(accn: str) -> str:
    """Build the public SEC EDGAR filing index URL for an accession number."""
    cik_int = str(int(JPM_CIK))
    accn_no_dashes = accn.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_no_dashes}/{accn}-index.htm"


def _resolve_tag(us_gaap: dict, candidates: tuple[str, ...]) -> str:
    """Pick the first XBRL tag with >= 2022 10-K/10-Q USD facts."""
    for tag in candidates:
        if tag not in us_gaap:
            continue
        usd = us_gaap[tag].get("units", {}).get("USD", [])
        if any(
            x.get("end", "") >= MIN_PERIOD_END and x.get("form") in ("10-K", "10-Q")
            for x in usd
        ):
            return tag
    raise KeyError(f"No populated XBRL tag found among {candidates}")


def _extract_metric_rows(
    metric_id: str, line_item_name: str, facts_usd: list[dict]
) -> list[dict[str, object]]:
    """Extract standalone quarters (including derived Q4 = FY - 9M) with PiT tags."""
    # Keyed by (period_end, filing_date) so comparative restatements stay distinct
    standalone: dict[tuple[str, str], dict[str, object]] = {}
    ytd_9m: dict[int, list[tuple[str, float]]] = {}
    fy_10k: list[dict] = []

    for fact in facts_usd:
        form = fact.get("form")
        start_s = fact.get("start")
        end_s = fact.get("end")
        filed_s = fact.get("filed")
        if form not in ("10-K", "10-Q") or not start_s or not end_s or not filed_s:
            continue
        if end_s < MIN_PERIOD_END:
            continue

        start_d = date.fromisoformat(start_s)
        end_d = date.fromisoformat(end_s)
        days = (end_d - start_d).days
        val_m = float(fact["val"]) / 1_000_000.0
        fy = end_d.year
        fq = (end_d.month - 1) // 3 + 1

        if 80 <= days <= 100:
            key = (end_s, filed_s)
            standalone[key] = {
                "entity_id": "JPM",
                "accounting_std": "US_GAAP",
                "reporting_ccy": "USD",
                "metric_id": metric_id,
                "line_item_name": line_item_name,
                "segment": "CONSOLIDATED",
                "period_end": end_s,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "value_usd_m": val_m,
                "filing_type": form,
                "filing_date": filed_s,
                "source_url": _filing_index_url(fact["accn"]),
            }
        elif 260 <= days <= 280 and end_d.month == 9:
            ytd_9m.setdefault(fy, []).append((filed_s, val_m))
        elif 355 <= days <= 375 and form == "10-K" and end_d.month == 12:
            fy_10k.append(fact)

    # Derive standalone Q4 = FY - 9M for each 10-K filing unless directly reported
    for fact in fy_10k:
        end_s = fact["end"]
        filed_s = fact["filed"]
        fy = date.fromisoformat(end_s).year
        key = (end_s, filed_s)
        if key in standalone:
            continue

        # Use the latest 9M YTD filed on or before this 10-K filing_date
        candidates_9m = [
            (f_date, v) for f_date, v in ytd_9m.get(fy, []) if f_date <= filed_s
        ]
        if not candidates_9m:
            continue
        _, val_9m = max(candidates_9m, key=lambda item: item[0])
        val_fy = float(fact["val"]) / 1_000_000.0

        standalone[key] = {
            "entity_id": "JPM",
            "accounting_std": "US_GAAP",
            "reporting_ccy": "USD",
            "metric_id": metric_id,
            "line_item_name": line_item_name,
            "segment": "CONSOLIDATED",
            "period_end": end_s,
            "fiscal_year": fy,
            "fiscal_quarter": 4,
            "value_usd_m": round(val_fy - val_9m, 6),
            "filing_type": "10-K",
            "filing_date": filed_s,
            "source_url": _filing_index_url(fact["accn"]),
        }

    return list(standalone.values())


def fetch_sec_company_facts(timeout: int = 30) -> pd.DataFrame:
    """Download JPM Company Facts JSON and extract all configured P&L metrics."""
    resp = requests.get(SEC_COMPANYFACTS_URL, headers=SEC_HEADERS, timeout=timeout)
    resp.raise_for_status()
    us_gaap = resp.json()["facts"]["us-gaap"]

    all_rows: list[dict[str, object]] = []
    for metric_id, (candidates, display_name) in METRIC_SPECS.items():
        tag = _resolve_tag(us_gaap, candidates)
        facts_usd = us_gaap[tag]["units"]["USD"]
        all_rows.extend(_extract_metric_rows(metric_id, display_name, facts_usd))

    return pd.DataFrame(all_rows)


def ingest_sec(db_path: Path | str = DB_PATH) -> tuple[int, int, str, str]:
    """Ingest JPM SEC EDGAR line items into raw_sec_line_items."""
    init_db(db_path)
    df = fetch_sec_company_facts()

    with get_connection(db_path) as con:
        con.register("sec_df", df)
        con.execute(
            """
            INSERT INTO raw_sec_line_items (
                entity_id, accounting_std, reporting_ccy, metric_id,
                line_item_name, segment, period_end, fiscal_year,
                fiscal_quarter, value_usd_m, filing_type, filing_date, source_url
            )
            SELECT
                entity_id,
                accounting_std,
                reporting_ccy,
                metric_id,
                line_item_name,
                segment,
                CAST(period_end AS DATE),
                CAST(fiscal_year AS INTEGER),
                CAST(fiscal_quarter AS INTEGER),
                CAST(value_usd_m AS DOUBLE),
                filing_type,
                CAST(filing_date AS DATE),
                source_url
            FROM sec_df
            ON CONFLICT (entity_id, metric_id, segment, period_end, filing_date)
            DO UPDATE SET
                line_item_name = excluded.line_item_name,
                value_usd_m    = excluded.value_usd_m,
                filing_type    = excluded.filing_type,
                source_url     = excluded.source_url;
            """
        )
        total_rows, n_quarters, min_p, max_p = con.execute(
            """
            SELECT
                COUNT(*),
                COUNT(DISTINCT period_end),
                MIN(period_end),
                MAX(period_end)
            FROM raw_sec_line_items
            WHERE entity_id = 'JPM';
            """
        ).fetchone()

    return int(total_rows), int(n_quarters), str(min_p), str(max_p)


if __name__ == "__main__":
    total_rows, n_quarters, min_p, max_p = ingest_sec()
    print(f"Upserted SEC EDGAR data into {DB_PATH}:")
    print(f"  Total rows: {total_rows}")
    print(f"  Quarters  : {n_quarters} ({min_p} to {max_p})")
