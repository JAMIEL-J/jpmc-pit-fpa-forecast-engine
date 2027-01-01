"""Ingest US-GAAP quarterly line items from SEC EDGAR Company Facts (JPM, GS, MS).

Excluded entities (documented v1 companyfacts tier boundaries):
- BAC (0000070858): Q1 2023 PCL uses a custom `bac:` XBRL extension tag ($931.0M
  reported vs. $797.0M standard us-gaap tags in companyfacts, $134.0M gap).
- C   (0000831001): companyfacts stops at 2025-12-31 (no 2026 rows) and PCL omits
  HTM/AFS/HFS credit-loss components ($41M-$188M/qtr gap).
"""

from __future__ import annotations

import argparse
import os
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
    "MS": "0000895421",
    "WFC": "0000072971",
}
SEC_COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
def _get_sec_headers() -> dict[str, str]:
    """Return SEC EDGAR Fair Access headers; raise if SEC_USER_AGENT is unset (no placeholder domain)."""
    ua = os.environ.get("SEC_USER_AGENT", "").strip()
    if not ua or "example.com" in ua.lower():
        raise RuntimeError(
            "SEC_USER_AGENT environment variable must be set to a real contact string "
            "(e.g., 'YourName your-email@domain.com') per SEC EDGAR Fair Access policy."
        )
    return {"User-Agent": ua}
MIN_PERIOD_END = "2022-01-01"
VALID_FORMS = ("10-K", "10-Q", "10-K/A", "10-Q/A")

def _filing_index_url(cik: str, accn: str) -> str:
    """Build the public SEC EDGAR filing index URL for an accession number."""
    cik_int = str(int(cik))
    accn_no_dashes = accn.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_no_dashes}/{accn}-index.htm"


# Disclosed pre-tax significant / one-off items (signed impact on Reported metric).
# Manually curated from SEC 10-K/10-Q filings; URLs point to exact EDGAR accession index pages.
SIGNIFICANT_ITEMS: list[tuple[str, str, str, str, float, str, str]] = [
    ("JPM", "2023-06-30", "NIR", "First Republic bargain purchase gain", 2700.0, "2023-08-03", _filing_index_url(ENTITY_CIKS["JPM"], "0000019617-23-000432")),
    ("JPM", "2023-12-31", "NIE", "FDIC special assessment", 2900.0, "2024-02-16", _filing_index_url(ENTITY_CIKS["JPM"], "0000019617-24-000225")),
    ("JPM", "2024-03-31", "NIE", "FDIC special assessment adjustment", 725.0, "2024-05-01", _filing_index_url(ENTITY_CIKS["JPM"], "0000019617-24-000326")),
    ("JPM", "2024-06-30", "NIR", "Visa share conversion net gain", 7900.0, "2024-08-02", _filing_index_url(ENTITY_CIKS["JPM"], "0000019617-24-000453")),
    ("JPM", "2024-06-30", "NIE", "JPMorgan Chase Foundation contribution", 1000.0, "2024-08-02", _filing_index_url(ENTITY_CIKS["JPM"], "0000019617-24-000453")),
    ("JPM", "2025-12-31", "PCL", "Apple Card forward-purchase provision", 2200.0, "2026-02-13", _filing_index_url(ENTITY_CIKS["JPM"], "0001628280-26-008131")),
    ("JPM", "2026-06-30", "NIR", "Visa ($4.6B) and equity ($1.0B) gains", 5600.0, "2026-08-06", _filing_index_url(ENTITY_CIKS["JPM"], "0001628280-26-054343")),
    ("GS", "2023-06-30", "NIE", "GreenSky consumer goodwill impairment (10-K/10-Q)", 504.0, "2023-08-03", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-23-000008")),
    ("GS", "2023-09-30", "NIE", "GreenSky intangible assets write-down (10-K/10-Q)", 506.0, "2023-11-03", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-23-000011")),
    ("GS", "2023-12-31", "NIE", "FDIC special assessment", 529.0, "2024-02-23", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-24-000006")),
    ("GS", "2024-03-31", "NIE", "FDIC special assessment adjustment", 71.0, "2024-05-03", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-24-000016")),
    ("GS", "2025-12-31", "NIR", "Apple Card portfolio markdown & termination", -2260.0, "2026-02-25", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-26-000091")),
    ("GS", "2025-12-31", "PCL", "Apple Card transition reserve release", -2480.0, "2026-02-25", _filing_index_url(ENTITY_CIKS["GS"], "0000886982-26-000091")),
    ("MS", "2023-12-31", "NIE", "FDIC special assessment", 286.0, "2024-02-22", _filing_index_url(ENTITY_CIKS["MS"], "0000895421-24-000300")),
    ("MS", "2023-12-31", "NIE", "Legal charge (Q4 2023)", 249.0, "2024-02-22", _filing_index_url(ENTITY_CIKS["MS"], "0000895421-24-000300")),
    ("MS", "2024-03-31", "NIE", "FDIC special assessment adjustment", 42.0, "2024-05-03", _filing_index_url(ENTITY_CIKS["MS"], "0000895421-24-000322")),
    ("WFC", "2023-12-31", "NIE", "FDIC special assessment", 1900.0, "2024-02-20", _filing_index_url(ENTITY_CIKS["WFC"], "0000072971-24-000064")),
    ("WFC", "2024-03-31", "NIE", "FDIC special assessment adjustment", 284.0, "2024-05-02", _filing_index_url(ENTITY_CIKS["WFC"], "0000072971-24-000129")),
    ("BAC", "2023-12-31", "NIE", "FDIC special assessment", 2100.0, "2024-02-20", _filing_index_url("0000070858", "0000070858-24-000122")),
    ("BAC", "2024-03-31", "NIE", "FDIC special assessment adjustment", 700.0, "2024-04-30", _filing_index_url("0000070858", "0000070858-24-000156")),
    ("C", "2023-12-31", "NIE", "FDIC special assessment", 1700.0, "2024-02-23", _filing_index_url("0000831001", "0000831001-24-000033")),
    ("C", "2024-03-31", "NIE", "FDIC special assessment adjustment", 251.0, "2024-05-03", _filing_index_url("0000831001", "0000831001-24-000051")),
]

BASE_METRIC_SPECS: dict[str, tuple[tuple[str, ...], str]] = {
    "NII": (("InterestIncomeExpenseNet",), "Net Interest Income"),
    "NIR": (("NoninterestIncome",), "Noninterest Revenue"),
    "NET_REV": (("RevenuesNetOfInterestExpense",), "Net Revenue"),
    "NIE": (("NoninterestExpense",), "Noninterest Expense"),
    "NIE_COMP": (("LaborAndRelatedExpense",), "Compensation & Benefits"),
    "PCL": (("ProvisionForLoanLeaseAndOtherLosses",), "Provision for Credit Losses"),
    "PTI": (
        (
            "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        ),
        "Pre-Tax Income",
    ),
    "TAX": (("IncomeTaxExpenseBenefit",), "Income Tax Expense"),
    "NET_INC": (("NetIncomeLoss",), "Net Income"),
}

# Entity-specific tag overrides: tuple of tags = summed composite;
# pipe-separated string "tagA|tagB" = priority fallback within a single component.
ENTITY_OVERRIDES: dict[str, dict[str, tuple[str, ...]]] = {
    "MS": {
        "PCL": (
            "FinancingReceivableExcludingAccruedInterestCreditLossExpenseReversal|ProvisionForLoanLossesExpensed",
            "OffBalanceSheetCreditLossLiabilityCreditLossExpenseReversal",
        ),
        # ProfitLoss matches PTI - TAX; NetIncomeLoss excludes ~$38M-$56M/qtr NCI
        "NET_INC": ("ProfitLoss",),
    },
    "WFC": {
        # LaborAndRelatedExpense only begins Q3 2024; CompensationExpenseExcludingCostOfGoodAndServiceSold covers all 19 quarters.
        "NIE_COMP": ("CompensationExpenseExcludingCostOfGoodAndServiceSold",),
        # ProfitLoss stops after Q3 2024; IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest
        # ties PTI - TAX to $0.0M across all 19 quarters (includes NCI, matching MS basis).
        "NET_INC": ("IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest",),
    },
}



def _extract_single_tag_rows(
    entity_id: str,
    cik: str,
    metric_id: str,
    line_item_name: str,
    facts_usd: list[dict],
) -> dict[tuple[str, str], dict[str, object]]:
    """Extract standalone quarters (including derived Q3=9M-6M and Q4=FY-9M) for one tag."""
    standalone: dict[tuple[str, str], dict[str, object]] = {}
    ytd_6m: dict[int, list[tuple[str, float]]] = {}
    ytd_9m_facts: list[dict] = []
    ytd_9m_vals: dict[int, list[tuple[str, float]]] = {}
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
            standalone[(end_s, filed_s)] = {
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
        elif 170 <= days <= 190 and end_d.month == 6:
            ytd_6m.setdefault(fy, []).append((filed_s, val_m))
        elif 260 <= days <= 280 and end_d.month == 9:
            ytd_9m_vals.setdefault(fy, []).append((filed_s, val_m))
            ytd_9m_facts.append(fact)
        elif 355 <= days <= 375 and form in ("10-K", "10-K/A") and end_d.month == 12:
            fy_10k.append(fact)

    # Derive standalone Q3 = 9M - 6M if standalone Q3 was omitted on that 10-Q filing_date
    for fact in ytd_9m_facts:
        end_s = fact["end"]
        filed_s = fact["filed"]
        fy = date.fromisoformat(end_s).year
        key = (end_s, filed_s)
        if key in standalone:
            continue
        candidates_6m = [
            (f_date, v) for f_date, v in ytd_6m.get(fy, []) if f_date <= filed_s
        ]
        if not candidates_6m:
            continue
        _, val_6m = max(candidates_6m, key=lambda item: item[0])
        val_9m = float(fact["val"]) / 1_000_000.0
        standalone[key] = {
            "entity_id": entity_id,
            "accounting_std": "US_GAAP",
            "reporting_ccy": "USD",
            "metric_id": metric_id,
            "line_item_name": line_item_name,
            "segment": "CONSOLIDATED",
            "period_end": end_s,
            "fiscal_year": fy,
            "fiscal_quarter": 3,
            "value_usd_m": round(val_9m - val_6m, 6),
            "filing_type": fact["form"],
            "filing_date": filed_s,
            "source_url": _filing_index_url(cik, fact["accn"]),
        }

    # Derive standalone Q4 = FY - 9M for each 10-K filing unless directly reported.
    # Guard against splicing pre-reclass 9M with post-reclass FY (e.g., GS FY24 NII).
    for fact in fy_10k:
        end_s = fact["end"]
        filed_s = fact["filed"]
        fy = date.fromisoformat(end_s).year
        key = (end_s, filed_s)
        if key in standalone:
            continue

        candidates_9m = [
            (f_date, v) for f_date, v in ytd_9m_vals.get(fy, []) if f_date <= filed_s
        ]
        if not candidates_9m:
            continue
        best_9m_date, val_9m = max(candidates_9m, key=lambda item: item[0])
        val_fy = float(fact["val"]) / 1_000_000.0

        # If a later 9M filing restated 9M by >$1.5M while a later comparative FY matches
        # this FY within $1.5M, then this 10-K already reflects the new basis and pairing
        # with the old 9M would dump the entire reclassification into Q4.
        later_9m_restated = any(
            abs(v_later - val_9m) > 1.5
            for f_later, v_later in ytd_9m_vals.get(fy, [])
            if f_later > filed_s
        )
        later_fy_same = any(
            abs((float(f2["val"]) / 1_000_000.0) - val_fy) <= 1.5
            for f2 in fy_10k
            if date.fromisoformat(f2["end"]).year == fy and f2["filed"] > filed_s
        )
        if later_9m_restated and later_fy_same:
            continue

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
            "filing_type": fact["form"],
            "filing_date": filed_s,
            "source_url": _filing_index_url(cik, fact["accn"]),
        }

    return standalone


def _extract_tag_spec_rows(
    entity_id: str,
    cik: str,
    metric_id: str,
    line_item_name: str,
    tag_spec: str,
    us_gaap: dict,
) -> dict[tuple[str, str], dict[str, object]]:
    """Extract rows for a tag spec supporting 'primary|fallback' priority order."""
    merged: dict[tuple[str, str], dict[str, object]] = {}
    for tag in reversed(tag_spec.split("|")):
        if tag in us_gaap:
            merged.update(
                _extract_single_tag_rows(
                    entity_id, cik, metric_id, line_item_name, us_gaap[tag]["units"]["USD"]
                )
            )
    return merged


def _extract_composite_rows(
    entity_id: str,
    cik: str,
    metric_id: str,
    line_item_name: str,
    tag_list: tuple[str, ...],
    us_gaap: dict,
) -> list[dict[str, object]]:
    """Extract and sum a composite metric across multiple XBRL tag specs."""
    component_maps = [
        _extract_tag_spec_rows(
            entity_id, cik, metric_id, line_item_name, spec, us_gaap
        )
        for spec in tag_list
    ]
    if len(component_maps) == 1:
        return list(component_maps[0].values())

    primary = component_maps[0]
    merged: list[dict[str, object]] = []
    for (end_s, filed_s), base_row in primary.items():
        total_val = float(base_row["value_usd_m"])
        for other_map in component_maps[1:]:
            if (end_s, filed_s) in other_map:
                total_val += float(other_map[(end_s, filed_s)]["value_usd_m"])
            else:
                prior = [
                    (f_d, r["value_usd_m"])
                    for (e_d, f_d), r in other_map.items()
                    if e_d == end_s and f_d <= filed_s
                ]
                if prior:
                    total_val += float(max(prior, key=lambda x: x[0])[1])
        row_copy = dict(base_row)
        row_copy["value_usd_m"] = round(total_val, 6)
        merged.append(row_copy)
    return merged


def fetch_sec_company_facts(
    entity_id: str, cik: str, timeout: int = 30
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Download Company Facts JSON for an entity and extract all P&L metrics."""
    url = SEC_COMPANYFACTS_URL.format(cik=cik)
    resp = requests.get(url, headers=_get_sec_headers(), timeout=timeout)
    resp.raise_for_status()
    us_gaap = resp.json()["facts"]["us-gaap"]

    overrides = ENTITY_OVERRIDES.get(entity_id, {})
    all_rows: list[dict[str, object]] = []
    resolved_tags: dict[str, str] = {}

    for metric_id, (default_tags, display_name) in BASE_METRIC_SPECS.items():
        tags = overrides.get(metric_id, default_tags)
        for spec in tags:
            if not any(t in us_gaap for t in spec.split("|")):
                raise KeyError(f"[{entity_id}] Missing XBRL tag {spec} for {metric_id}")
        resolved_tags[metric_id] = " + ".join(tags)
        all_rows.extend(
            _extract_composite_rows(
                entity_id, cik, metric_id, display_name, tags, us_gaap
            )
        )

    return pd.DataFrame(all_rows), resolved_tags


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
) -> dict[str, tuple[int, int, str, str, dict[str, str]]]:
    """Ingest SEC EDGAR line items for JPM, GS, MS, or ALL."""
    init_db(db_path)
    _seed_significant_items(db_path)
    targets = (
        list(ENTITY_CIKS.items())
        if entity == "ALL"
        else [(entity, ENTITY_CIKS[entity])]
    )

    stats: dict[str, tuple[int, int, str, str, dict[str, str]]] = {}
    for entity_id, cik in targets:
        df, resolved_tags = fetch_sec_company_facts(entity_id, cik)
        with get_connection(db_path) as con:
            con.execute(
                "DELETE FROM raw_sec_line_items WHERE entity_id = ?;",
                [entity_id],
            )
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
        stats[entity_id] = (
            int(total_rows),
            int(n_quarters),
            str(min_p),
            str(max_p),
            resolved_tags,
        )

    return stats


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest SEC EDGAR Company Facts")
    parser.add_argument(
        "--entity",
        choices=[*ENTITY_CIKS.keys(), "ALL"],
        default="ALL",
        help="Entity to ingest (default: ALL)",
    )
    args = parser.parse_args()

    results = ingest_sec(entity=args.entity)
    print(f"Upserted SEC EDGAR data into {DB_PATH}:")
    for eid, (total_rows, n_quarters, min_p, max_p, tags) in results.items():
        print(f"\n  [{eid}] {total_rows} rows across {n_quarters} quarters ({min_p} to {max_p})")
        for mid, tag_str in tags.items():
            print(f"    {mid:8s} -> {tag_str}")
