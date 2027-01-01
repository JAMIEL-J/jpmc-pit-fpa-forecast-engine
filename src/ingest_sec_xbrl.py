"""Fallback SEC EDGAR FilingSummary.xml / R*.htm XBRL Income Statement parser.

Unblocks entities whose standard `companyfacts` JSON omits custom extension tags
(e.g., BAC `bac:` PCL tag) or lags behind recent 10-Q filings (e.g., C 2026 Q1-Q3).
Uses only Python stdlib (`html.parser`, `xml.etree.ElementTree`) plus `requests`/`pandas`.
"""

from __future__ import annotations

import argparse
import html
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime
from html.parser import HTMLParser
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db
from src.ingest_sec import (
    MIN_PERIOD_END,
    VALID_FORMS,
    _filing_index_url,
    _get_sec_headers,
)

FALLBACK_CIKS: dict[str, str] = {
    "BAC": "0000070858",
    "C": "0000831001",
}

SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
SUBMISSIONS_FILE_URL = "https://data.sec.gov/submissions/{name}"
ARCHIVE_BASE = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nd}"
RATE_LIMIT_SLEEP_S = 0.14
GAAP_TIE_TOL_M = 1.5

# Priority-ordered defref XBRL tag candidates (exact match against R*.htm defref_ ids).
# Custom extension tags are included alongside standard us-gaap tags.
METRIC_TAG_CANDIDATES: dict[str, tuple[tuple[str, ...], str]] = {
    "NII": (
        ("us-gaap_InterestIncomeExpenseNet",),
        "Net Interest Income",
    ),
    "NIR": (
        ("us-gaap_NoninterestIncome",),
        "Noninterest Revenue",
    ),
    "NET_REV": (
        (
            "us-gaap_RevenuesNetOfInterestExpense",
            "us-gaap_Revenues",
        ),
        "Net Revenue",
    ),
    "NIE": (
        ("us-gaap_NoninterestExpense",),
        "Noninterest Expense",
    ),
    "NIE_COMP": (
        (
            "us-gaap_LaborAndRelatedExpense",
            "us-gaap_CompensationExpenseExcludingCostOfGoodAndServiceSold",
        ),
        "Compensation & Benefits",
    ),
    "PCL": (
        (
            "us-gaap_ProvisionForLoanLeaseAndOtherLosses",
            "bac_FinancingReceivableExcludingAccruedInterestAndOffBalanceSheetLiabilityCreditLossProvisionReversal",
            "bac_FinancingReceivableAndOffBalanceSheetLiabilityCreditLossProvisionReversal",
            "c_ProvisionForCreditLossBenefitsAndClaimsExpenseReversal",
            "c_ProvisionForCreditLossesAndBenefitsAndClaims",
        ),
        "Provision for Credit Losses",
    ),
    "PTI": (
        (
            "us-gaap_IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest",
        ),
        "Pre-Tax Income",
    ),
    "TAX": (
        ("us-gaap_IncomeTaxExpenseBenefit",),
        "Income Tax Expense",
    ),
    "NET_INC": (
        (
            "us-gaap_IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest",
            "us-gaap_ProfitLoss",
            "us-gaap_NetIncomeLoss",
        ),
        "Net Income",
    ),
}

ENTITY_TAG_PREFERENCES: dict[str, dict[str, tuple[str, ...]]] = {
    "BAC": {
        "NET_INC": ("us-gaap_NetIncomeLoss", "us-gaap_ProfitLoss"),
        "NET_REV": ("us-gaap_Revenues", "us-gaap_RevenuesNetOfInterestExpense"),
    },
    "C": {
        "NET_INC": (
            "us-gaap_IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest",
            "us-gaap_ProfitLoss",
            "us-gaap_NetIncomeLoss",
        ),
        "PCL": (
            "c_ProvisionForCreditLossBenefitsAndClaimsExpenseReversal",
            "us-gaap_ProvisionForLoanLeaseAndOtherLosses",
        ),
    },
}

_DATE_RE = re.compile(r"([A-Z][a-z]{2}\.?\s+\d{1,2},\s+\d{4})")
_MONTHS_RE = re.compile(r"(\d+)\s+Months?\s+Ended", re.I)
_DEFREF_RE = re.compile(r"defref_([^\"'\s\)]+)")
_NUM_RE = re.compile(r"^\(?\$?\s*-?[\d,]+(?:\.\d+)?\)?$")


class _ReportTableParser(HTMLParser):
    """Minimal parser for SEC EDGAR R*.htm `<table class='report'>`."""

    def __init__(self) -> None:
        super().__init__()
        self.in_report = False
        self.table_depth = 0
        self.in_row = False
        self.in_cell = False
        self.cur_row: list[tuple[str, int]] = []
        self.cur_defref = ""
        self.cur_text: list[str] = []
        self.cur_colspan = 1
        self.rows: list[tuple[str, list[tuple[str, int]]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        ad = dict(attrs)
        if tag == "table":
            if not self.in_report and "report" in (ad.get("class") or "").split():
                self.in_report = True
                self.table_depth = 1
            elif self.in_report:
                self.table_depth += 1
        elif self.in_report and self.table_depth == 1:
            if tag == "tr":
                self.in_row = True
                self.cur_row = []
                self.cur_defref = ""
            elif self.in_row and tag in ("td", "th"):
                self.in_cell = True
                self.cur_text = []
                try:
                    self.cur_colspan = int(ad.get("colspan") or 1)
                except ValueError:
                    self.cur_colspan = 1
            elif self.in_row and tag == "a":
                onclick = ad.get("onclick") or ""
                m = _DEFREF_RE.search(onclick)
                if m and not self.cur_defref:
                    self.cur_defref = m.group(1)

    def handle_endtag(self, tag: str) -> None:
        if not self.in_report:
            return
        if tag == "table":
            self.table_depth -= 1
            if self.table_depth == 0:
                self.in_report = False
        elif self.table_depth == 1:
            if tag in ("td", "th") and self.in_cell:
                txt = html.unescape("".join(self.cur_text)).replace("\xa0", " ")
                txt = re.sub(r"\s+", " ", txt).strip()
                self.cur_row.append((txt, self.cur_colspan))
                self.in_cell = False
            elif tag == "tr" and self.in_row:
                if self.cur_row:
                    self.rows.append((self.cur_defref, self.cur_row))
                self.in_row = False

    def handle_data(self, data: str) -> None:
        if self.in_cell:
            self.cur_text.append(data)


def _sec_get(url: str, headers: dict[str, str], timeout: int = 30) -> requests.Response:
    time.sleep(RATE_LIMIT_SLEEP_S)
    resp = requests.get(url, headers=headers, timeout=timeout)
    resp.raise_for_status()
    return resp


def _collect_filings_from_block(
    block: dict, min_report_date: str, seen: set[str], out: list[tuple[str, str, str, str]]
) -> None:
    forms = block.get("form", [])
    report_dates = block.get("reportDate", [])
    filing_dates = block.get("filingDate", [])
    accns = block.get("accessionNumber", [])
    for i, form in enumerate(forms):
        if form not in VALID_FORMS:
            continue
        rdate = report_dates[i] or ""
        fdate = filing_dates[i] or ""
        accn = accns[i] or ""
        if not rdate or rdate < min_report_date or not accn or accn in seen:
            continue
        seen.add(accn)
        out.append((rdate, fdate, form, accn))


def list_submissions_filings(
    cik: str, headers: dict[str, str], min_report_date: str = MIN_PERIOD_END
) -> list[tuple[str, str, str, str]]:
    """Return sorted (reportDate, filingDate, form, accn) tuples >= min_report_date."""
    sub = _sec_get(SUBMISSIONS_URL.format(cik=cik), headers).json()
    seen: set[str] = set()
    filings: list[tuple[str, str, str, str]] = []

    _collect_filings_from_block(sub["filings"]["recent"], min_report_date, seen, filings)
    for f_meta in sub["filings"].get("files", []):
        if (f_meta.get("filingTo") or "") < min_report_date:
            continue
        print(f"  Scanning archive {f_meta['name']} ({f_meta.get('filingFrom')}..{f_meta.get('filingTo')})...", flush=True)
        older = _sec_get(SUBMISSIONS_FILE_URL.format(name=f_meta["name"]), headers).json()
        _collect_filings_from_block(older, min_report_date, seen, filings)

    return sorted(filings)


def _find_income_stmt_html(cik_int: int, accn_nd: str, headers: dict[str, str]) -> str | None:
    """Locate the Consolidated Statement of Income R*.htm filename via FilingSummary.xml."""
    fs_url = f"{ARCHIVE_BASE.format(cik_int=cik_int, accn_nd=accn_nd)}/FilingSummary.xml"
    xml_bytes = _sec_get(fs_url, headers).content
    root = ET.fromstring(xml_bytes)

    for rep in root.findall(".//Report"):
        sn = (rep.findtext("ShortName") or "").lower()
        hf = rep.findtext("HtmlFileName") or ""
        if not hf:
            continue
        if any(bad in sn for bad in ("comprehensive", "parenthetical", "segment", "equity", "cash flow", "balance")):
            continue
        if any(good in sn for good in ("statement of income", "statements of income", "statement of earnings", "statements of earnings", "statement of operations")):
            return hf
    return None


def _parse_money(text: str) -> float | None:
    s = text.strip()
    if not s or s in ("-", "—", "–", "—"):
        return None
    if not _NUM_RE.match(s):
        return None
    neg = s.startswith("(") and s.endswith(")")
    cleaned = s.replace("(", "").replace(")", "").replace("$", "").replace(",", "").strip()
    try:
        val = float(cleaned)
    except ValueError:
        return None
    return -val if neg else val


def _parse_date_label(text: str) -> str | None:
    m = _DATE_RE.search(text)
    if not m:
        return None
    raw = m.group(1).replace(".", "")
    for fmt in ("%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def _parse_income_statement_rhtm(
    html_text: str,
) -> tuple[list[tuple[int, int, str]], dict[str, dict[tuple[int, str], float]]]:
    """Parse R*.htm into column specs [(col_idx, months, end_iso)] and tag -> {(months, end_iso): val_m}."""
    parser = _ReportTableParser()
    parser.feed(html_text)
    if len(parser.rows) < 3:
        return [], {}

    # Detect header rows: row with "Months Ended" and row with dates.
    # Also detect scale (in Millions vs in Thousands).
    header_title = " ".join(t for t, _ in parser.rows[0][1]).lower()
    scale = 1.0
    if "in thousands" in header_title or "$ in thousands" in header_title:
        scale = 1.0 / 1000.0

    # Expand colspans precisely for BOTH header rows so multi-column date spans
    # (e.g., C 2023-09-30 10-Q where '9 Months Ended' dates have colspan=2) NEVER shift
    # into 3 Months Ended columns.
    months_by_col: dict[int, int] = {}
    months_row_total = 0
    date_cells: list[tuple[int, int, str]] = []  # (offset_in_date_row, span, end_iso)
    date_row_total = 0
    header_end_idx = 0

    for r_i, (defref, row_cells) in enumerate(parser.rows[:5]):
        if defref:
            break
        row_has_months = any(_MONTHS_RE.search(t) for t, _ in row_cells)
        row_has_dates = any(_parse_date_label(t) for t, _ in row_cells)

        if row_has_months:
            cursor = 0
            for text, span in row_cells:
                mm = _MONTHS_RE.search(text)
                if mm:
                    for k in range(span):
                        months_by_col[cursor + k] = int(mm.group(1))
                cursor += span
            months_row_total = cursor
            header_end_idx = r_i + 1
        if row_has_dates:
            cursor = 0
            for text, span in row_cells:
                dd = _parse_date_label(text)
                if dd:
                    date_cells.append((cursor, span, dd))
                cursor += span
            date_row_total = cursor
            header_end_idx = r_i + 1

    if not date_cells:
        return [], {}

    # Date rows omit leading label/footnote columns; align relative to total header span.
    leading_offset = max(0, months_row_total - date_row_total) if months_row_total else 1
    col_specs: list[tuple[int, int, str]] = []
    for d_off, _span, end_iso in date_cells:
        abs_col = leading_offset + d_off
        m_cnt = months_by_col.get(abs_col, 12)
        col_specs.append((abs_col, m_cnt, end_iso))

    data_by_tag: dict[str, dict[tuple[int, str], float]] = {}
    for defref, row_cells in parser.rows[header_end_idx:]:
        if not defref:
            continue
        # Keep label cell intact so physical indices match abs_col 1-for-1
        expanded: list[str] = []
        for text, span in row_cells:
            expanded.extend([text] * span)

        vals: dict[tuple[int, str], float] = {}
        for abs_col, m_cnt, end_iso in col_specs:
            if abs_col < len(expanded):
                num = _parse_money(expanded[abs_col])
                if num is not None:
                    vals[(m_cnt, end_iso)] = round(num * scale, 6)
        if vals:
            # Prefer first occurrence (main statement line) over duplicate footnote lines
            data_by_tag.setdefault(defref, vals)

    return col_specs, data_by_tag


def ingest_fallback_entity(
    entity_id: str,
    cik: str,
    headers: dict[str, str],
    db_path: Path | str = DB_PATH,
) -> tuple[pd.DataFrame, dict[str, str]]:
    """Fetch all 10-K/10-Q R*.htm income statements since 2022-01-01 and derive standalone quarters."""
    cik_int = int(cik)
    filings = list_submissions_filings(cik, headers, MIN_PERIOD_END)
    print(f"[{entity_id}] Found {len(filings)} 10-K/10-Q filings >= {MIN_PERIOD_END}")

    prefs = ENTITY_TAG_PREFERENCES.get(entity_id, {})
    metric_tag_lists = {
        mid: prefs.get(mid, default_tags)
        for mid, (default_tags, _name) in METRIC_TAG_CANDIDATES.items()
    }

    # Collect 3M, 9M, and 12M observations keyed by (metric_id, end_iso, filing_date)
    q_standalone: dict[tuple[str, str, str], dict[str, object]] = {}
    ytd_9m: dict[tuple[str, int], list[tuple[str, float]]] = {}
    fy_12m: list[tuple[str, int, str, str, str, float]] = []
    tags_used: dict[str, set[str]] = {m: set() for m in METRIC_TAG_CANDIDATES}

    for rdate, fdate, form, accn in filings:
        print(f"  [{entity_id}] Fetching {rdate} {form} ({accn})...", flush=True)
        accn_nd = accn.replace("-", "")
        r_file = _find_income_stmt_html(cik_int, accn_nd, headers)
        if not r_file:
            print(f"  WARN [{entity_id}] No Income Statement report in {rdate} {form} ({accn})")
            continue
        r_url = f"{ARCHIVE_BASE.format(cik_int=cik_int, accn_nd=accn_nd)}/{r_file}"
        html_text = _sec_get(r_url, headers).text
        col_specs, data_by_tag = _parse_income_statement_rhtm(html_text)
        src_url = _filing_index_url(cik, accn)

        for mid, (_def_tags, disp_name) in METRIC_TAG_CANDIDATES.items():
            chosen_tag = next((t for t in metric_tag_lists[mid] if t in data_by_tag), None)
            if not chosen_tag:
                continue
            tags_used[mid].add(chosen_tag)
            vals_map = data_by_tag[chosen_tag]

            for (m_cnt, end_iso), val_m in vals_map.items():
                if end_iso < MIN_PERIOD_END:
                    continue
                end_d = date.fromisoformat(end_iso)
                fy = end_d.year
                fq = (end_d.month - 1) // 3 + 1
                if m_cnt == 3:
                    q_standalone[(mid, end_iso, fdate)] = {
                        "entity_id": entity_id,
                        "accounting_std": "US_GAAP",
                        "reporting_ccy": "USD",
                        "metric_id": mid,
                        "line_item_name": disp_name,
                        "segment": "CONSOLIDATED",
                        "period_end": end_iso,
                        "fiscal_year": fy,
                        "fiscal_quarter": fq,
                        "value_usd_m": val_m,
                        "filing_type": form,
                        "filing_date": fdate,
                        "source_url": src_url,
                    }
                elif m_cnt == 9 and end_d.month == 9:
                    ytd_9m.setdefault((mid, fy), []).append((fdate, val_m))
                elif m_cnt == 12 and end_d.month == 12 and form in ("10-K", "10-K/A"):
                    fy_12m.append((mid, fy, end_iso, fdate, form, val_m))

    # Derive Q4 = 12M - 9M with accounting-basis splice guard (prevents mixing
    # pre-PAM 9M with post-PAM FY, e.g., BAC Jan 2026 Form 8-K reclassification).
    fy_latest_by_year: dict[int, list[tuple[str, float]]] = {}
    for mid, fy, _end_iso, fdate, _form, val_fy in fy_12m:
        fy_latest_by_year.setdefault((mid, fy), []).append((fdate, val_fy))

    for mid, fy, end_iso, fdate, form, val_fy in fy_12m:
        key = (mid, end_iso, fdate)
        if key in q_standalone:
            continue
        all_9m = sorted(ytd_9m.get((mid, fy), []), key=lambda x: x[0])
        cands_9m = [(fd, v) for fd, v in all_9m if fd <= fdate]
        if not cands_9m:
            continue
        best_9m_date, val_9m = cands_9m[-1]

        # Check if an earlier 10-K reported a materially different FY value (basis change)
        # without a restated 9M filed <= this 10-K's filing_date.
        prior_fy = [(fd, v) for fd, v in fy_latest_by_year.get((mid, fy), []) if fd < fdate]
        later_9m = [(fd, v) for fd, v in all_9m if fd > fdate and abs(v - val_9m) > 1.5]
        disp_name = METRIC_TAG_CANDIDATES[mid][1]
        matching = [accn for _rd, fd, fm, accn in filings if fd == fdate and fm == form]
        src_url = _filing_index_url(cik, matching[0]) if matching else ""

        if prior_fy and any(abs(val_fy - pv) > 1.5 for _fd, pv in prior_fy):
            # Only derive comparative Q4 on the restated basis if a restated 9M was ALSO filed
            # after the prior 10-K and <= this 10-K. Otherwise skip to avoid dumping the
            # entire full-year reclassification into Q4.
            last_prior_fy_date = max(fd for fd, _v in prior_fy)
            if best_9m_date <= last_prior_fy_date:
                continue

        if later_9m:
            # A later 10-Q restated 9M onto the new accounting basis (e.g., BAC 9M25 restated
            # on 2026-10-30 after FY25 10-K filed 2026-02-25). Pair post-change FY25 with
            # restated 9M25, stamped at the restated 10-Q filing_date for strict PiT honesty.
            restated_9m_date, restated_9m_val = later_9m[-1]
            r_match = [accn for _rd, fd, fm, accn in filings if fd == restated_9m_date]
            r_url = _filing_index_url(cik, r_match[0]) if r_match else src_url
            q_standalone[(mid, end_iso, restated_9m_date)] = {
                "entity_id": entity_id,
                "accounting_std": "US_GAAP",
                "reporting_ccy": "USD",
                "metric_id": mid,
                "line_item_name": disp_name,
                "segment": "CONSOLIDATED",
                "period_end": end_iso,
                "fiscal_year": fy,
                "fiscal_quarter": 4,
                "value_usd_m": round(val_fy - restated_9m_val, 6),
                "filing_type": form,
                "filing_date": restated_9m_date,
                "source_url": r_url,
            }
            continue

        q_standalone[key] = {
            "entity_id": entity_id,
            "accounting_std": "US_GAAP",
            "reporting_ccy": "USD",
            "metric_id": mid,
            "line_item_name": disp_name,
            "segment": "CONSOLIDATED",
            "period_end": end_iso,
            "fiscal_year": fy,
            "fiscal_quarter": 4,
            "value_usd_m": round(val_fy - val_9m, 6),
            "filing_type": form,
            "filing_date": fdate,
            "source_url": src_url,
        }

    df = pd.DataFrame(q_standalone.values())
    resolved = {m: ", ".join(sorted(ts)) if ts else "MISSING" for m, ts in tags_used.items()}

    if not df.empty:
        init_db(db_path)
        with get_connection(db_path) as con:
            con.execute("DELETE FROM raw_sec_line_items WHERE entity_id = ?;", [entity_id])
            con.register("fb_df", df)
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
                FROM fb_df
                ON CONFLICT (entity_id, metric_id, segment, period_end, filing_date)
                DO UPDATE SET
                    line_item_name = excluded.line_item_name,
                    value_usd_m    = excluded.value_usd_m,
                    filing_type    = excluded.filing_type,
                    source_url     = excluded.source_url;
                """
            )
    return df, resolved


def report_gaap_ties(entity_id: str, df: pd.DataFrame, resolved: dict[str, str]) -> bool:
    """Print exact resolved tags, quarter coverage, and worst GAAP tie residuals."""
    print(f"\n=== [{entity_id}] RESOLVED TAGS ===")
    for mid, t in resolved.items():
        print(f"  {mid:8s} -> {t}")

    if df.empty:
        print(f"  [{entity_id}] ERROR: 0 rows extracted!")
        return False

    latest = (
        df.sort_values(["period_end", "filing_date"])
        .drop_duplicates(["metric_id", "period_end"], keep="last")
    )
    piv = latest.pivot(index="period_end", columns="metric_id", values="value_usd_m")
    piv = piv[(piv.index >= "2022-03-31") & (piv.index <= "2026-09-30")].sort_index()

    expected_qtrs = pd.date_range("2022-03-31", "2026-09-30", freq="QE").strftime("%Y-%m-%d").tolist()
    missing_qtrs = [q for q in expected_qtrs if q not in piv.index]
    print(f"\n[{entity_id}] Coverage: {len(piv)}/19 quarters ({piv.index.min()} .. {piv.index.max()})")
    if missing_qtrs:
        print(f"  MISSING quarters: {missing_qtrs}")
    if piv.isna().any().any():
        print(f"  NaN cells detected:\n{piv[piv.isna().any(axis=1)]}")

    piv["REV_DIFF"] = (piv["NII"] + piv["NIR"]) - piv["NET_REV"]
    piv["PTI_DIFF"] = (piv["NET_REV"] - piv["NIE"] - piv["PCL"]) - piv["PTI"]
    piv["NI_DIFF"] = (piv["PTI"] - piv["TAX"]) - piv["NET_INC"]

    print(f"\n[{entity_id}] Worst GAAP tie residuals (gate <= ${GAAP_TIE_TOL_M:.1f}M):")
    ok = len(missing_qtrs) == 0 and not piv.isna().any().any()
    for col in ("REV_DIFF", "PTI_DIFF", "NI_DIFF"):
        worst = float(piv[col].abs().max())
        at = piv[col].abs().idxmax()
        status = "PASS" if worst <= GAAP_TIE_TOL_M else "FAIL"
        if worst > GAAP_TIE_TOL_M:
            ok = False
        print(f"  {col:8s}: max |diff| = ${worst:.4f}M (at {at}) -> {status}")

    if entity_id == "BAC" and "2023-03-31" in piv.index:
        print(f"\n  [BAC] Q1 2023 PCL = ${piv.loc['2023-03-31', 'PCL']:,.1f}M (expected $931.0M)")
    if entity_id == "C":
        q26 = [q for q in ("2026-03-31", "2026-06-30", "2026-09-30") if q in piv.index]
        print(f"\n  [C] 2026 quarters loaded: {q26}")
        for q in q26:
            r = piv.loc[q]
            print(f"    {q}: REV=${r.NET_REV:,.1f}M  PCL=${r.PCL:,.1f}M  NI=${r.NET_INC:,.1f}M  (NI_DIFF={r.NI_DIFF:+.2f}M)")

    print(f"\n[{entity_id}] OVERALL: {'PASS (all 19 quarters clean)' if ok else 'FAIL'}")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SEC FilingSummary.xml / R*.htm XBRL fallback ingestion.")
    parser.add_argument(
        "--entity",
        choices=(*FALLBACK_CIKS.keys(), "ALL"),
        default="ALL",
        help="Target fallback entity (default: ALL).",
    )
    args = parser.parse_args(argv)
    headers = _get_sec_headers()
    targets = list(FALLBACK_CIKS.items()) if args.entity == "ALL" else [(args.entity, FALLBACK_CIKS[args.entity])]

    all_ok = True
    for eid, cik in targets:
        df, resolved = ingest_fallback_entity(eid, cik, headers)
        ok = report_gaap_ties(eid, df, resolved)
        if not ok:
            all_ok = False
    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
