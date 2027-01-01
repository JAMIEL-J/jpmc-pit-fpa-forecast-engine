"""Automated Standardized CET1 ratio ingestor for US Big-6 G-SIBs.

Pulls consolidated parent holding-company **Standardized CET1 ratios** (stored
as decimal, e.g., `0.140` for `14.0%`) across all 19 quarters (`2022-03-31` to
`2026-09-30`) into `raw_balance_sheet_items` (`statement_type='CAPITAL'`,
`metric_id='CET1_RATIO'`):
  - MS  : `us-gaap:CommonEquityTierOneCapitalRatio` from SEC `companyfacts`
  - JPM : `Regulatory Capital (Tables)` `R*.htm` (current-period Standardized col)
  - WFC : `Regulatory Capital Requirements and Other Restrictions (Tables)` `R*.htm`
  - GS  : `Regulation and Capital Adequacy (Tables)` `R*.htm` (largest CET1 $ table = Group)
  - BAC : Primary `10-Q`/`10-K` HTML (Standardized CET1 row, consolidated)
  - C   : Primary `10-Q`/`10-K` HTML (Standardized `CET1 Capital ratio`, consolidated)

Never fabricates missing values; asserts `0.07 <= cet1 <= 0.25` to exclude
regulatory minimums (4.5%-7.0%). Uses `_get_sec_headers()` from `src.ingest_sec`.
"""

from __future__ import annotations

import re
import sys
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import INGEST_MAX_PERIOD
from src.db import DB_PATH, get_connection
from src.ingest_sec import _filing_index_url, _get_sec_headers

MIN_PERIOD = "2022-03-31"
MAX_PERIOD = INGEST_MAX_PERIOD
CET1_MIN, CET1_MAX = 0.07, 0.25

US_CIKS = {
    "JPM": "0000019617",
    "BAC": "0000070858",
    "C": "0000831001",
    "WFC": "0000072971",
    "GS": "0000886982",
    "MS": "0000895421",
}

_PCT_RE = re.compile(r"(?<!\d)(\d{1,2}\.\d{1,2})\s*%")


def _extract_quarter_end(report_date: str) -> tuple[str, int, int] | None:
    """Normalize SEC `reportDate` (`YYYY-MM-DD`) to exact calendar quarter-end."""
    if not report_date or len(report_date) < 10:
        return None
    y, m = int(report_date[:4]), int(report_date[5:7])
    if m in (1, 2, 3):
        return f"{y}-03-31", y, 1
    if m in (4, 5, 6):
        return f"{y}-06-30", y, 2
    if m in (7, 8, 9):
        return f"{y}-09-30", y, 3
    return f"{y}-12-31", y, 4


def _collect_filings(cik: str, headers: dict[str, str], recent_only: bool = False) -> dict[str, tuple[str, str, str, int, int]]:
    """Return earliest 10-Q/10-K per quarter-end: {period_end: (filing_date, accn, primary_doc, fy, fq)}."""
    sub = requests.get(f"https://data.sec.gov/submissions/CIK{cik}.json", headers=headers, timeout=30).json()
    buckets = [sub["filings"]["recent"]]
    if not recent_only:
        for fobj in sub["filings"].get("files", []):
            if fobj.get("filingTo", "9999-12-31") >= "2022-04-01" and fobj.get("filingFrom", "0000-01-01") <= "2027-03-31":
                name = fobj.get("name", "")
                if name:
                    buckets.append(requests.get(f"https://data.sec.gov/submissions/{name}", headers=headers, timeout=30).json())

    found: dict[str, tuple[str, str, str, int, int]] = {}
    for rec in buckets:
        for form, fdate, rdate, accn, doc in zip(
            rec["form"], rec["filingDate"], rec["reportDate"], rec["accessionNumber"], rec["primaryDocument"]
        ):
            if form not in ("10-Q", "10-K") or fdate < "2022-04-01":
                continue
            qe = _extract_quarter_end(rdate)
            if not qe:
                continue
            p_end, fy, fq = qe
            if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
                continue
            if p_end not in found or fdate < found[p_end][0]:
                found[p_end] = (fdate, accn, doc, fy, fq)
    return dict(sorted(found.items()))


def _find_reg_cap_rhtm(cik: str, accn: str, keywords: tuple[str, ...], headers: dict[str, str]) -> str | None:
    an = accn.replace("-", "")
    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{an}"
    r = requests.get(f"{base}/FilingSummary.xml", headers=headers, timeout=25)
    if r.status_code != 200:
        return None
    root = ET.fromstring(r.text)
    for rep in root.findall(".//Report"):
        sn = (rep.findtext("ShortName") or "").lower()
        hf = rep.findtext("HtmlFileName") or ""
        if hf and "tables" in sn and "(parent" not in sn and any(k in sn for k in keywords):
            return f"{base}/{hf}"
    return None


def _parse_jpm_cet1(html: str) -> float | None:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup.find_all("table")[1:]:
        tx = re.sub(r"\s+", " ", t.get_text(" ", strip=True)).lower()
        if "standardized" not in tx or "cet1 capital ratio" not in tx or "jpmorgan chase & co." not in tx:
            continue
        for tr in t.find_all("tr"):
            cs = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)]
            if cs and cs[0].lower().startswith("cet1 capital ratio"):
                for x in cs[1:]:
                    m = re.fullmatch(r"(\d{1,2}\.\d{1,2})", x.replace("%", "").strip())
                    if m:
                        val = float(m.group(1)) / 100.0
                        if CET1_MIN <= val <= CET1_MAX:
                            return round(val, 4)
    return None


def _parse_wfc_cet1(html: str) -> float | None:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup.find_all("table")[1:]:
        tx = re.sub(r"\s+", " ", t.get_text(" ", strip=True)).lower()
        if "common equity tier 1 capital" not in tx:
            continue
        for tr in t.find_all("tr"):
            cs = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)]
            if cs and cs[0].lower().startswith("common equity tier 1 capital"):
                for x in cs[1:4]:
                    m = re.fullmatch(r"(\d{1,2}\.\d{1,2})", x.replace("%", "").strip())
                    if m:
                        val = float(m.group(1)) / 100.0
                        if CET1_MIN <= val <= CET1_MAX:
                            return round(val, 4)
    return None


def _parse_gs_cet1(html: str) -> float | None:
    soup = BeautifulSoup(html, "html.parser")
    best_cap = -1.0
    best_ratio: float | None = None
    for t in soup.find_all("table")[1:]:
        tx = re.sub(r"\s+", " ", t.get_text(" ", strip=True)).lower()
        if "cet1 capital ratio" not in tx or "standardized" not in tx or "requirements" in tx:
            continue
        cap_amt = 0.0
        ratio: float | None = None
        for tr in t.find_all("tr"):
            cs = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)]
            if not cs:
                continue
            l0 = cs[0].lower()
            if l0 == "cet1 capital":
                for x in cs[1:4]:
                    xn = x.replace("$", "").replace(",", "").strip()
                    if re.fullmatch(r"\d{4,7}", xn):
                        cap_amt = float(xn)
                        break
            elif l0.startswith("cet1 capital ratio"):
                for x in cs[1:4]:
                    m = re.fullmatch(r"(\d{1,2}\.\d{1,2})", x.replace("%", "").strip())
                    if m:
                        v = float(m.group(1)) / 100.0
                        if CET1_MIN <= v <= CET1_MAX:
                            ratio = round(v, 4)
                            break
        if cap_amt > best_cap and ratio is not None:
            best_cap = cap_amt
            best_ratio = ratio
    return best_ratio


def _parse_bac_cet1(html: str) -> float | None:
    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.find_all("tr"):
        cs = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)]
        if not cs:
            continue
        if cs[0].lower().startswith("common equity tier 1 capital ratio") and "requirement" not in cs[0].lower():
            nums = [
                float(x.replace("%", "").strip()) / 100.0
                for x in cs[1:5]
                if re.fullmatch(r"\d{1,2}\.\d{1,2}", x.replace("%", "").strip())
            ]
            # BAC row format: [Std current, Std prior, Required min, ...]
            valid = [v for v in nums if CET1_MIN <= v <= CET1_MAX]
            if len(valid) >= 2:
                return round(valid[0], 4)
    return None


def _parse_c_cet1(html: str) -> float | None:
    soup = BeautifulSoup(html, "html.parser")
    for tr in soup.find_all("tr"):
        cs = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"]) if c.get_text(" ", strip=True)]
        if not cs:
            continue
        l0 = cs[0].lower()
        if ("cet1 capital ratio" in l0 or ("common equity tier 1" in l0 and "ratio" in l0)) and "requirement" not in l0 and "impact" not in l0 and "bps" not in l0:
            nums = [
                float(x.replace("%", "").strip()) / 100.0
                for x in cs[1:6]
                if re.fullmatch(r"\d{1,2}\.\d{1,2}", x.replace("%", "").strip())
            ]
            if not nums:
                continue
            # 2022 Citigroup consolidated row: [11.41, 12.35, 11.38] (actual first; skip 7.0% Citibank N.A. sub row)
            if nums[0] == 0.07:
                continue
            if CET1_MIN <= nums[0] <= CET1_MAX and nums[0] >= 0.11:
                return round(nums[0], 4)
            # 2023+ Citigroup format: [Required min (e.g. 11.6), Actual Std (e.g. 12.77), ...]
            if len(nums) >= 2 and nums[0] < nums[1] and CET1_MIN <= nums[1] <= CET1_MAX:
                return round(nums[1], 4)
    return None


def _ingest_ms(headers: dict[str, str]) -> list[tuple]:
    cik = US_CIKS["MS"]
    data = requests.get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json", headers=headers, timeout=30).json()
    pts = data["facts"]["us-gaap"]["CommonEquityTierOneCapitalRatio"]["units"]["pure"]
    best: dict[str, tuple[str, str, float, int, int]] = {}
    for p in pts:
        if p.get("form") not in ("10-Q", "10-K"):
            continue
        p_end = p.get("end", "")
        if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
            continue
        val = float(p["val"])
        if not (CET1_MIN <= val <= CET1_MAX):
            continue
        fdate = p.get("filed", "")
        accn = p.get("accn", "")
        if p_end not in best or fdate < best[p_end][0]:
            fy = int(p_end[:4])
            fq = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}.get(p_end[5:], 0)
            best[p_end] = (fdate, accn, round(val, 4), fy, fq)

    rows = []
    for p_end, (fdate, accn, val, fy, fq) in sorted(best.items()):
        rows.append((
            "MS", "US_GAAP", "USD", "CAPITAL", "CET1_RATIO",
            p_end, fy, fq, val, fdate,
            "us-gaap:CommonEquityTierOneCapitalRatio (Standardized)",
            _filing_index_url(cik, accn),
        ))
    print(f"[MS]  {len(rows)}/19 CET1 ratios (latest={rows[-1][5]}: {rows[-1][8]:.4f})" if rows else "[MS] 0/19")
    return rows


def main() -> None:
    headers = _get_sec_headers()
    # Skip already-ingested quarter-ends for speed (incremental weekly CI refresh).
    with get_connection(DB_PATH) as con:
        existing = {
            (eid, str(pe))
            for eid, pe in con.execute(
                "SELECT entity_id, period_end FROM raw_balance_sheet_items WHERE metric_id='CET1_RATIO' AND accounting_std='US_GAAP' AND value IS NOT NULL;"
            ).fetchall()
        }

    all_rows: list[tuple] = _ingest_ms(headers)

    rhtm_specs = [
        ("JPM", ("regulatory capital",), _parse_jpm_cet1),
        ("WFC", ("regulatory capital",), _parse_wfc_cet1),
        ("GS", ("regulation and capital adequacy",), _parse_gs_cet1),
    ]
    for eid, kws, parser in rhtm_specs:
        cik = US_CIKS[eid]
        has_n = sum(1 for e, _ in existing if e == eid)
        filings = _collect_filings(cik, headers, recent_only=has_n >= 19)
        got = []
        for p_end, (fdate, accn, _doc, fy, fq) in filings.items():
            if (eid, p_end) in existing:
                continue
            url = _find_reg_cap_rhtm(cik, accn, kws, headers)
            if not url:
                continue
            r = requests.get(url, headers=headers, timeout=25)
            if r.status_code != 200:
                continue
            val = parser(r.text)
            if val is not None:
                got.append((
                    eid, "US_GAAP", "USD", "CAPITAL", "CET1_RATIO",
                    p_end, fy, fq, val, fdate,
                    f"R_HTM:{url.split('/')[-1]} (Standardized CET1)",
                    _filing_index_url(cik, accn),
                ))
        print(f"[{eid}] +{len(got)} new CET1 ratios" + (f" (sample={got[0][5]}:{got[0][8]:.4f}..{got[-1][5]}:{got[-1][8]:.4f})" if got else ""))
        all_rows.extend(got)

    html_specs = [
        ("BAC", _parse_bac_cet1),
        ("C", _parse_c_cet1),
    ]
    for eid, parser in html_specs:
        cik = US_CIKS[eid]
        has_n = sum(1 for e, _ in existing if e == eid)
        filings = _collect_filings(cik, headers, recent_only=has_n >= 19)
        got = []
        for p_end, (fdate, accn, doc, fy, fq) in filings.items():
            if (eid, p_end) in existing:
                continue
            an = accn.replace("-", "")
            url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{an}/{doc}"
            r = requests.get(url, headers=headers, timeout=45)
            if r.status_code != 200:
                continue
            val = parser(r.text)
            if val is not None:
                got.append((
                    eid, "US_GAAP", "USD", "CAPITAL", "CET1_RATIO",
                    p_end, fy, fq, val, fdate,
                    f"HTML_10Q_10K:{doc} (Standardized CET1)",
                    _filing_index_url(cik, accn),
                ))
        print(f"[{eid}] +{len(got)} new CET1 ratios" + (f" (sample={got[0][5]}:{got[0][8]:.4f}..{got[-1][5]}:{got[-1][8]:.4f})" if got else ""))
        all_rows.extend(got)

    with get_connection(DB_PATH) as con:
        con.executemany(
            """
            INSERT INTO raw_balance_sheet_items (
                entity_id, accounting_std, reporting_ccy, statement_type,
                metric_id, period_end, fiscal_year, fiscal_quarter,
                value, filing_date, source_tag, source_url
            ) VALUES (?, ?, ?, ?, ?, CAST(? AS DATE), ?, ?, ?, CAST(? AS DATE), ?, ?)
            ON CONFLICT (entity_id, metric_id, period_end, filing_date)
            DO UPDATE SET value=excluded.value, source_tag=excluded.source_tag, source_url=excluded.source_url;
            """,
            all_rows,
        )
        print("\n[US CET1] Final coverage in DuckDB:")
        for eid, cnt, min_v, max_v in con.execute(
            """
            SELECT entity_id, COUNT(DISTINCT period_end), MIN(value), MAX(value)
            FROM raw_balance_sheet_items
            WHERE metric_id='CET1_RATIO' AND accounting_std='US_GAAP' AND value IS NOT NULL
            GROUP BY entity_id ORDER BY entity_id;
            """
        ).fetchall():
            rng = f"{min_v*100:.2f}%..{max_v*100:.2f}%" if (min_v is not None and max_v is not None) else "N/A"
            print(f"  {eid:4s}: {cnt}/19 | range={rng}")


if __name__ == "__main__":
    main()
