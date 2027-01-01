"""Automated SEC EDGAR 6-K HTML ingestor for Lloyds Banking Group (LYG, CIK 0001160106).

Bypasses lloydsbankinggroup.com's browser-only CDN shell by parsing Lloyds' official
SEC EDGAR Form 6-K Interim Management Statement (IMS) & Half/Full-Year Results filings
in native GBP £M (100% automated in CI, zero headless browser required).

Writes `data/ifrs/lyg_quarterly.csv` (currency='GBP') for ingestion & DEXUSUK FX
translation via `src/ingest_ifrs_csv.py`. Never fabricates missing values.
"""

from __future__ import annotations

import csv
import re
import sys
from pathlib import Path

import requests
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.ingest_sec import _filing_index_url, _get_sec_headers
from src.parse_ifrs_datapack import CSV_COLUMNS, IFRS_DIR, MIN_PERIOD

LYG_CIK = "0001160106"
MAX_PERIOD = "2026-09-30"
TOL_M = 1.5
BS_TOL_M = 5.0

_MONTHS = {
    "jan": "01-31", "feb": "02-28", "mar": "03-31", "march": "03-31",
    "apr": "04-30", "jun": "06-30", "june": "06-30", "jul": "07-31",
    "sep": "09-30", "sept": "09-30", "september": "09-30",
    "dec": "12-31", "december": "12-31",
}


def _parse_num(txt: str) -> float | None:
    s = txt.replace("\xa0", " ").replace("£", "").replace("bn", "").replace("%", "").replace(",", "").strip()
    if not s or s in ("-", "–", "—", "n/a", "nil"):
        return None
    neg = s.startswith("(") and s.endswith(")")
    if neg:
        s = s[1:-1].strip()
    try:
        v = float(s)
    except ValueError:
        return None
    return -v if neg else v


def _parse_period_header(txt: str) -> tuple[str, int, int] | None:
    clean = re.sub(r"\s+", " ", txt.replace("\xa0", " ")).strip().lower()
    m = re.search(r"(?:31|30|28|29)\s+(mar(?:ch)?|jun(?:e)?|sep(?:t|tember)?|dec(?:ember)?)\s+(20\d{2})", clean)
    if not m:
        return None
    mon, yr_s = m.group(1), m.group(2)
    md = _MONTHS[mon]
    yr = int(yr_s)
    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[md]
    return f"{yr}-{md}", yr, q


def _expand_tr_cells(tr: object) -> list[str]:
    """Expand td/th cells honoring colspan so blank 'Change %' cells keep column alignment."""
    out: list[str] = []
    for c in tr.find_all(["th", "td"]):
        txt = re.sub(r"\s+", " ", c.get_text(" ", strip=True).replace("\xa0", " ")).strip()
        try:
            span = int(c.get("colspan", 1) or 1)
        except (TypeError, ValueError):
            span = 1
        out.append(txt)
        for _ in range(max(0, span - 1)):
            out.append("")
    return out


def _map_numeric_cols_aligned(hdr_raw: list[str], row_raw: list[str]) -> dict[str, float]:
    """Fallback aligner using colspan-expanded raw column indices (handles blank Change % cells)."""
    out: dict[str, float] = {}
    if not hdr_raw or len(row_raw) < len(hdr_raw):
        return out
    for idx, h in enumerate(hdr_raw):
        if "change" in h.lower():
            continue
        p = _parse_period_header(h)
        if not p:
            continue
        num = _parse_num(row_raw[idx])
        if num is not None:
            out[p[0]] = num
    return out


def _extract_row_numbers(tr: object) -> tuple[str, list[str]]:
    cells = [c.get_text(" ", strip=True).replace("\xa0", " ") for c in tr.find_all(["th", "td"])]
    if not cells:
        return "", []
    lbl = re.sub(r"\s+", " ", cells[0]).strip().lower()
    return lbl, [c for c in cells[1:]]


def _map_numeric_cols(header_cells: list[str], data_cells: list[str]) -> dict[str, float]:
    """Align numeric values from data_cells to period headers, skipping 'Change %' cols."""
    out: dict[str, float] = {}
    # Build aligned list ignoring blank spacers in both header and value rows where appropriate
    hdrs = [re.sub(r"\s+", " ", h).strip() for h in header_cells if h.strip()]
    # Filter header columns to actual periods / change cols
    target_hdrs = [h for h in hdrs if ("quarter ended" in h.lower() or "at " in h.lower() or "change" in h.lower())]
    if not target_hdrs:
        target_hdrs = hdrs
    vals = [c.strip() for c in data_cells if c.strip() not in ("", "£m", "£bn")]
    # Best-effort positional match for standalone quarters (skip change % columns by checking header)
    non_change_periods = [_parse_period_header(h) for h in target_hdrs if "change" not in h.lower()]
    if len(vals) == len(target_hdrs):
        for h, v_txt in zip(target_hdrs, vals):
            if "change" in h.lower():
                continue
            p = _parse_period_header(h)
            num = _parse_num(v_txt)
            if p and num is not None:
                out[p[0]] = num
    elif len(vals) == len(non_change_periods):
        for p, v_txt in zip(non_change_periods, vals):
            num = _parse_num(v_txt)
            if p and num is not None:
                out[p[0]] = num
    return out


def _parse_6k_html(
    html: str, fdate: str, source_url: str
) -> dict[tuple[str, str], dict[str, object]]:
    soup = BeautifulSoup(html, "html.parser")
    out: dict[tuple[str, str], dict[str, object]] = {}

    for table in soup.find_all("table"):
        trs = table.find_all("tr")
        if len(trs) < 5:
            continue
        t_text = re.sub(r"\s+", " ", table.get_text(" ", strip=True)).lower()

        # 1) Multi-quarter standalone Income Statement table (e.g., 5 quarters in Q1/Q3 IMS)
        if (
            "quarter ended" in t_text
            and "underlying net interest income" in t_text
            and "statutory profit before tax" in t_text
            and "tax expense" in t_text
        ):
            hdr_cells = [c.get_text(" ", strip=True) for c in trs[0].find_all(["th", "td"])]
            q_hdrs = [h for h in hdr_cells if _parse_period_header(h) is not None]
            if len(q_hdrs) < 2:
                continue

            row_vals: dict[str, dict[str, float]] = {}
            for tr in trs[1:]:
                lbl, rest = _extract_row_numbers(tr)
                if not lbl:
                    continue
                # Extract all non-empty cells from rest matching the numeric columns
                nums = [c for c in rest if c.strip() not in ("", "£m", "£bn")]
                # Only keep rows aligned with header count or period count
                mapped = _map_numeric_cols(hdr_cells[1:], nums)
                if not mapped:
                    continue
                if lbl.startswith("underlying net interest income"):
                    row_vals["NII"] = mapped
                elif lbl.startswith("underlying other income"):
                    row_vals["OTH_INC"] = mapped
                elif lbl.startswith("operating lease depreciation"):
                    row_vals["OLD"] = mapped
                elif lbl == "net income":
                    row_vals["NET_REV"] = mapped
                elif lbl == "total costs":
                    row_vals["NIE"] = mapped
                elif lbl.startswith("underlying impairment"):
                    row_vals["PCL"] = mapped
                elif lbl.startswith("restructuring"):
                    row_vals["RESTR"] = mapped
                elif lbl.startswith("volatility and other items"):
                    row_vals["VOL"] = mapped
                elif lbl.startswith("statutory profit before tax"):
                    row_vals["PTI"] = mapped
                elif lbl.startswith("tax expense") or lbl.startswith("tax credit"):
                    row_vals["TAX"] = mapped
                elif lbl.startswith("statutory profit after tax"):
                    row_vals["NET_INC"] = mapped

            if not all(k in row_vals for k in ("NII", "NET_REV", "NIE", "PCL", "PTI", "TAX", "NET_INC")):
                continue

            for p_end in sorted(row_vals["NET_REV"]):
                if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
                    continue
                if not all(p_end in row_vals[k] for k in ("NII", "NET_REV", "NIE", "PCL", "PTI", "TAX", "NET_INC")):
                    continue
                yr = int(p_end[:4])
                q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[p_end[5:]]
                nii = row_vals["NII"][p_end]
                net_rev = row_vals["NET_REV"][p_end]
                oth_inc = row_vals.get("OTH_INC", {}).get(p_end)
                old_dep = row_vals.get("OLD", {}).get(p_end, 0.0)
                nir = (oth_inc + old_dep) if oth_inc is not None else round(net_rev - nii, 2)
                nie = -row_vals["NIE"][p_end]
                pcl = -row_vals["PCL"][p_end]
                restr = row_vals.get("RESTR", {}).get(p_end, 0.0)
                vol = row_vals.get("VOL", {}).get(p_end, 0.0)
                assoc = round(restr + vol, 2)
                pti = row_vals["PTI"][p_end]
                tax = -row_vals["TAX"][p_end]
                net_inc = row_vals["NET_INC"][p_end]

                # Strictly validate arithmetic before accepting a quarter from HTML table
                if abs((nii + nir) - net_rev) > TOL_M:
                    continue
                if abs((net_rev - nie - pcl + assoc) - pti) > TOL_M:
                    continue
                if abs((pti - tax) - net_inc) > TOL_M:
                    continue

                for mid, val, note in (
                    ("NII", nii, "6-K IMS: Underlying net interest income (GBP £m)"),
                    ("NIR", nir, "6-K IMS: Underlying other income + Operating lease depr. (GBP £m)"),
                    ("NET_REV", net_rev, "6-K IMS: Net income (GBP £m)"),
                    ("NIE", nie, "6-K IMS: Total costs; sign flipped positive (GBP £m)"),
                    ("PCL", pcl, "6-K IMS: Underlying impairment charge; sign flipped positive (GBP £m)"),
                    ("ASSOCIATES_JV", assoc, "6-K IMS: Restructuring + Volatility & other items pre-PTI bridge (GBP £m)"),
                    ("PTI", pti, "6-K IMS: Statutory profit before tax (GBP £m)"),
                    ("TAX", tax, "6-K IMS: Tax expense; sign flipped positive (GBP £m)"),
                    ("NET_INC", net_inc, "6-K IMS: Statutory profit after tax (GBP £m)"),
                ):
                    out[(p_end, mid)] = {
                        "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                        "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                        "filing_date": fdate, "metric_id": mid,
                        "value_m": round(float(val), 2), "source_url": source_url, "ecl_stage_note": note,
                    }

        # 2) Key Balance Sheet & Capital highlights table (Loans, Deposits, CET1)
        elif ("cet1 ratio" in t_text or "underlying loans and advances to customers" in t_text) and "customer deposits" in t_text and "at " in t_text:
            hdr_cells = [c.get_text(" ", strip=True) for c in trs[0].find_all(["th", "td"])]
            hdr_raw = _expand_tr_cells(trs[0])[1:]
            for tr in trs[1:]:
                lbl, rest = _extract_row_numbers(tr)
                if not lbl:
                    continue
                nums = [c for c in rest if c.strip() not in ("", "£m", "£bn")]
                mapped = _map_numeric_cols(hdr_cells[1:], nums)
                if not mapped:
                    mapped = _map_numeric_cols_aligned(hdr_raw, _expand_tr_cells(tr)[1:])
                for p_end, val in mapped.items():
                    if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
                        continue
                    yr = int(p_end[:4])
                    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[p_end[5:]]
                    mult = 1000.0 if val < 2000.0 else 1.0
                    if lbl.startswith("underlying loans and advances to customers") or lbl.startswith("loans and advances to customers"):
                        out[(p_end, "TOTAL_LOANS")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_LOANS",
                            "value_m": round(val * mult, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K: Loans and advances to customers (GBP £m)",
                        }
                    elif lbl.startswith("customer deposits"):
                        out[(p_end, "TOTAL_DEPOSITS")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_DEPOSITS",
                            "value_m": round(val * mult, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K: Customer deposits (GBP £m)",
                        }
                    elif lbl == "cet1 ratio":
                        ratio = val / 100.0 if val > 1.0 else val
                        if 0.05 <= ratio <= 0.30:
                            out[(p_end, "CET1_RATIO")] = {
                                "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                                "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                                "filing_date": fdate, "metric_id": "CET1_RATIO",
                                "value_m": round(ratio, 4), "source_url": source_url,
                                "ecl_stage_note": "6-K: CET1 ratio",
                            }

        # 3) Summary / Full Balance Sheet table in exact £m (Total assets, Total liabilities, Total equity)
        elif (
            "summary balance sheet" in t_text
            or ("cash and balances at central banks" in t_text and "total equity and liabilities" in t_text)
        ) and "total assets" in t_text:
            hdr_idx = next(
                (i for i, r in enumerate(trs[:5]) if any(_parse_period_header(c.get_text(" ", strip=True)) for c in r.find_all(["th", "td"]))),
                0,
            )
            hdr_cells = [c.get_text(" ", strip=True) for c in trs[hdr_idx].find_all(["th", "td"])]
            hdr_raw = _expand_tr_cells(trs[hdr_idx])[1:]
            bs_a: dict[str, float] = {}
            bs_l: dict[str, float] = {}
            bs_e: dict[str, float] = {}
            bs_el: dict[str, float] = {}
            for tr in trs[hdr_idx + 1:]:
                lbl, rest = _extract_row_numbers(tr)
                if not lbl:
                    continue
                nums = [c for c in rest if c.strip() not in ("", "£m", "£bn")]
                mapped = _map_numeric_cols(hdr_cells[1:], nums)
                if not mapped:
                    mapped = _map_numeric_cols_aligned(hdr_raw, _expand_tr_cells(tr)[1:])
                for p_end, val in mapped.items():
                    if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
                        continue
                    yr = int(p_end[:4])
                    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[p_end[5:]]
                    if lbl == "total assets":
                        bs_a[p_end] = val
                        out[(p_end, "TOTAL_ASSETS")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_ASSETS",
                            "value_m": round(val, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K Summary BS: Total assets (GBP £m)",
                        }
                    elif lbl == "total liabilities":
                        bs_l[p_end] = val
                        out[(p_end, "TOTAL_LIABILITIES")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_LIABILITIES",
                            "value_m": round(val, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K Summary BS: Total liabilities (GBP £m)",
                        }
                    elif lbl == "total equity":
                        bs_e[p_end] = val
                        out[(p_end, "TOTAL_EQUITY")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_EQUITY",
                            "value_m": round(val, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K Summary BS: Total equity (GBP £m)",
                        }
                    elif lbl == "total equity and liabilities":
                        bs_el[p_end] = val
            # If Total liabilities row is omitted but Total equity and liabilities == Total assets, derive exactly
            for p_end, a_val in bs_a.items():
                if p_end not in bs_l and p_end in bs_e and p_end in bs_el and abs(bs_el[p_end] - a_val) <= 2.0:
                    yr = int(p_end[:4])
                    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[p_end[5:]]
                    out[(p_end, "TOTAL_LIABILITIES")] = {
                        "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                        "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                        "filing_date": fdate, "metric_id": "TOTAL_LIABILITIES",
                        "value_m": round(a_val - bs_e[p_end], 2), "source_url": source_url,
                        "ecl_stage_note": "6-K Summary BS: Total equity & liabilities - Total equity (exact £m)",
                    }

        # 4) Highlights Loans / Deposits / CET1 table inside H1 / FY 6-K (£bn x 1000)
        elif "underlying loans and advances to customers" in t_text and "customer deposits" in t_text and "at " in t_text:
            hdr_cells = [c.get_text(" ", strip=True) for c in trs[0].find_all(["th", "td"])]
            for tr in trs[1:]:
                lbl, rest = _extract_row_numbers(tr)
                if not lbl:
                    continue
                nums = [c for c in rest if c.strip() not in ("", "£m", "£bn")]
                mapped = _map_numeric_cols(hdr_cells[1:], nums)
                for p_end, val in mapped.items():
                    if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
                        continue
                    yr = int(p_end[:4])
                    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[p_end[5:]]
                    mult = 1000.0 if val < 2000.0 else 1.0
                    if lbl.startswith("underlying loans and advances to customers"):
                        out[(p_end, "TOTAL_LOANS")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_LOANS",
                            "value_m": round(val * mult, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K H1/FY: Underlying loans and advances to customers (GBP £m)",
                        }
                    elif lbl.startswith("customer deposits"):
                        out[(p_end, "TOTAL_DEPOSITS")] = {
                            "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                            "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                            "filing_date": fdate, "metric_id": "TOTAL_DEPOSITS",
                            "value_m": round(val * mult, 2), "source_url": source_url,
                            "ecl_stage_note": "6-K H1/FY: Customer deposits (GBP £m)",
                        }
                    elif lbl == "cet1 ratio":
                        ratio = val / 100.0 if val > 1.0 else val
                        if 0.05 <= ratio <= 0.30:
                            out[(p_end, "CET1_RATIO")] = {
                                "entity_id": "LYG", "accounting_regime": "IFRS_9", "currency": "GBP",
                                "period_end": p_end, "fiscal_year": yr, "fiscal_quarter": q,
                                "filing_date": fdate, "metric_id": "CET1_RATIO",
                                "value_m": round(ratio, 4), "source_url": source_url,
                                "ecl_stage_note": "6-K H1/FY: CET1 ratio",
                            }

    return out


def _collect_ims_filings(headers: dict[str, str]) -> list[tuple[str, str, str]]:
    """Return oldest-first (filing_date, accn, primary_doc) for LYG Q1/Q3 IMS + H1/FY Results 6-Ks (2022-2026)."""
    sub = requests.get(f"https://data.sec.gov/submissions/CIK{LYG_CIK}.json", headers=headers, timeout=30).json()
    buckets = [sub["filings"]["recent"]]
    for fobj in sub["filings"].get("files", [])[:2]:
        arch = requests.get(f"https://data.sec.gov/submissions/{fobj['name']}", headers=headers, timeout=30).json()
        buckets.append(arch)

    found: list[tuple[str, str, str]] = []
    for rec in buckets:
        for f, d, accn, doc, desc in zip(
            rec["form"], rec["filingDate"], rec["accessionNumber"], rec["primaryDocument"], rec["primaryDocDescription"]
        ):
            if f != "6-K" or d < "2022-04-01":
                continue
            dl = (desc + " " + doc).lower()
            if "interim management statement" in dl or "lbg6-kims" in dl or (
                ("half" in dl or "full year" in dl or "2025 results" in dl or "2024 results" in dl)
                and "annual report" not in dl
            ):
                found.append((d, accn, doc))

    # Keep BOTH RNS wire IMS and Lloyds-filed lbg6-kims filings on the same date (sorted so lbg6-kims runs last for exact £m BS)
    by_key: dict[tuple[str, str], tuple[str, str, str]] = {}
    for item in found:
        d, accn, doc = item
        kind = "1_lbg" if "lbg6-kims" in doc.lower() else "0_rns"
        by_key[(d, kind)] = item
    return [by_key[k] for k in sorted(by_key)]


def main() -> None:
    headers = _get_sec_headers()
    filings = _collect_ims_filings(headers)
    print(f"[LYG] Found {len(filings)} SEC 6-K IMS filings (2022-2026).")
    merged: dict[tuple[str, str], dict[str, object]] = {}
    for fdate, accn, doc in filings:
        accn_nodash = accn.replace("-", "")
        doc_url = f"https://www.sec.gov/Archives/edgar/data/{int(LYG_CIK)}/{accn_nodash}/{doc}"
        idx_url = _filing_index_url(LYG_CIK, accn)
        r = requests.get(doc_url, headers=headers, timeout=45)
        if r.status_code != 200:
            continue
        parsed = _parse_6k_html(r.text, fdate, idx_url)
        n_q = len({p for p, m in parsed if m == "NET_REV"})
        print(f"  {fdate} {accn}: {len(parsed)} rows ({n_q} IS qtrs)")
        merged.update(parsed)

    out_path = IFRS_DIR / "lyg_quarterly.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for k in sorted(merged):
            w.writerow({c: merged[k][c] for c in CSV_COLUMNS})

    is_q = sorted({p for p, m in merged if m == "NET_REV"})
    bs_a = len({p for p, m in merged if m == "TOTAL_ASSETS"})
    print(f"\n[LYG] Wrote {len(merged)} rows -> {out_path}")
    print(f"  IS quarters: {len(is_q)} ({is_q[0]}..{is_q[-1]})" if is_q else "  IS quarters: 0")
    print(f"  BS TOTAL_ASSETS quarters: {bs_a}")


if __name__ == "__main__":
    main()
