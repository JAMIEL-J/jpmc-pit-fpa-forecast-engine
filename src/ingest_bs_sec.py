"""Ingest US Big-6 Balance Sheet & Capital instant facts into raw_balance_sheet_items.

Metrics (all quarter-end stocks in USD $M; CET1_RATIO as decimal ratio or NULL):
  - TOTAL_ASSETS      (statement_type = 'BALANCE_SHEET')
  - TOTAL_LIABILITIES (statement_type = 'BALANCE_SHEET')
  - TOTAL_LOANS       (statement_type = 'BALANCE_SHEET')
  - TOTAL_DEPOSITS    (statement_type = 'BALANCE_SHEET')
  - TOTAL_EQUITY      (statement_type = 'BALANCE_SHEET')
  - CET1_RATIO        (statement_type = 'CAPITAL'; NULL when absent from companyfacts XBRL)

Uses SEC EDGAR `companyfacts` JSON instant facts (`start` absent, `end` = quarter-end)
and falls back to `FilingSummary.xml` Consolidated Balance Sheet `R*.htm` for Citigroup
2026 10-Qs (beyond companyfacts' 2025-12-31 cutoff). Never modifies raw_sec_line_items.
"""

from __future__ import annotations

import json
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import INGEST_MAX_PERIOD
from src.db import DB_PATH, get_connection, init_db
from src.ingest_sec import _filing_index_url, _get_sec_headers

US_BS_CIKS: dict[str, str] = {
    "JPM": "0000019617",
    "BAC": "0000070858",
    "C": "0000831001",
    "WFC": "0000072971",
    "GS": "0000886982",
    "MS": "0000895421",
}

QUARTERS = [
    f"{y}-{m}"
    for y in range(2022, int(INGEST_MAX_PERIOD[:4]) + 1)
    for m in ("03-31", "06-30", "09-30", "12-31")
    if f"{y}-{m}" <= INGEST_MAX_PERIOD
]
QSET = set(QUARTERS)
ALLOWED_FORMS = {"10-Q", "10-K", "10-Q/A", "10-K/A"}
BS_TOL_M = 5.0

TAG_PREFS: dict[str, list[str]] = {
    "TOTAL_ASSETS": ["Assets"],
    "TOTAL_LIABILITIES": ["Liabilities"],
    "TOTAL_LOANS": [
        "FinancingReceivableExcludingAccruedInterestAfterAllowanceForCreditLoss",
        "LoansAndLeasesReceivableNetReportedAmount",
        "FinancingReceivableExcludingAccruedInterestBeforeAllowanceForCreditLoss",
        "NotesReceivableNet",
    ],
    "TOTAL_DEPOSITS": ["Deposits"],
    "TOTAL_EQUITY": [
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "StockholdersEquity",
    ],
}

# Prefer equity tag matching TOTAL_ASSETS - TOTAL_LIABILITIES identity.
EQUITY_ORDER_OVERRIDE: dict[str, list[str]] = {
    "C": [
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "StockholdersEquity",
    ],
    "WFC": [
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "StockholdersEquity",
    ],
    "MS": [
        "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        "StockholdersEquity",
    ],
}


def _all_instant_facts(
    us_gaap: dict[str, object], tag: str
) -> dict[str, dict[str, tuple[float, str]]]:
    """Return {period_end: {filing_date: (val_usd_m, accn)}} for instant 10-Q/10-K facts."""
    obj = us_gaap.get(tag)
    if not isinstance(obj, dict):
        return {}
    usd_rows = obj.get("units", {}).get("USD", [])
    by_p: dict[str, dict[str, tuple[float, str]]] = {}
    for row in usd_rows:
        if "start" in row:
            continue
        p_end = row.get("end")
        if p_end not in QSET or row.get("form") not in ALLOWED_FORMS:
            continue
        filed = str(row.get("filed", ""))
        accn = str(row.get("accn", ""))
        val_m = round(float(row["val"]) / 1_000_000.0, 2)
        by_p.setdefault(p_end, {})[filed] = (val_m, accn)
    return by_p


def _latest_instant_facts(
    us_gaap: dict[str, object], tag: str
) -> dict[str, tuple[float, str, str]]:
    """Return {period_end: (val_usd_m, filing_date, accn)} for latest instant 10-Q/10-K fact."""
    all_f = _all_instant_facts(us_gaap, tag)
    best: dict[str, tuple[float, str, str]] = {}
    for p_end, fdict in all_f.items():
        latest_f = max(fdict)
        val_m, accn = fdict[latest_f]
        best[p_end] = (val_m, latest_f, accn)
    return best


def _clean_num(txt: str) -> float | None:
    s = txt.replace("\xa0", " ").replace("$", "").replace(",", "").strip()
    if not s or s in ("—", "-", "–"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _parse_bs_r_htm(url: str, headers: dict[str, str]) -> dict[str, float]:
    """Parse key balance-sheet rows from a Consolidated Balance Sheet R*.htm table."""
    resp = requests.get(url, headers=headers, timeout=30)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")
    table = soup.find("table", class_="report")
    if not table:
        return {}
    # Determine scale (millions vs billions vs thousands)
    hdr_text = table.get_text(" ", strip=True)[:400].lower()
    scale = 1.0
    if "in billions" in hdr_text:
        scale = 1000.0
    elif "in thousands" in hdr_text:
        scale = 0.001

    out: dict[str, float] = {}
    for tr in table.find_all("tr"):
        tds = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
        if len(tds) < 2:
            continue
        lbl = tds[0].lower()
        val = None
        for cell in tds[1:]:
            val = _clean_num(cell)
            if val is not None:
                break
        if val is None:
            continue
        val_m = round(val * scale, 2)

        if "TOTAL_ASSETS" not in out and lbl.startswith("total assets"):
            out["TOTAL_ASSETS"] = val_m
        elif "TOTAL_LIABILITIES" not in out and lbl.startswith("total liabilities") and "equity" not in lbl:
            out["TOTAL_LIABILITIES"] = val_m
        elif "TOTAL_DEPOSITS" not in out and (
            lbl.startswith("total deposits")
            or lbl == "deposits"
            or (lbl.startswith("deposits (") and "banks" not in lbl)
        ):
            out["TOTAL_DEPOSITS"] = val_m
        elif "TOTAL_EQUITY" not in out and (
            lbl.startswith("total equity")
            or lbl.startswith("total stockholders")
            or "citigroup’s stockholders" in lbl
            or "citigroup's stockholders" in lbl
        ):
            # Prefer total equity (incl. NCI) if encountered
            if lbl.startswith("total equity"):
                out["TOTAL_EQUITY"] = val_m
            elif "TOTAL_EQUITY" not in out:
                out["TOTAL_EQUITY"] = val_m
        elif "TOTAL_LOANS" not in out and (
            lbl == "net loans"
            or ("loans, net" in lbl and "allowance" not in lbl and "held-for-sale" not in lbl and "fair value" not in lbl)
            or lbl.startswith("total loans, net")
            or lbl.startswith("loans and leases, net")
        ):
            out["TOTAL_LOANS"] = val_m
    return out


def _fetch_bs_from_filing(
    entity_id: str,
    cik: str,
    rdate: str,
    fdate: str,
    accn: str,
    headers: dict[str, str],
) -> list[dict[str, object]]:
    """Fetch a single filing's Consolidated Balance Sheet R*.htm via FilingSummary.xml."""
    cik_int = int(cik)
    accn_nodash = accn.replace("-", "")
    base_dir = f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/"
    sum_url = urljoin(base_dir, "FilingSummary.xml")
    sr = requests.get(sum_url, headers=headers, timeout=30)
    if sr.status_code != 200:
        return []
    root = ET.fromstring(sr.content)
    bs_htm = None
    for rep in root.findall(".//Report"):
        sn = (rep.findtext("ShortName") or "").lower()
        hf = rep.findtext("HtmlFileName")
        if hf and "balance sheet" in sn and "parenthetical" not in sn and "condensed" not in sn:
            bs_htm = hf
            break
    if not bs_htm:
        for rep in root.findall(".//Report"):
            sn = (rep.findtext("ShortName") or "").lower()
            hf = rep.findtext("HtmlFileName")
            if hf and "balance sheet" in sn and "parenthetical" not in sn:
                bs_htm = hf
                break
    if not bs_htm:
        return []

    parsed = _parse_bs_r_htm(urljoin(base_dir, bs_htm), headers)
    idx_url = _filing_index_url(cik, accn)
    dt = datetime.strptime(rdate, "%Y-%m-%d")
    fy, fq = dt.year, (dt.month - 1) // 3 + 1
    return [
        {
            "entity_id": entity_id,
            "accounting_std": "US_GAAP",
            "reporting_ccy": "USD",
            "statement_type": "BALANCE_SHEET",
            "metric_id": mid,
            "period_end": rdate,
            "fiscal_year": fy,
            "fiscal_quarter": fq,
            "value": val,
            "filing_date": fdate,
            "source_tag": f"R_HTM:{bs_htm}",
            "source_url": idx_url,
        }
        for mid, val in parsed.items()
    ]


def _fetch_missing_via_xbrl(
    entity_id: str,
    cik: str,
    needed_periods: set[str],
    headers: dict[str, str],
    known_filings: dict[str, tuple[str, str]] | None = None,
) -> list[dict[str, object]]:
    """Fallback to FilingSummary.xml Consolidated Balance Sheet R*.htm for missing periods."""
    if not needed_periods:
        return []
    rows_out: list[dict[str, object]] = []
    # 1. Try known accession numbers directly (avoids SEC 424B2 pagination truncation, e.g., WFC).
    if known_filings:
        for rdate in sorted(list(needed_periods)):
            if rdate in known_filings:
                fdate, accn = known_filings[rdate]
                fetched = _fetch_bs_from_filing(entity_id, cik, rdate, fdate, accn, headers)
                if fetched:
                    rows_out.extend(fetched)
                    needed_periods.discard(rdate)
    if not needed_periods:
        return rows_out

    # 2. Fall back to submissions/recent for periods not yet in companyfacts (e.g., C 2026 10-Qs).
    sub_url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    sub = requests.get(sub_url, headers=headers, timeout=30).json()
    recent = sub["filings"]["recent"]
    for i, form in enumerate(recent["form"]):
        if form not in ALLOWED_FORMS:
            continue
        rdate = recent["reportDate"][i]
        if rdate not in needed_periods:
            continue
        accn = recent["accessionNumber"][i]
        fdate = recent["filingDate"][i]
        fetched = _fetch_bs_from_filing(entity_id, cik, rdate, fdate, accn, headers)
        if fetched:
            rows_out.extend(fetched)
            needed_periods.discard(rdate)
        if not needed_periods:
            break
    return rows_out


def ingest_us_balance_sheets(db_path: Path | str = DB_PATH) -> None:
    init_db(db_path)
    headers = _get_sec_headers()
    all_rows: list[dict[str, object]] = []

    for eid, cik in US_BS_CIKS.items():
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
        data = requests.get(url, headers=headers, timeout=45).json()
        us_gaap = data.get("facts", {}).get("us-gaap", {})

        by_mid_period: dict[tuple[str, str], dict[str, object]] = {}
        tags_used: dict[str, list[str]] = {}

        # First, resolve TOTAL_ASSETS / TOTAL_LIABILITIES / TOTAL_EQUITY from a COMMON filing_date
        # so retrospective restatements (e.g., WFC 2022-09-30) never cross-filing splice.
        a_all = _all_instant_facts(us_gaap, "Assets")
        l_all = _all_instant_facts(us_gaap, "Liabilities")
        eq_prefs = EQUITY_ORDER_OVERRIDE.get(eid, TAG_PREFS["TOTAL_EQUITY"])
        eq_tag_used: dict[str, int] = {}
        ale_count = 0
        for p_end in QUARTERS:
            af = a_all.get(p_end, {})
            lf = l_all.get(p_end, {})
            picked = None
            for eq_tag in eq_prefs:
                ef = _all_instant_facts(us_gaap, eq_tag).get(p_end, {})
                common = sorted(set(af) & set(lf) & set(ef), reverse=True)
                if common:
                    fdate = common[0]
                    if abs(af[fdate][0] - (lf[fdate][0] + ef[fdate][0])) <= BS_TOL_M:
                        picked = (fdate, eq_tag, af[fdate], lf[fdate], ef[fdate])
                        break
            if picked is not None:
                fdate, eq_tag, av, lv, ev = picked
                dt = datetime.strptime(p_end, "%Y-%m-%d")
                eq_tag_used[eq_tag] = eq_tag_used.get(eq_tag, 0) + 1
                ale_count += 1
                for mid, (val_m, accn), src_t in (
                    ("TOTAL_ASSETS", av, "us-gaap:Assets"),
                    ("TOTAL_LIABILITIES", lv, "us-gaap:Liabilities"),
                    ("TOTAL_EQUITY", ev, f"us-gaap:{eq_tag}"),
                ):
                    by_mid_period[(mid, p_end)] = {
                        "entity_id": eid,
                        "accounting_std": "US_GAAP",
                        "reporting_ccy": "USD",
                        "statement_type": "BALANCE_SHEET",
                        "metric_id": mid,
                        "period_end": p_end,
                        "fiscal_year": dt.year,
                        "fiscal_quarter": (dt.month - 1) // 3 + 1,
                        "value": val_m,
                        "filing_date": fdate,
                        "source_tag": src_t,
                        "source_url": _filing_index_url(cik, accn),
                    }
        tags_used["TOTAL_ASSETS"] = [f"Assets({ale_count})"] if ale_count else []
        tags_used["TOTAL_LIABILITIES"] = [f"Liabilities({ale_count})"] if ale_count else []
        tags_used["TOTAL_EQUITY"] = [f"{t}({c})" for t, c in eq_tag_used.items()]

        for mid in ("TOTAL_LOANS", "TOTAL_DEPOSITS"):
            prefs = TAG_PREFS[mid]
            chosen_tags: list[str] = []
            for tag in prefs:
                facts = _latest_instant_facts(us_gaap, tag)
                if not facts:
                    continue
                added = 0
                for p_end, (val_m, fdate, accn) in facts.items():
                    if (mid, p_end) in by_mid_period:
                        continue
                    dt = datetime.strptime(p_end, "%Y-%m-%d")
                    by_mid_period[(mid, p_end)] = {
                        "entity_id": eid,
                        "accounting_std": "US_GAAP",
                        "reporting_ccy": "USD",
                        "statement_type": "BALANCE_SHEET",
                        "metric_id": mid,
                        "period_end": p_end,
                        "fiscal_year": dt.year,
                        "fiscal_quarter": (dt.month - 1) // 3 + 1,
                        "value": val_m,
                        "filing_date": fdate,
                        "source_tag": f"us-gaap:{tag}",
                        "source_url": _filing_index_url(cik, accn),
                    }
                    added += 1
                if added:
                    chosen_tags.append(f"{tag}({added})")
            tags_used[mid] = chosen_tags

        # Check missing core quarters (e.g., C 2026 10-Qs, WFC loans) via R*.htm fallback
        missing_core = {
            p for p in QUARTERS
            if any(
                (m, p) not in by_mid_period
                for m in ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY", "TOTAL_LOANS", "TOTAL_DEPOSITS")
            )
        }
        known_filings: dict[str, tuple[str, str]] = {}
        for p_end in missing_core:
            # Pick the EARLIEST filing reporting p_end (that quarter's own 10-Q/10-K),
            # never a comparative filing from the following year (fixes C10).
            af = a_all.get(p_end, {})
            if af:
                earliest_f = min(af)
                _val_m, accn = af[earliest_f]
                known_filings[p_end] = (earliest_f, accn)
        fb_rows = _fetch_missing_via_xbrl(eid, cik, missing_core, headers, known_filings) if missing_core else []
        for r in fb_rows:
            key = (str(r["metric_id"]), str(r["period_end"]))
            if key not in by_mid_period:
                by_mid_period[key] = r

        # Store explicit NULL CET1_RATIO rows ONLY for filed quarters with TOTAL_ASSETS
        for p_end in QUARTERS:
            ref_row = by_mid_period.get(("TOTAL_ASSETS", p_end))
            if not ref_row:
                continue
            dt = datetime.strptime(p_end, "%Y-%m-%d")
            fdate = str(ref_row["filing_date"])
            surl = str(ref_row["source_url"])
            by_mid_period[("CET1_RATIO", p_end)] = {
                "entity_id": eid,
                "accounting_std": "US_GAAP",
                "reporting_ccy": "USD",
                "statement_type": "CAPITAL",
                "metric_id": "CET1_RATIO",
                "period_end": p_end,
                "fiscal_year": dt.year,
                "fiscal_quarter": (dt.month - 1) // 3 + 1,
                "value": None,
                "filing_date": fdate,
                "source_tag": "NULL:not_in_companyfacts_us_gaap",
                "source_url": surl,
            }

        # Verify A = L + E identity across every quarter where all 3 exist
        max_diff = 0.0
        max_p = ""
        checked = 0
        for p_end in QUARTERS:
            a = by_mid_period.get(("TOTAL_ASSETS", p_end), {}).get("value")
            l = by_mid_period.get(("TOTAL_LIABILITIES", p_end), {}).get("value")
            e = by_mid_period.get(("TOTAL_EQUITY", p_end), {}).get("value")
            if a is not None and l is not None and e is not None:
                diff = abs(float(a) - (float(l) + float(e)))
                checked += 1
                if diff > max_diff:
                    max_diff = diff
                    max_p = p_end

        print(f"\n[{eid}] BS tags: {tags_used}")
        print(f"  A=L+E tie ({checked} qtrs): max |diff| = ${max_diff:.2f}M (at {max_p}) -> {'PASS' if max_diff <= BS_TOL_M else 'FAIL'}")
        all_rows.extend(by_mid_period.values())

    with get_connection(db_path) as con:
        placeholders = ",".join("?" for _ in US_BS_CIKS)
        con.execute(f"DELETE FROM raw_balance_sheet_items WHERE entity_id IN ({placeholders});", list(US_BS_CIKS.keys()))
        con.executemany(
            """
            INSERT INTO raw_balance_sheet_items (
                entity_id, accounting_std, reporting_ccy, statement_type,
                metric_id, period_end, fiscal_year, fiscal_quarter,
                value, filing_date, source_tag, source_url
            ) VALUES (?, ?, ?, ?, ?, CAST(? AS DATE), ?, ?, ?, CAST(? AS DATE), ?, ?)
            ON CONFLICT (entity_id, metric_id, period_end, filing_date)
            DO UPDATE SET value = excluded.value, source_tag = excluded.source_tag, source_url = excluded.source_url;
            """,
            [
                (
                    r["entity_id"], r["accounting_std"], r["reporting_ccy"], r["statement_type"],
                    r["metric_id"], r["period_end"], r["fiscal_year"], r["fiscal_quarter"],
                    r["value"], r["filing_date"], r["source_tag"], r["source_url"],
                )
                for r in all_rows
            ],
        )
    print(f"\nUpserted {len(all_rows)} US GAAP balance-sheet/capital rows into raw_balance_sheet_items.")


if __name__ == "__main__":
    ingest_us_balance_sheets()
