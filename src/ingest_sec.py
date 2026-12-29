"""Ingest US-GAAP quarterly line items from SEC EDGAR Company Facts for multiple banks."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

ENTITY_CIKS: dict[str, str] = {
    "JPM": "0000019617",
    "GS": "0000886982",
}
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
SEC_HEADERS = {"User-Agent": "JamielJ-FPA-Research jamieljahirhussain@gmail.com"}
MIN_PERIOD_END = "2022-01-01"

VALID_FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A")

# Disclosed pre-tax significant / one-off items (signed impact on Reported metric)
SIGNIFICANT_ITEMS: list[tuple[str, str, str, str, float, str, str]] = [
    ("JPM", "2023-06-30", "NIR", "First Republic bargain purchase gain", 2700.0, "2023-08-03", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2023-12-31", "NIE", "FDIC special assessment", 2900.0, "2024-02-16", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2024-03-31", "NIE", "FDIC special assessment adjustment", 725.0, "2024-05-01", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2024-06-30", "NIR", "Visa share conversion net gain", 7900.0, "2024-08-02", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2024-06-30", "NIE", "JPMorgan Chase Foundation contribution", 1000.0, "2024-08-02", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2025-12-31", "PCL", "Apple Card forward-purchase provision", 2200.0, "2026-02-13", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("JPM", "2026-06-30", "NIR", "Visa ($4.6B) and equity ($1.0B) gains", 5600.0, "2026-08-06", "https://www.sec.gov/edgar/browse/?CIK=0000019617"),
    ("GS", "2023-06-30", "NIE", "GreenSky consumer goodwill impairment (10-K/10-Q)", 504.0, "2023-08-03", "https://www.sec.gov/edgar/browse/?CIK=0000886982"),
    ("GS", "2023-09-30", "NIE", "GreenSky intangible assets write-down (10-K/10-Q)", 506.0, "2023-11-03", "https://www.sec.gov/edgar/browse/?CIK=0000886982"),
    ("GS", "2023-12-31", "NIE", "FDIC special assessment", 529.0, "2024-02-23", "https://www.sec.gov/edgar/browse/?CIK=0000886982"),
    ("GS", "2024-03-31", "NIE", "FDIC special assessment adjustment", 71.0, "2024-05-03", "https://www.sec.gov/edgar/browse/?CIK=0000886982"),
]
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


def _filing_index_url(cik: str, accn: str) -> str:
    """Build the public SEC EDGAR filing index URL for an accession number."""
    cik_int = str(int(cik))
    accn_no_dashes = accn.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_no_dashes}/{accn}-index.htm"


def _resolve_tag(us_gaap: dict, candidates: tuple[str, ...]) -> str:
    """Pick the first XBRL tag with >= 2022 10-K/10-Q USD facts."""
    for tag in candidates:
        if tag not in us_gaap:
            continue
        usd = us_gaap[tag].get("units", {}).get("USD", [])
        if any(
            x.get("end", "") >= MIN_PERIOD_END and x.get("form") in VALID_FORMS
            for x in usd
        ):
            return tag
    raise KeyError(f"No populated XBRL tag found among {candidates}")


def _extract_metric_rows(
    entity_id: str,
    cik: str,
    metric_id: str,
    line_item_name: str,
    facts_usd: list[dict],
) -> list[dict[str, object]]:
    """Extract standalone quarters (including derived Q4 = FY - 9M) with PiT tags."""
    standalone: dict[tuple[str, str], dict[str, object]] = {}
    ytd_9m: dict[int, list[tuple[str, float]]] = {}
    fy_10k: list[dict] = []

    for fact in facts_usd:
        form = fact.get("form")
        start_s = fact.get("start")
        end_s = fact.get("end")
        filed_s = fact.get("filed")
        if form not in VALID_FORMS or not start_s or not end_s or not filed_s:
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
                "entity_id": entity_id,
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
                "source_url": _filing_index_url(cik, fact["accn"]),
            }
        elif 260 <= days <= 280 and end_d.month == 9:
            ytd_9m.setdefault(fy, []).append((filed_s, val_m))
        elif 355 <= days <= 375 and form in ("10-K", "10-K/A") and end_d.month == 12:
            fy_10k.append(fact)

    # Derive standalone Q4 = FY - 9M for each 10-K filing unless directly reported
    for fact in fy_10k:
        end_s = fact["end"]
        filed_s = fact["filed"]
        fy = date.fromisoformat(end_s).year
        key = (end_s, filed_s)
        if key in standalone:
            continue

        candidates_9m = [
            (f_date, v) for f_date, v in ytd_9m.get(fy, []) if f_date <= filed_s
        ]
        if not candidates_9m:
            continue
        _, val_9m = max(candidates_9m, key=lambda item: item[0])
        val_fy = float(fact["val"]) / 1_000_000.0

        standalone[key] = {
            "entity_id": entity_id,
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
            "source_url": _filing_index_url(cik, fact["accn"]),
        }

    return list(standalone.values())


def fetch_sec_company_facts(
    entity_id: str, cik: str, timeout: int = 30
) -> pd.DataFrame:
    """Download Company Facts JSON for an entity and extract all P&L metrics."""
    url = SEC_COMPANYFACTS_URL.format(cik=cik)
    resp = requests.get(url, headers=SEC_HEADERS, timeout=timeout)
    resp.raise_for_status()
    us_gaap = resp.json()["facts"]["us-gaap"]

    all_rows: list[dict[str, object]] = []
    for metric_id, (candidates, display_name) in METRIC_SPECS.items():
        tag = _resolve_tag(us_gaap, candidates)
        facts_usd = us_gaap[tag]["units"]["USD"]
        all_rows.extend(
            _extract_metric_rows(entity_id, cik, metric_id, display_name, facts_usd)
        )

    return pd.DataFrame(all_rows)


def _seed_significant_items(db_path: Path | str = DB_PATH) -> int:
    """Upsert disclosed significant/one-off items into significant_items."""
    df_sig = pd.DataFrame(
        SIGNIFICANT_ITEMS,
        columns=[
            "entity_id",
            "period_end",
            "metric_id",
            "item_name",
            "amount_usd_m",
            "filing_date",
            "source_url",
        ],
    )
    with get_connection(db_path) as con:
        con.register("sig_df", df_sig)
        con.execute(
            """
            INSERT INTO significant_items (
                entity_id, period_end, metric_id, item_name,
                amount_usd_m, filing_date, source_url
            )
            SELECT
                entity_id,
                CAST(period_end AS DATE),
                metric_id,
                item_name,
                CAST(amount_usd_m AS DOUBLE),
                CAST(filing_date AS DATE),
                source_url
            FROM sig_df
            ON CONFLICT (entity_id, period_end, metric_id, item_name)
            DO UPDATE SET
                amount_usd_m = excluded.amount_usd_m,
                filing_date  = excluded.filing_date,
                source_url   = excluded.source_url;
            """
        )
    return len(df_sig)


def ingest_sec(
    entity: str = "ALL", db_path: Path | str = DB_PATH
) -> dict[str, tuple[int, int, str, str]]:
    """Ingest SEC EDGAR line items for JPM, GS, or ALL into raw_sec_line_items."""
    init_db(db_path)
    _seed_significant_items(db_path)
    targets = (
        list(ENTITY_CIKS.items())
        if entity == "ALL"
        else [(entity, ENTITY_CIKS[entity])]
    )

    stats: dict[str, tuple[int, int, str, str]] = {}
    for entity_id, cik in targets:
        df = fetch_sec_company_facts(entity_id, cik)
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
                WHERE entity_id = ?;
                """,
                [entity_id],
            ).fetchone()
        stats[entity_id] = (int(total_rows), int(n_quarters), str(min_p), str(max_p))

    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest SEC EDGAR Company Facts")
    parser.add_argument(
        "--entity",
        choices=["JPM", "GS", "ALL"],
        default="ALL",
        help="Entity to ingest (default: ALL)",
    )
    args = parser.parse_args()

    results = ingest_sec(entity=args.entity)
    print(f"Upserted SEC EDGAR data into {DB_PATH}:")
    for eid, (total_rows, n_quarters, min_p, max_p) in results.items():
        print(f"  {eid}: {total_rows} rows across {n_quarters} quarters ({min_p} to {max_p})")
