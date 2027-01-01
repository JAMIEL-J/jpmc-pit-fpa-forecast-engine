"""Parse official HSBC and Standard Chartered IR Excel Data Packs into IFRS 9 CSVs.

Covers all 19 quarters (2022-03-31 to 2026-09-30) for both HSBC and STAN:
  - HSBC: 4Q22, 4Q23, 4Q24, 4Q25, 3Q26 Data Packs ('Group income statement')
  - STAN: FY22 ('Statement of results' + 'Net interest margin') & Q3 2026 ('Income statement')

Writes long-format CSVs (preserving exact IFRS reconciling lines instead of plugging):
  - data/ifrs/hsbc_quarterly.csv
  - data/ifrs/stan_quarterly.csv

Sign convention:
  - Expenses (NIE, PCL/ECL, TAX, OTHER_IMPAIRMENT) are stored POSITIVE to match US GAAP.
  - Revenues, ASSOCIATES_JV, PTI, and NET_INC retain natural sign (positive = income/profit).
"""

from __future__ import annotations

import csv
import re
from datetime import datetime
from pathlib import Path

import openpyxl

IFRS_DIR = Path(__file__).resolve().parent.parent / "data" / "ifrs"
RAW_DIR = IFRS_DIR / "raw"

HSBC_PACKS: list[tuple[str, str, str]] = [
    (
        "hsbc_4q2022.xlsx",
        "2023-02-21",
        "https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2022/annual/pdfs/hsbc-holdings-plc/230221-4q-2022-data-pack-excel.xlsx",
    ),
    (
        "hsbc_4q2023.xlsx",
        "2024-02-21",
        "https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2023/annual/pdfs/hsbc-holdings-plc/240221-4q-2023-data-pack-excel.xlsx",
    ),
    (
        "hsbc_4q2024.xlsx",
        "2025-02-19",
        "https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2024/annual/pdfs/hsbc-holdings-plc/250219-4q-2024-data-pack-excel.xlsx",
    ),
    (
        "hsbc_4q2025.xlsx",
        "2026-02-25",
        "https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2025/annual/pdfs/hsbc-holdings-plc/260225-4q-2025-data-pack-excel.xlsx",
    ),
    (
        "hsbc_datapack.xlsx",
        "2026-10-27",
        "https://www.hsbc.com/-/files/hsbc/investors/hsbc-results/2026/3q/pdfs/hsbc-holdings-plc/261027-3q-2026-data-pack-excel-file.xlsx",
    ),
]

STAN_FY22_FILE = "stan_fy2022.xlsx"
STAN_FY22_DATE = "2023-02-16"
STAN_FY22_URL = (
    "https://www.sc.com/en/uploads/sites/66/others/"
    "standard-chartered-plc-full-year-2022-data-pack.xlsx"
)

STAN_Q326_FILE = "stan_datapack.xlsx"
STAN_Q326_DATE = "2026-10-29"
STAN_Q326_URL = (
    "https://www.sc.com/en/uploads/sites/66/others/"
    "standard-chartered-plc-q3-2026-data-pack.xlsx"
)

CSV_COLUMNS = (
    "entity_id",
    "accounting_regime",
    "currency",
    "period_end",
    "fiscal_year",
    "fiscal_quarter",
    "filing_date",
    "metric_id",
    "value_m",
    "source_url",
    "ecl_stage_note",
)

from src.config import INGEST_MAX_PERIOD

MIN_PERIOD = "2022-03-31"
MAX_PERIOD = INGEST_MAX_PERIOD
TOL_M = 1.5


def _parse_any_date(val: object) -> str | None:
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d")
    if isinstance(val, str):
        s = val.strip()
        for fmt in ("%d-%b-%y", "%Y-%m-%d", "%d.%m.%y"):
            try:
                return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        m = re.search(r"(\d{2}\.\d{2}\.\d{2})$", s)
        if m:
            return datetime.strptime(m.group(1), "%d.%m.%y").strftime("%Y-%m-%d")
    return None


def _quarter_end_from_label(label: str) -> tuple[str, int, int] | None:
    m = re.match(r"Q([1-4])'(\d{2})$", label.strip())
    if not m:
        return None
    q = int(m.group(1))
    yr = 2000 + int(m.group(2))
    md = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[q]
    return f"{yr}-{md}", yr, q


def _parse_hsbc_pack(
    xlsx_path: Path, filing_date: str, source_url: str
) -> dict[tuple[str, str], dict[str, object]]:
    """Parse one HSBC Data Pack 'Group income statement' tab (Reported USD $m)."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws = wb["Group income statement"]
    rows = list(ws.iter_rows(min_row=1, max_row=22, values_only=True))
    wb.close()

    header_row = rows[5]
    q_cols: list[tuple[int, str, int, int]] = []
    for c_idx in range(1, len(header_row)):
        p_end = _parse_any_date(header_row[c_idx])
        if p_end:
            dt = datetime.strptime(p_end, "%Y-%m-%d")
            q_cols.append((c_idx, p_end, dt.year, (dt.month - 1) // 3 + 1))
        elif q_cols and header_row[c_idx] is None:
            break

    def _find_row(prefix: str) -> tuple[object, ...]:
        for r in rows:
            lbl = str(r[0] or "").strip().lower()
            if lbl.startswith(prefix.lower()):
                return r
        raise KeyError(f"{xlsx_path.name}: HSBC row not found: {prefix!r}")

    r_nii = _find_row("net interest income")
    r_fee = _find_row("net fee income")
    r_oth = _find_row("other operating income")
    r_rev = _find_row("net operating income before change in expected credit losses")
    r_ecl = _find_row("change in expected credit losses")
    r_nie = _find_row("total operating expenses")
    r_assoc = _find_row("share of profit in associates")
    r_pti = _find_row("profit/(loss) before tax")
    r_tax = _find_row("tax credit/(charge)")
    r_ni = _find_row("profit/(loss) after tax")

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, p_end, fy, fq in q_cols:
        if p_end < MIN_PERIOD or p_end > MAX_PERIOD:
            continue
        nii = float(r_nii[c_idx])
        nir = float(r_fee[c_idx]) + float(r_oth[c_idx])
        net_rev = float(r_rev[c_idx])
        pcl = -float(r_ecl[c_idx])
        nie = -float(r_nie[c_idx])
        assoc = float(r_assoc[c_idx])
        pti = float(r_pti[c_idx])
        tax = -float(r_tax[c_idx])
        net_inc = float(r_ni[c_idx])

        metrics = [
            ("NII", nii, "Reported USD $m (Group income statement R07)"),
            ("NIR", nir, "Net fee income + Other operating income (R08+R09)"),
            ("NET_REV", net_rev, "Net operating income before ECL (R10)"),
            ("NIE", nie, "Total operating expenses; sign flipped positive (R12)"),
            ("PCL", pcl, "IFRS 9 ECL charge; sign flipped so expense > 0 (R11)"),
            ("ASSOCIATES_JV", assoc, "Share of profit in associates and JVs (R13); signed (profit > 0)"),
            ("PTI", pti, "Profit/(loss) before tax (R14)"),
            ("TAX", tax, "Tax charge/(credit); sign flipped so expense > 0 (R15)"),
            ("NET_INC", net_inc, "Profit/(loss) after tax (R16; pre-AT1/NCI)"),
        ]
        for mid, val, note in metrics:
            out[(p_end, mid)] = {
                "entity_id": "HSBC",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": filing_date,
                "metric_id": mid,
                "value_m": round(val, 2),
                "source_url": source_url,
                "ecl_stage_note": note,
            }
    return out


def parse_hsbc() -> list[dict[str, object]]:
    """Merge all HSBC data packs (4Q22-3Q26), keeping latest published filing per period."""
    merged: dict[tuple[str, str], dict[str, object]] = {}
    for fname, fdate, url in HSBC_PACKS:
        merged.update(_parse_hsbc_pack(RAW_DIR / fname, fdate, url))
    return [merged[k] for k in sorted(merged)]


def _parse_stan_fy22(xlsx_path: Path) -> dict[tuple[str, str], dict[str, object]]:
    """Parse STAN FY2022 statutory quarterly results ('Statement of results' + 'Net interest margin')."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws_sr = wb["Statement of results"]
    sr_rows = list(ws_sr.iter_rows(min_row=1, max_row=28, values_only=True))
    ws_nim = wb["Net interest margin"]
    nim_rows = list(ws_nim.iter_rows(min_row=1, max_row=12, values_only=True))
    wb.close()

    # Map statutory NII from 'Net interest margin' R05 by normalized quarter-end
    nim_header = nim_rows[2]
    nii_by_period: dict[str, float] = {}
    for c_idx, lbl in enumerate(nim_header):
        if isinstance(lbl, str):
            m = re.match(r"([1-4])Q'(\d{2})$", lbl.strip())
            if m:
                q, yr = int(m.group(1)), 2000 + int(m.group(2))
                md = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[q]
                nii_by_period[f"{yr}-{md}"] = float(nim_rows[4][c_idx])

    header = sr_rows[2]
    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, lbl in enumerate(header):
        if not isinstance(lbl, str) or not lbl.strip().lower().startswith("3 months ended"):
            continue
        p_end = _parse_any_date(lbl)
        if not p_end or p_end < MIN_PERIOD or p_end > "2022-12-31":
            continue
        if (p_end, "NET_REV") in out:
            raise ValueError(f"Duplicate STAN FY22 standalone quarter column for {p_end}: {lbl!r}")
        dt = datetime.strptime(p_end, "%Y-%m-%d")
        fy, fq = dt.year, (dt.month - 1) // 3 + 1

        # Statutory section rows: R16..R23 (0-indexed 15..22)
        net_rev = float(sr_rows[15][c_idx])
        nii = nii_by_period[p_end]
        nir = round(net_rev - nii, 2)
        nie = -float(sr_rows[16][c_idx])
        pcl = -float(sr_rows[17][c_idx])
        oth_imp = -float(sr_rows[18][c_idx])
        assoc = float(sr_rows[19][c_idx])
        pti = float(sr_rows[20][c_idx])
        tax = -float(sr_rows[21][c_idx])
        net_inc = float(sr_rows[22][c_idx])

        metrics = [
            ("NII", nii, "Statutory net interest income (Net interest margin R05)"),
            ("NIR", nir, "Statutory non-interest income (Operating income R16 - Statutory NII)"),
            ("NET_REV", net_rev, "Statutory operating income (Statement of results R16)"),
            ("NIE", nie, "Statutory operating expenses; sign flipped positive (R17)"),
            ("PCL", pcl, "IFRS 9 credit impairment; sign flipped so expense > 0 (R18)"),
            ("OTHER_IMPAIRMENT", oth_imp, "Other impairment (non-credit); sign flipped positive (R19)"),
            ("ASSOCIATES_JV", assoc, "Profit/(loss) from associates and JVs (R20); signed (profit > 0)"),
            ("PTI", pti, "Statutory profit/(loss) before taxation (R21)"),
            ("TAX", tax, "Taxation; sign flipped so expense > 0 (R22)"),
            ("NET_INC", net_inc, "Profit/(loss) for the period (R23; pre-AT1/NCI)"),
        ]
        for mid, val, note in metrics:
            out[(p_end, mid)] = {
                "entity_id": "STAN",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": STAN_FY22_DATE,
                "metric_id": mid,
                "value_m": round(val, 2),
                "source_url": STAN_FY22_URL,
                "ecl_stage_note": note,
            }
    return out


def _parse_stan_q326(xlsx_path: Path) -> dict[tuple[str, str], dict[str, object]]:
    """Parse STAN Q3 2026 Data Pack 'Income statement' (Q1'23-Q3'26, USD $m)."""
    wb = openpyxl.load_workbook(xlsx_path, data_only=True, read_only=True)
    ws = wb["Income statement"]
    rows = list(ws.iter_rows(min_row=1, max_row=22, values_only=True))
    wb.close()

    header_row = rows[2]
    q_cols: list[tuple[int, str, int, int]] = []
    for c_idx, val in enumerate(header_row):
        if isinstance(val, str):
            parsed = _quarter_end_from_label(val)
            if parsed:
                p_end, fy, fq = parsed
                q_cols.append((c_idx, p_end, fy, fq))

    def _find_row(prefix: str) -> tuple[object, ...]:
        for r in rows:
            lbl = str(r[1] or r[0] or "").strip().lower()
            if lbl.startswith(prefix.lower()):
                return r
        raise KeyError(f"STAN row not found: {prefix!r}")

    r_nii = _find_row("adjusted net interest income")
    r_nir = _find_row("adjusted non-interest income")
    r_rev = _find_row("operating income")
    r_nie = _find_row("operating expenses")
    r_ecl = _find_row("credit impairment")
    r_oth_imp = _find_row("other impairment")
    r_assoc = _find_row("profit/(loss) from associates")
    r_pti = _find_row("profit/(loss) before taxation")
    r_tax = _find_row("taxation")
    r_ni = _find_row("profit/(loss) for the period")

    out: dict[tuple[str, str], dict[str, object]] = {}
    for c_idx, p_end, fy, fq in q_cols:
        nii = float(r_nii[c_idx])
        nir = float(r_nir[c_idx])
        net_rev = float(r_rev[c_idx])
        nie = -float(r_nie[c_idx])
        pcl = -float(r_ecl[c_idx])
        oth_imp = -float(r_oth_imp[c_idx])
        assoc = float(r_assoc[c_idx])
        pti = float(r_pti[c_idx])
        tax = -float(r_tax[c_idx])
        net_inc = float(r_ni[c_idx])

        metrics = [
            ("NII", nii, "Adjusted net interest income (Income statement R05)"),
            ("NIR", nir, "Adjusted non-interest income incl. notables (R06)"),
            ("NET_REV", net_rev, "Operating income (R07)"),
            ("NIE", nie, "Operating expenses; sign flipped positive (R08)"),
            ("PCL", pcl, "IFRS 9 credit impairment charge; sign flipped so expense > 0 (R10)"),
            ("OTHER_IMPAIRMENT", oth_imp, "Other impairment (non-credit); sign flipped positive (R11)"),
            ("ASSOCIATES_JV", assoc, "Profit/(loss) from associates and JVs (R12); signed (profit > 0)"),
            ("PTI", pti, "Profit/(loss) before taxation (R13)"),
            ("TAX", tax, "Taxation; sign flipped so expense > 0 (R14)"),
            ("NET_INC", net_inc, "Profit/(loss) for the period (R15; pre-AT1/NCI)"),
        ]
        for mid, val, note in metrics:
            out[(p_end, mid)] = {
                "entity_id": "STAN",
                "accounting_regime": "IFRS_9",
                "currency": "USD",
                "period_end": p_end,
                "fiscal_year": fy,
                "fiscal_quarter": fq,
                "filing_date": STAN_Q326_DATE,
                "metric_id": mid,
                "value_m": round(val, 2),
                "source_url": STAN_Q326_URL,
                "ecl_stage_note": note,
            }
    return out


def parse_stan() -> list[dict[str, object]]:
    """Merge STAN FY2022 (Q1'22-Q4'22) + Q3 2026 (Q1'23-Q3'26) packs."""
    merged: dict[tuple[str, str], dict[str, object]] = {}
    merged.update(_parse_stan_fy22(RAW_DIR / STAN_FY22_FILE))
    merged.update(_parse_stan_q326(RAW_DIR / STAN_Q326_FILE))
    return [merged[k] for k in sorted(merged)]


def _write_csv(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)


def _audit_ties(entity_id: str, rows: list[dict[str, object]]) -> None:
    by_p: dict[str, dict[str, float]] = {}
    for r in rows:
        by_p.setdefault(str(r["period_end"]), {})[str(r["metric_id"])] = float(r["value_m"])
    periods = sorted(by_p)
    print(f"\n=== [{entity_id}] {len(periods)} quarters ({periods[0]} .. {periods[-1]}) ===")

    w_rev = max((abs((m["NII"] + m["NIR"]) - m["NET_REV"]), p) for p, m in by_p.items())
    w_pti_bridge = max(
        (
            abs(
                (
                    m["NET_REV"]
                    - m["NIE"]
                    - m["PCL"]
                    - m.get("OTHER_IMPAIRMENT", 0.0)
                    + m.get("ASSOCIATES_JV", 0.0)
                )
                - m["PTI"]
            ),
            p,
        )
        for p, m in by_p.items()
    )
    w_ni = max((abs((m["PTI"] - m["TAX"]) - m["NET_INC"]), p) for p, m in by_p.items())

    print(f"  REV_DIFF        : max |diff| = ${w_rev[0]:.2f}M (at {w_rev[1]}) -> {'PASS' if w_rev[0] <= TOL_M else 'FAIL'}")
    print(f"  PTI_DIFF_BRIDGED: max |diff| = ${w_pti_bridge[0]:.2f}M (at {w_pti_bridge[1]}) -> {'PASS' if w_pti_bridge[0] <= TOL_M else 'FAIL'}")
    print(f"  NI_DIFF         : max |diff| = ${w_ni[0]:.2f}M (at {w_ni[1]}) -> {'PASS' if w_ni[0] <= TOL_M else 'FAIL'}")


def main() -> None:
    hsbc_rows = parse_hsbc()
    stan_rows = parse_stan()
    _write_csv(IFRS_DIR / "hsbc_quarterly.csv", hsbc_rows)
    _write_csv(IFRS_DIR / "stan_quarterly.csv", stan_rows)
    print(f"Wrote {len(hsbc_rows)} rows to data/ifrs/hsbc_quarterly.csv")
    print(f"Wrote {len(stan_rows)} rows to data/ifrs/stan_quarterly.csv")
    _audit_ties("HSBC", hsbc_rows)
    _audit_ties("STAN", stan_rows)


if __name__ == "__main__":
    main()
