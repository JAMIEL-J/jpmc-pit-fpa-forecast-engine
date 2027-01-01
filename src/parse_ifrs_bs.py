"""Extract HSBC and STAN Balance Sheet & Capital rows from official IR Data Packs.

Merges the 6 balance-sheet/capital metrics into `data/ifrs/hsbc_quarterly.csv` and
`data/ifrs/stan_quarterly.csv` without modifying existing Income Statement rows:
  - TOTAL_ASSETS, TOTAL_LIABILITIES, TOTAL_LOANS, TOTAL_DEPOSITS, TOTAL_EQUITY (USD $M)
  - CET1_RATIO (decimal ratio, e.g. 0.139 for 13.9%)
"""

from __future__ import annotations

import csv
import re
import sys
from datetime import datetime
from pathlib import Path

import openpyxl

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.parse_ifrs_datapack import (
    CSV_COLUMNS,
    HSBC_PACKS,
    IFRS_DIR,
    MIN_PERIOD,
    RAW_DIR,
    STAN_FY22_DATE,
    STAN_FY22_FILE,
    STAN_FY22_URL,
    STAN_Q326_DATE,
    STAN_Q326_FILE,
    STAN_Q326_URL,
    _parse_any_date,
    _quarter_end_from_label,
)

BS_TOL_M = 5.0


def _find_row_idx(rows: list[tuple[object, ...]], prefixes: tuple[str, ...]) -> tuple[int, str] | None:
    for idx, r in enumerate(rows):
        candidates = []
        for col_i in (0, 1):
            if col_i < len(r) and r[col_i] is not None:
                s = str(r[col_i]).strip()
                if s:
                    candidates.append(s)
        for lbl in candidates:
            ll = lbl.lower()
            for p in prefixes:
                if ll.startswith(p.lower()):
                    return idx, lbl
    return None


def _parse_float(val: object) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("%", "")
    if not s or s.startswith("#") or s in ("-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_hsbc_bs_pack(xlsx_path: Path, filing_date: str, source_url: str) -> dict[tuple[str, str], dict[str, object]]:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws = wb["Group balance sheet"]
    rows = list(ws.iter_rows(min_row=1, max_row=95, values_only=True))
    wb.close()

    # Find date header row (contains '2026-09-30' / datetime objects under 'Balance sheet date')
    header_row = None
    for idx, r in enumerate(rows[:10]):
        if sum(1 for v in r if _parse_any_date(v) is not None) >= 3:
            header_row = r
            break
    if header_row is None:
        return {}

    r_assets = _find_row_idx(rows, ("total assets",))
    r_liab = _find_row_idx(rows, ("total liabilities",))
    r_loans = _find_row_idx(rows, ("loans and advances to customers (net)", "loans and advances to customers"))
    r_dep = _find_row_idx(rows, ("customer accounts",))
    r_eq = _find_row_idx(rows, ("total equity",))
    r_cet1 = _find_row_idx(rows, ("common equity tier 1 ratio", "common equity tier 1 capital ratio"))

    mapping = [
        ("TOTAL_ASSETS", r_assets, False),
        ("TOTAL_LIABILITIES", r_liab, False),
        ("TOTAL_LOANS", r_loans, False),
        ("TOTAL_DEPOSITS", r_dep, False),
        ("TOTAL_EQUITY", r_eq, False),
        ("CET1_RATIO", r_cet1, True),
    ]

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, val in enumerate(header_row):
        p_end = _parse_any_date(val)
        from src.config import INGEST_MAX_PERIOD
        if not p_end or p_end < MIN_PERIOD or p_end > INGEST_MAX_PERIOD:
            continue
        dt = datetime.strptime(p_end, "%Y-%m-%d")
        fy, fq = dt.year, (dt.month - 1) // 3 + 1
        for mid, hit, is_ratio in mapping:
            if hit is None:
                continue
            r_idx, lbl = hit
            if c_idx >= len(rows[r_idx]):
                continue
            num = _parse_float(rows[r_idx][c_idx])
            if num is None:
                continue
            if is_ratio and num > 1.0:
                num = num / 100.0
            out[(p_end, mid)] = {
                "entity_id": "HSBC",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": filing_date,
                "metric_id": mid,
                "value_m": round(num, 4 if is_ratio else 2),
                "source_url": source_url,
                "ecl_stage_note": f"Group balance sheet: {lbl}",
            }
    return out


def _parse_stan_fy22_bs(xlsx_path: Path) -> dict[tuple[str, str], dict[str, object]]:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws_bs = wb["Balance sheet and liquidity"]
    bs_rows = list(ws_bs.iter_rows(min_row=1, max_row=22, values_only=True))
    ws_cap = wb["Capital base and ratios"]
    cap_rows = list(ws_cap.iter_rows(min_row=1, max_row=16, values_only=True))
    wb.close()

    header = bs_rows[2]
    r_assets = _find_row_idx(bs_rows, ("total assets",))
    r_liab = _find_row_idx(bs_rows, ("total liabilities",))
    r_loans = _find_row_idx(bs_rows, ("loans and advances to customers",))
    r_dep = _find_row_idx(bs_rows, ("customer accounts",))
    r_eq = _find_row_idx(bs_rows, ("equity", "total equity"))
    r_cet1 = _find_row_idx(cap_rows, ("cet1 capital ratio end point", "cet1 capital ratio"))

    # Map CET1 from cap_rows by date
    cet1_by_p: dict[str, float] = {}
    cap_header = cap_rows[2]
    if r_cet1 is not None:
        for c_idx, lbl in enumerate(cap_header):
            if isinstance(lbl, str) and any(tok in lbl.lower() for tok in ("change", "vs", "%")):
                continue
            p_end = _parse_any_date(lbl)
            if p_end and p_end not in cet1_by_p and c_idx < len(cap_rows[r_cet1[0]]):
                num = _parse_float(cap_rows[r_cet1[0]][c_idx])
                if num is not None:
                    cet1_by_p[p_end] = num / 100.0 if num > 1.0 else num

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, lbl in enumerate(header):
        if isinstance(lbl, str) and any(tok in lbl.lower() for tok in ("change", "vs", "%")):
            continue
        p_end = _parse_any_date(lbl)
        if not p_end or p_end < MIN_PERIOD or p_end > "2022-12-31":
            continue
        if (p_end, "TOTAL_ASSETS") in out:
            raise ValueError(f"Duplicate STAN FY22 balance-sheet column for {p_end}: {lbl!r}")
        dt = datetime.strptime(p_end, "%Y-%m-%d")
        fy, fq = dt.year, (dt.month - 1) // 3 + 1
        for mid, hit in (
            ("TOTAL_ASSETS", r_assets),
            ("TOTAL_LIABILITIES", r_liab),
            ("TOTAL_LOANS", r_loans),
            ("TOTAL_DEPOSITS", r_dep),
            ("TOTAL_EQUITY", r_eq),
        ):
            if hit is None or c_idx >= len(bs_rows[hit[0]]):
                continue
            num = _parse_float(bs_rows[hit[0]][c_idx])
            if num is None:
                continue
            out[(p_end, mid)] = {
                "entity_id": "STAN",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": STAN_FY22_DATE,
                "metric_id": mid,
                "value_m": round(num, 2),
                "source_url": STAN_FY22_URL,
                "ecl_stage_note": f"Balance sheet and liquidity: {hit[1]}",
            }
        if p_end in cet1_by_p:
            out[(p_end, "CET1_RATIO")] = {
                "entity_id": "STAN",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": STAN_FY22_DATE,
                "metric_id": "CET1_RATIO",
                "value_m": round(cet1_by_p[p_end], 4),
                "source_url": STAN_FY22_URL,
                "ecl_stage_note": f"Capital base and ratios: {r_cet1[1] if r_cet1 else 'CET1 ratio'}",
            }
    return out


def _parse_stan_q326_bs(xlsx_path: Path) -> dict[tuple[str, str], dict[str, object]]:
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws = wb["Balance sheet & capital"]
    rows = list(ws.iter_rows(min_row=1, max_row=50, values_only=True))
    wb.close()

    header = rows[2]
    r_assets = _find_row_idx(rows, ("total assets",))
    r_liab = _find_row_idx(rows, ("total liabilities",))
    r_loans = _find_row_idx(rows, ("loans and advances to customers",))
    r_dep = _find_row_idx(rows, ("customer accounts",))
    r_eq = _find_row_idx(rows, ("total equity",))
    r_cet1 = _find_row_idx(rows, ("cet1 capital ratio",))

    mapping = [
        ("TOTAL_ASSETS", r_assets, False),
        ("TOTAL_LIABILITIES", r_liab, False),
        ("TOTAL_LOANS", r_loans, False),
        ("TOTAL_DEPOSITS", r_dep, False),
        ("TOTAL_EQUITY", r_eq, False),
        ("CET1_RATIO", r_cet1, True),
    ]

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, val in enumerate(header):
        if not isinstance(val, str):
            continue
        parsed = _quarter_end_from_label(val)
        if not parsed:
            continue
        p_end, fy, fq = parsed
        for mid, hit, is_ratio in mapping:
            if hit is None or c_idx >= len(rows[hit[0]]):
                continue
            num = _parse_float(rows[hit[0]][c_idx])
            if num is None:
                continue
            if is_ratio and num > 1.0:
                num = num / 100.0
            out[(p_end, mid)] = {
                "entity_id": "STAN",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": STAN_Q326_DATE,
                "metric_id": mid,
                "value_m": round(num, 4 if is_ratio else 2),
                "source_url": STAN_Q326_URL,
                "ecl_stage_note": f"Balance sheet & capital: {hit[1]}",
            }
    return out


def _merge_into_csv(csv_path: Path, new_rows: dict[tuple[str, str], dict[str, object]]) -> None:
    existing: dict[tuple[str, str], dict[str, object]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            existing[(row["period_end"], row["metric_id"])] = dict(row)
    existing.update(new_rows)
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        w.writeheader()
        for k in sorted(existing):
            w.writerow({col: existing[k][col] for col in CSV_COLUMNS})


def _audit(entity_id: str, rows: dict[tuple[str, str], dict[str, object]]) -> None:
    by_p: dict[str, dict[str, float]] = {}
    for (p, m), r in rows.items():
        by_p.setdefault(p, {})[m] = float(r["value_m"])
    worst = (0.0, "")
    for p, m in sorted(by_p.items()):
        if all(k in m for k in ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY")):
            d = abs(m["TOTAL_ASSETS"] - (m["TOTAL_LIABILITIES"] + m["TOTAL_EQUITY"]))
            if d > worst[0]:
                worst = (d, p)
    print(f"[{entity_id}] {len(by_p)} qtrs | max A-(L+E) = ${worst[0]:.2f}M (at {worst[1]}) -> {'PASS' if worst[0] <= BS_TOL_M else 'FAIL'}")


def main() -> None:
    hsbc_bs: dict[tuple[str, str], dict[str, object]] = {}
    for fname, fdate, url in HSBC_PACKS:
        hsbc_bs.update(_parse_hsbc_bs_pack(RAW_DIR / fname, fdate, url))
    _audit("HSBC", hsbc_bs)
    _merge_into_csv(IFRS_DIR / "hsbc_quarterly.csv", hsbc_bs)

    stan_bs: dict[tuple[str, str], dict[str, object]] = {}
    stan_bs.update(_parse_stan_fy22_bs(RAW_DIR / STAN_FY22_FILE))
    stan_bs.update(_parse_stan_q326_bs(RAW_DIR / STAN_Q326_FILE))
    _audit("STAN", stan_bs)
    _merge_into_csv(IFRS_DIR / "stan_quarterly.csv", stan_bs)


if __name__ == "__main__":
    main()
