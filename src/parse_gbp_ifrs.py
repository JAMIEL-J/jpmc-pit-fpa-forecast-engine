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
from src.config import INGEST_MAX_PERIOD
from src.parse_ifrs_datapack import CSV_COLUMNS, IFRS_DIR, MIN_PERIOD, RAW_DIR

MAX_PERIOD = INGEST_MAX_PERIOD
TOL_M = 1.5

BCS_PACKS = [
    ("bcs_fy2022.xlsx", "2023-02-15", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/2022FullYearResults/20230215-Barclays-FY2022-Results-financial-tables.xlsx"),
    ("bcs_fy2023.xlsx", "2024-02-20", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2023Results/20240220-Barclays-FY2023-Results-Financial-Tables.xlsx"),
    ("bcs_fy2024.xlsx", "2025-02-13", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2024Results/FY24-BPLC-Results-Excel.xlsx"),
    ("bcs_fy2025.xlsx", "2026-02-10", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/FullYear2025Results/FY25-BPLC-Results-Excel.xlsx"),
    ("bcs_q32026.xlsx", "2026-10-22", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q32026Results/Q326-BPLC-Results-Tables.xlsx"),
]

BCS_INTERIM_BS_PACKS = [
    ("bcs_q12022.xlsx", "2022-04-28", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q12022Results/20220428-BPLC-Q122-Excel-tables.xlsx"),
    ("bcs_h12022.xlsx", "2022-07-28", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/HY2022/20220728-Barclays-H122-Results-financial-tables.xlsx"),
    ("bcs_q32022.xlsx", "2022-10-26", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q3022Results/20221026-Barclays-Q3-2022-Results-financial-tables.xlsx"),
    ("bcs_q12023.xlsx", "2023-04-27", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/2023Q1Results/Barclays-Q12023-Excel-tables.xlsx"),
    ("bcs_h12023.xlsx", "2023-07-27", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/H12023Results/Barclays-H12023-Excel-tables.xlsx"),
    ("bcs_q32023.xlsx", "2023-10-24", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q32023Results/Barclays-Q32023-Excel-tables.xlsx"),
    ("bcs_q12024.xlsx", "2024-04-25", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q12024Results/Q124-BPLC-Results-tables.xlsx"),
    ("bcs_h12024.xlsx", "2024-08-01", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/H12024Results/HY24-BPLC-Results-Excel.xlsx"),
    ("bcs_q32024.xlsx", "2024-10-24", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q32024Results/Q324-BPLC-Results-Excel.xlsx"),
    ("bcs_q12025.xlsx", "2025-04-30", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q12025Results/Q125-BPLC-Results-Excel.xlsx"),
    ("bcs_h12025.xlsx", "2025-07-29", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/H12025Results/H125-BPLC-Results-Excel.xlsx"),
    ("bcs_q32025.xlsx", "2025-10-22", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q32025Results/Q325-BPLC-Results-Excel.xlsx"),
    ("bcs_q12026.xlsx", "2026-04-29", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/Q12026Results/Q126-BPLC-Results-Tables.xlsx"),
    ("bcs_h12026.xlsx", "2026-07-29", "https://home.barclays/content/dam/home-barclays/documents/investor-relations/ResultAnnouncements/H12026Results/Q226-BPLC-Results-Tables.xlsx"),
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

        # BS items are in £bn -> multiply by 1000 to £m (do not overwrite exact £m from Condensed BS)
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

    # Condensed consolidated BS (exact £m for Total assets, Total liabilities, Total equity)
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    bs_sname = next((s for s in wb.sheetnames if s.strip().lower().startswith("condensed consolidated bs")), None)
    if bs_sname is not None:
        ws_bs = wb[bs_sname]
        bs_rows = list(ws_bs.iter_rows(min_row=1, max_row=55, values_only=True))
        wb.close()
        bs_cols: list[tuple[int, str, int, int]] = []
        for r in bs_rows[:6]:
            for ci, v in enumerate(r):
                if v is None:
                    continue
                p_str: str | None = None
                if isinstance(v, datetime):
                    p_str = v.strftime("%Y-%m-%d")
                else:
                    m_dmy = re.search(r"(\d{2})\.(\d{2})\.(\d{2})", str(v))
                    if m_dmy:
                        dd, mm, yy = m_dmy.groups()
                        p_str = f"20{yy}-{mm}-{dd}"
                if p_str and MIN_PERIOD <= p_str <= MAX_PERIOD:
                    fy_b = int(p_str[:4])
                    fq_b = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}.get(p_str[5:], 0)
                    if fq_b:
                        bs_cols.append((ci, p_str, fy_b, fq_b))
            if bs_cols:
                break
        def _find_exact(rows_list: list[tuple[object, ...]], label: str) -> tuple[int, str] | None:
            for idx, r in enumerate(rows_list):
                for col_i in (0, 1):
                    if col_i < len(r) and r[col_i] is not None:
                        lbl = str(r[col_i]).strip()
                        if lbl.lower() == label.lower():
                            return idx, lbl
            return None

        r_bs_a = _find_exact(bs_rows, "total assets")
        r_bs_l = _find_exact(bs_rows, "total liabilities")
        r_bs_e = _find_exact(bs_rows, "total equity")
        for ci, p_end, fy_b, fq_b in bs_cols:
            for mid, hit in (("TOTAL_ASSETS", r_bs_a), ("TOTAL_LIABILITIES", r_bs_l), ("TOTAL_EQUITY", r_bs_e)):
                if hit is None or ci >= len(bs_rows[hit[0]]):
                    continue
                val = _to_float(bs_rows[hit[0]][ci])
                if val is None:
                    continue
                out[(p_end, mid)] = {
                    "entity_id": "BCS", "accounting_regime": "IFRS_9", "currency": "GBP",
                    "period_end": p_end, "fiscal_year": fy_b, "fiscal_quarter": fq_b,
                    "filing_date": filing_date, "metric_id": mid,
                    "value_m": round(float(val), 2), "source_url": source_url,
                    "ecl_stage_note": f"{bs_sname}: {hit[1]} (GBP £m)",
                }
    else:
        wb.close()
    return out


def _parse_bcs_condensed_bs(xlsx_path: Path, filing_date: str, source_url: str) -> dict[tuple[str, str], dict[str, object]]:
    """Extract exact £m Total assets, Total liabilities, Total equity from Condensed consolidated BS."""
    out: dict[tuple[str, str], dict[str, object]] = {}
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    bs_sname = next((s for s in wb.sheetnames if s.strip().lower().startswith("condensed consolidated bs")), None)
    if bs_sname is None:
        wb.close()
        return out
    bs_rows = list(wb[bs_sname].iter_rows(min_row=1, max_row=60, values_only=True))
    wb.close()

    bs_cols: list[tuple[int, str, int, int]] = []
    for r in bs_rows[:8]:
        for ci, v in enumerate(r):
            if v is None:
                continue
            p_str: str | None = None
            if isinstance(v, datetime):
                p_str = v.strftime("%Y-%m-%d")
            else:
                vs = str(v)
                m_dmy = re.search(r"(\d{2})\.(\d{2})\.(\d{2})", vs)
                if m_dmy:
                    dd, mm, yy = m_dmy.groups()
                    p_str = f"20{yy}-{mm}-{dd}"
                else:
                    m_txt = re.search(r"(31|30|28|29)\s+(mar(?:ch)?|jun(?:e)?|sep(?:t|tember)?|dec(?:ember)?)\s+(20\d{2})", vs, re.I)
                    if m_txt:
                        mon_k = m_txt.group(2).lower()
                        md = {"mar": "03-31", "march": "03-31", "jun": "06-30", "june": "06-30", "sep": "09-30", "sept": "09-30", "september": "09-30", "dec": "12-31", "december": "12-31"}[mon_k]
                        p_str = f"{m_txt.group(3)}-{md}"
            if p_str and MIN_PERIOD <= p_str <= MAX_PERIOD:
                fy_b = int(p_str[:4])
                fq_b = {"03-31": 1, "06-30": 2, "09-30": 3, "12-31": 4}.get(p_str[5:], 0)
                if fq_b:
                    bs_cols.append((ci, p_str, fy_b, fq_b))
        if bs_cols:
            break

    def _find_exact(label: str) -> tuple[int, str] | None:
        for idx, r in enumerate(bs_rows):
            for col_i in (0, 1):
                if col_i < len(r) and r[col_i] is not None:
                    lbl = str(r[col_i]).strip()
                    if lbl.lower() == label.lower():
                        return idx, lbl
        return None

    r_bs_a = _find_exact("total assets")
    r_bs_l = _find_exact("total liabilities")
    r_bs_e = _find_exact("total equity")
    for ci, p_end, fy_b, fq_b in bs_cols:
        for mid, hit in (("TOTAL_ASSETS", r_bs_a), ("TOTAL_LIABILITIES", r_bs_l), ("TOTAL_EQUITY", r_bs_e)):
            if hit is None or ci >= len(bs_rows[hit[0]]):
                continue
            val = _to_float(bs_rows[hit[0]][ci])
            if val is None:
                continue
            out[(p_end, mid)] = {
                "entity_id": "BCS", "accounting_regime": "IFRS_9", "currency": "GBP",
                "period_end": p_end, "fiscal_year": fy_b, "fiscal_quarter": fq_b,
                "filing_date": filing_date, "metric_id": mid,
                "value_m": round(float(val), 2), "source_url": source_url,
                "ecl_stage_note": f"{bs_sname}: {hit[1]} (GBP £m)",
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
    bs_rows = list(wb["1.2 - Balance Sheet"].iter_rows(min_row=1, max_row=55, values_only=True))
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
    r_pti = _find_row(is_rows, ("operating profit before tax", "operating (loss)/profit before tax"))
    r_tax = _find_row(is_rows, ("tax credit/(charge)", "tax charge", "tax (charge)"))
    r_ni = _find_row(is_rows, ("profit from continuing operations", "(loss)/profit from continuing operations", "profit for the period", "(loss)/profit for the period"))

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
        parsed = _parse_bcs_pack(RAW_DIR / fn, fd, url)
        for k, row in parsed.items():
            # Never overwrite exact £m Condensed consolidated BS TOTAL_ASSETS with rounded £bn*1000
            if k[1] == "TOTAL_ASSETS" and k in bcs and "Condensed consolidated BS" in str(bcs[k]["ecl_stage_note"]) and "Group Qrtly" in str(row["ecl_stage_note"]):
                continue
            bcs[k] = row
    # Backfill interim Q1/H1/Q3 TOTAL_ASSETS/TOTAL_LIABILITIES/TOTAL_EQUITY in exact £m
    for fn, fd, url in BCS_INTERIM_BS_PACKS:
        p = RAW_DIR / fn
        if not p.exists():
            continue
        for k, row in _parse_bcs_condensed_bs(p, fd, url).items():
            if k not in bcs or (k[1] == "TOTAL_ASSETS" and "Group Qrtly" in str(bcs[k]["ecl_stage_note"])):
                bcs[k] = row
    _write_and_audit("BCS", bcs, IFRS_DIR / "bcs_quarterly.csv")

    nwg: dict[tuple[str, str], dict[str, object]] = {}
    for fn, fd, url in NWG_PACKS:
        nwg.update(_parse_nwg_pack(RAW_DIR / fn, fd, url))
    _write_and_audit("NWG", nwg, IFRS_DIR / "nwg_quarterly.csv")


if __name__ == "__main__":
    main()
