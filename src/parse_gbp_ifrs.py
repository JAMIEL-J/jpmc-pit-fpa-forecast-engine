"""Parse official Barclays (BCS) and NatWest Group (NWG) IR Excel packs in native GBP £M.

Covers 19 quarters (2022-03-31 to 2026-09-30) for both BCS and NWG:
  - BCS: 'Group Qrtly' across bcs_fy2022 .. bcs_q32026 (IS in £m, BS in £bn x 1000)
  - NWG: '1.1 - Income Statement', '1.2 - Balance Sheet', '2.2 Analysis - Capital'
         across nwg_q42022 .. nwg_q32026 (all in £m; CET1 decimal)

Note: Lloyds Banking Group (LYG) is omitted here because lloydsbankinggroup.com
serves a JS/bot-protected shell without direct .xlsx links over plain HTTP.
Never fabricates missing values: omits TOTAL_LIABILITIES/TOTAL_EQUITY for BCS
where 'Group Qrtly' does not disclose them.
"""

from __future__ import annotations

import csv
import re
import sys
import warnings
from datetime import datetime
from pathlib import Path

import openpyxl

warnings.filterwarnings("ignore", category=UserWarning, module="openpyxl")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.parse_ifrs_datapack import CSV_COLUMNS, IFRS_DIR, MIN_PERIOD, RAW_DIR

MAX_PERIOD = "2026-09-30"
TOL_M = 1.5

BCS_PACKS = [
    ("bcs_fy2022.xlsx", "2023-02-15", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/2022FullYearResults/20230215-Barclays-FY2022-Results-financial-tables.xlsx"),
    ("bcs_fy2023.xlsx", "2024-02-20", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2023Results/20240220-Barclays-FY2023-Results-Financial-Tables.xlsx"),
    ("bcs_fy2024.xlsx", "2025-02-13", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2024Results/FY24-BPLC-Results-Excel.xlsx"),
    ("bcs_fy2025.xlsx", "2026-02-10", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2025Results/FY25-BPLC-Results-Excel.xlsx"),
    ("bcs_q32026.xlsx", "2026-10-22", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q32026Results/Q326-BPLC-Results-Tables.xlsx"),
]

NWG_PACKS = [
    ("nwg_q42022.xlsx", "2023-02-17", "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/17022023/nwg-excel-data.xlsx"),
    ("nwg_q42023.xlsx", "2024-02-16", "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/16022024/nwg-excel-data-2023.xlsx"),
    ("nwg_q42024.xlsx", "2025-02-14", "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/14022025/nwg-excel-data-q4-2024-financial-supplement.xlsx"),
    ("nwg_q42025.xlsx", "2026-02-13", "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/13022026/nwg-excel-data-q4-2025-financial-supplement.xlsx"),
    ("nwg_q32026.xlsx", "2026-10-30", "https://investors.natwestgroup.com/~/media/Files/R/RBS-IR-V2/results-center/30102026/nwg-q3-2026-financial-supplement.xlsx"),
]

_MONTH_MAP = {"march": "03-31", "june": "06-30", "september": "09-30", "december": "12-31"}


def _to_float(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("£", "").replace("%", "")
    if not s or s in ("-", "–", "—") or s.startswith("#"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_bcs_qlabel(val: object) -> tuple[str, int, int] | None:
    if not isinstance(val, str):
        return None
    m = re.fullmatch(r"Q([1-4])['’\s]?(\d{2})", val.strip(), re.I)
    if not m:
        return None
    q, yr = int(m.group(1)), 2000 + int(m.group(2))
    md = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[q]
    return f"{yr}-{md}", yr, q


def _find_row(rows: list[tuple[object, ...]], prefixes: tuple[str, ...]) -> tuple[int, str] | None:
    for idx, r in enumerate(rows):
        for col_i in (0, 1):
            if col_i < len(r) and r[col_i] is not None:
                lbl = str(r[col_i]).strip()
                ll = lbl.lower()
                for p in prefixes:
                    if ll == p.lower() or ll.startswith(p.lower()):
                        return idx, lbl
    return None


def _parse_bcs_pack(xlsx_path: Path, filing_date: str, source_url: str) -> dict[tuple[str, str], dict[str, object]]:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    sname = next((s for s in wb.sheetnames if s.strip().lower() == "group qrtly"), None)
    if sname is None:
        wb.close()
        raise KeyError(f"Group Qrtly not found in {xlsx_path.name}: {wb.sheetnames[:10]}")
    ws = wb[sname]
    rows = list(ws.iter_rows(min_row=1, max_row=55, values_only=True))
    wb.close()

    header_row = None
    for r in rows[:6]:
        if sum(1 for v in r if _parse_bcs_qlabel(v) is not None) >= 2:
            header_row = r
            break
    if header_row is None:
        return {}

    r_nii = _find_row(rows, ("net interest income",))
    r_nir = _find_row(rows, ("net fee, commission and other income",))
    r_rev = _find_row(rows, ("total income",))
    r_nie = _find_row(rows, ("total operating expenses",))
    r_oth = _find_row(rows, ("other net income", "other net (expenses)"))
    r_pcl = _find_row(rows, ("credit impairment charges",))
    r_pti = _find_row(rows, ("profit before tax",))
    r_tax = _find_row(rows, ("tax charge", "tax (charges)", "tax credit"))
    r_ni = _find_row(rows, ("profit after tax",))
    r_assets = _find_row(rows, ("total assets",))
    r_loans = _find_row(rows, ("loans and advances to customers at amortised cost",))
    r_dep = _find_row(rows, ("deposits at amortised cost",))
    r_cet1 = _find_row(rows, ("common equity tier 1 ratio",))

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, lbl in enumerate(header_row):
        parsed = _parse_bcs_qlabel(lbl)
        if not parsed:
            continue
        p_end, fy, fq = parsed
        if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
            continue

        def _g(hit: tuple[int, str] | None) -> float | None:
            if hit is None or c_idx >= len(rows[hit[0]]):
                return None
            return _to_float(rows[hit[0]][c_idx])

        nii, nir, rev = _g(r_nii), _g(r_nir), _g(r_rev)
        nie_raw, oth, pcl_raw = _g(r_nie), _g(r_oth) or 0.0, _g(r_pcl)
        pti, tax_raw, ni = _g(r_pti), _g(r_tax), _g(r_ni)
        if None in (nii, nir, rev, nie_raw, pcl_raw, pti, tax_raw, ni):
            continue

        is_metrics = [
            ("NII", nii, "Group Qrtly: Net interest income (GBP £m)"),
            ("NIR", nir, "Group Qrtly: Net fee, commission and other income (GBP £m)"),
            ("NET_REV", rev, "Group Qrtly: Total income (GBP £m)"),
            ("NIE", -nie_raw, "Group Qrtly: Total operating expenses; sign flipped positive (GBP £m)"),
            ("PCL", -pcl_raw, "Group Qrtly: Credit impairment charges; sign flipped positive (GBP £m)"),
            ("ASSOCIATES_JV", oth, "Group Qrtly: Other net income/(expenses) incl. associates/JVs (GBP £m)"),
            ("PTI", pti, "Group Qrtly: Profit before tax (GBP £m)"),
            ("TAX", -tax_raw, "Group Qrtly: Tax charges; sign flipped positive (GBP £m)"),
            ("NET_INC", ni, "Group Qrtly: Profit after tax (GBP £m; pre-AT1/NCI)"),
        ]
        for mid, val, note in is_metrics:
            out[(p_end, mid)] = {
                "entity_id": "BCS", "accounting_regime": "IFRS_9", "currency": "GBP",
                "period_end": p_end, "fiscal_year": fy, "fiscal_quarter": fq,
                "filing_date": filing_date, "metric_id": mid,
                "value_m": round(float(val), 2), "source_url": source_url, "ecl_stage_note": note,
            }

        # BS items are in £bn -> multiply by 1000 to £m
        for mid, hit, mult in (
            ("TOTAL_ASSETS", r_assets, 1000.0),
            ("TOTAL_LOANS", r_loans, 1000.0),
            ("TOTAL_DEPOSITS", r_dep, 1000.0),
            ("CET1_RATIO", r_cet1, 1.0),
        ):
            v = _g(hit)
            if v is not None:
                if mid == "CET1_RATIO" and v > 1.0:
                    v /= 100.0
                out[(p_end, mid)] = {
                    "entity_id": "BCS", "accounting_regime": "IFRS_9", "currency": "GBP",
                    "period_end": p_end, "fiscal_year": fy, "fiscal_quarter": fq,
                    "filing_date": filing_date, "metric_id": mid,
                    "value_m": round(float(v) * mult, 4 if mid == "CET1_RATIO" else 2),
                    "source_url": source_url,
                    "ecl_stage_note": f"Group Qrtly: {hit[1] if hit else mid}",
                }
    return out


def _nwg_cols_by_period(rows: list[tuple[object, ...]], mode: str) -> list[tuple[int, str, int, int]]:
    """Extract standalone quarter column indices from NWG 2-row (year / period) headers."""
    # Find year row + sub-header row
    yr_row_i = None
    for i, r in enumerate(rows[:10]):
        if any(str(v).strip() in ("2022", "2023", "2024", "2025", "2026") for v in r if v is not None):
            yr_row_i = i
            break
    if yr_row_i is None or yr_row_i + 1 >= len(rows):
        return []
    yr_row = rows[yr_row_i]
    sub_row = rows[yr_row_i + 1]

    cur_yr = None
    out: list[tuple[int, str, int, int]] = []
    max_len = max(len(yr_row), len(sub_row))
    for c in range(max_len):
        yv = yr_row[c] if c < len(yr_row) else None
        if yv is not None:
            ys = str(yv).strip()
            m_y = re.match(r"^(20\d{2})$", ys)
            if m_y:
                cur_yr = int(m_y.group(1))
        sv = sub_row[c] if c < len(sub_row) else None
        if cur_yr is None or sv is None:
            continue
        ss = str(sv).strip().lower()
        if mode == "is":
            m_q = re.fullmatch(r"q([1-4])", ss)
            if m_q:
                q = int(m_q.group(1))
                md = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[q]
                p_end = f"{cur_yr}-{md}"
                if MIN_PERIOD <= p_end <= MAX_PERIOD:
                    out.append((c, p_end, cur_yr, q))
        else:
            for mon, md in _MONTH_MAP.items():
                if mon in ss:
                    q = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}[md]
                    p_end = f"{cur_yr}-{md}"
                    if MIN_PERIOD <= p_end <= MAX_PERIOD:
                        out.append((c, p_end, cur_yr, q))
                    break
    return out


def _parse_nwg_pack(xlsx_path: Path, filing_date: str, source_url: str) -> dict[tuple[str, str], dict[str, object]]:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    is_rows = list(wb["1.1 - Income Statement"].iter_rows(min_row=1, max_row=30, values_only=True))
    bs_rows = list(wb["1.2 - Balance Sheet"].iter_rows(min_row=1, max_row=40, values_only=True))
    cap_sheet = next((s for s in wb.sheetnames if "capital" in s.lower()), None)
    cap_rows = list(wb[cap_sheet].iter_rows(min_row=1, max_row=18, values_only=True)) if cap_sheet else []
    wb.close()

    out: dict[tuple[str, str], dict[str, object]] = {}

    # Income statement (standalone Q1..Q4 only, excludes YTD/Full year)
    r_nii = _find_row(is_rows, ("net interest income",))
    r_nir = _find_row(is_rows, ("total non-interest income", "non-interest income"))
    r_rev = _find_row(is_rows, ("total income",))
    r_nie = _find_row(is_rows, ("operating expenses",))
    r_pcl = _find_row(is_rows, ("impairment (losses)", "impairment losses"))
    r_pti = _find_row(is_rows, ("operating profit before tax",))
    r_tax = _find_row(is_rows, ("tax credit/(charge)", "tax charge", "tax (charge)"))
    r_ni = _find_row(is_rows, ("profit from continuing operations", "profit for the period"))

    for c_idx, p_end, fy, fq in _nwg_cols_by_period(is_rows, "is"):
        def _g(hit: tuple[int, str] | None) -> float | None:
            if hit is None or c_idx >= len(is_rows[hit[0]]):
                return None
            return _to_float(is_rows[hit[0]][c_idx])

        nii, nir, rev = _g(r_nii), _g(r_nir), _g(r_rev)
        nie_raw, pcl_raw = _g(r_nie), _g(r_pcl)
        pti, tax_raw, ni = _g(r_pti), _g(r_tax), _g(r_ni)
        if None in (nii, nir, rev, nie_raw, pcl_raw, pti, tax_raw, ni):
            continue
        for mid, val, note in (
            ("NII", nii, "1.1 - Income Statement: Net interest income (GBP £m)"),
            ("NIR", nir, "1.1 - Income Statement: Total non-interest income (GBP £m)"),
            ("NET_REV", rev, "1.1 - Income Statement: Total income (GBP £m)"),
            ("NIE", -nie_raw, "1.1 - Income Statement: Operating expenses; sign flipped positive (GBP £m)"),
            ("PCL", -pcl_raw, "1.1 - Income Statement: Impairment losses; sign flipped positive (GBP £m)"),
            ("PTI", pti, "1.1 - Income Statement: Operating profit before tax (GBP £m)"),
            ("TAX", -tax_raw, "1.1 - Income Statement: Tax charge; sign flipped positive (GBP £m)"),
            ("NET_INC", ni, "1.1 - Income Statement: Profit for the period (GBP £m; pre-AT1/NCI)"),
        ):
            out[(p_end, mid)] = {
                "entity_id": "NWG", "accounting_regime": "IFRS_9", "currency": "GBP",
                "period_end": p_end, "fiscal_year": fy, "fiscal_quarter": fq,
                "filing_date": filing_date, "metric_id": mid,
                "value_m": round(float(val), 2), "source_url": source_url, "ecl_stage_note": note,
            }

    # Balance Sheet
    r_assets = _find_row(bs_rows, ("total assets",))
    r_liab = _find_row(bs_rows, ("total liabilities",))
    r_loans = _find_row(bs_rows, ("loans to customers - amortised cost", "loans to customers"))
    r_dep = _find_row(bs_rows, ("customer deposits",))
    r_eq = _find_row(bs_rows, ("total equity",))
    for c_idx, p_end, fy, fq in _nwg_cols_by_period(bs_rows, "bs"):
        for mid, hit in (
            ("TOTAL_ASSETS", r_assets),
            ("TOTAL_LIABILITIES", r_liab),
            ("TOTAL_LOANS", r_loans),
            ("TOTAL_DEPOSITS", r_dep),
            ("TOTAL_EQUITY", r_eq),
        ):
            if hit is None or c_idx >= len(bs_rows[hit[0]]):
                continue
            v = _to_float(bs_rows[hit[0]][c_idx])
            if v is None:
                continue
            out[(p_end, mid)] = {
                "entity_id": "NWG", "accounting_regime": "IFRS_9", "currency": "GBP",
                "period_end": p_end, "fiscal_year": fy, "fiscal_quarter": fq,
                "filing_date": filing_date, "metric_id": mid,
                "value_m": round(v, 2), "source_url": source_url,
                "ecl_stage_note": f"1.2 - Balance Sheet: {hit[1]}",
            }

    # Capital (CET1 ratio)
    if cap_rows:
        r_cet1 = _find_row(cap_rows, ("cet1",))
        for c_idx, p_end, fy, fq in _nwg_cols_by_period(cap_rows, "bs"):
            if r_cet1 is None or c_idx >= len(cap_rows[r_cet1[0]]):
                continue
            v = _to_float(cap_rows[r_cet1[0]][c_idx])
            if v is None:
                continue
            if v > 1.0:
                v /= 100.0
            out[(p_end, "CET1_RATIO")] = {
                "entity_id": "NWG", "accounting_regime": "IFRS_9", "currency": "GBP",
                "period_end": p_end, "fiscal_year": fy, "fiscal_quarter": fq,
                "filing_date": filing_date, "metric_id": "CET1_RATIO",
                "value_m": round(v, 4), "source_url": source_url,
                "ecl_stage_note": f"{cap_sheet}: {r_cet1[1]}",
            }
    return out


def _write_and_audit(entity_id: str, rows: dict[tuple[str, str], dict[str, object]], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for k in sorted(rows):
            w.writerow({c: rows[k][c] for c in CSV_COLUMNS})

    by_p: dict[str, dict[str, float]] = {}
    for (p, m), r in rows.items():
        by_p.setdefault(p, {})[m] = float(r["value_m"])
    w_rev = w_pti = w_ni = w_bs = 0.0
    for p, m in sorted(by_p.items()):
        if all(k in m for k in ("NII", "NIR", "NET_REV")):
            w_rev = max(w_rev, abs((m["NII"] + m["NIR"]) - m["NET_REV"]))
        if all(k in m for k in ("NET_REV", "NIE", "PCL", "PTI")):
            br = m["NET_REV"] - m["NIE"] - m["PCL"] - m.get("OTHER_IMPAIRMENT", 0.0) + m.get("ASSOCIATES_JV", 0.0)
            w_pti = max(w_pti, abs(br - m["PTI"]))
        if all(k in m for k in ("PTI", "TAX", "NET_INC")):
            w_ni = max(w_ni, abs((m["PTI"] - m["TAX"]) - m["NET_INC"]))
        if all(k in m for k in ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY")):
            w_bs = max(w_bs, abs(m["TOTAL_ASSETS"] - (m["TOTAL_LIABILITIES"] + m["TOTAL_EQUITY"])))
    print(f"[{entity_id}] {len(by_p)} qtrs ({min(by_p)}..{max(by_p)}) | {len(rows)} rows")
    print(f"  Native GBP ties: REV=£{w_rev:.2f}M PTI=£{w_pti:.2f}M NI=£{w_ni:.2f}M BS=£{w_bs:.2f}M")


def main() -> None:
    bcs: dict[tuple[str, str], dict[str, object]] = {}
    for fn, fd, url in BCS_PACKS:
        bcs.update(_parse_bcs_pack(RAW_DIR / fn, fd, url))
    _write_and_audit("BCS", bcs, IFRS_DIR / "bcs_quarterly.csv")

    nwg: dict[tuple[str, str], dict[str, object]] = {}
    for fn, fd, url in NWG_PACKS:
        nwg.update(_parse_nwg_pack(RAW_DIR / fn, fd, url))
    _write_and_audit("NWG", nwg, IFRS_DIR / "nwg_quarterly.csv")


if __name__ == "__main__":
    main()
