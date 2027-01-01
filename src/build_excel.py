"""Build institutional, fully live-formula FP&A Excel workbook from DuckDB."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from datetime import date
from pathlib import Path

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD
from src.db import DB_PATH, get_connection
from src.model_engine import ENTITIES, SCENARIOS, _load_pit_core_actuals

OUTPUT_DIR = Path(__file__).resolve().parent.parent / "output"
OUTPUT_XLSX = OUTPUT_DIR / "JPM_FY25_FY26_FPA_Model.xlsx"

ENTITY_NAMES: dict[str, str] = {
    "JPM": "JPMorgan Chase & Co.",
    "BAC": "Bank of America Corporation",
    "C": "Citigroup Inc.",
    "WFC": "Wells Fargo & Company",
    "GS": "The Goldman Sachs Group, Inc.",
    "MS": "Morgan Stanley",
}
ENTITY_SHORT: dict[str, str] = {
    "JPM": "JPMorgan Chase",
    "BAC": "Bank of America",
    "C": "Citigroup",
    "WFC": "Wells Fargo",
    "GS": "Goldman Sachs",
    "MS": "Morgan Stanley",
}
ENTITY_SIG_LABELS: dict[str, dict[str, str]] = {
    "JPM": {
        "SIG_NIR": "Significant Items in NIR (Visa / First Republic)",
        "SIG_NIE": "Significant Items in NIE (FDIC / Foundation)",
        "SIG_PCL": "Significant Items in PCL (Apple Card Reserve)",
    },
    "BAC": {
        "SIG_NIR": "Significant Items in NIR (Disclosed One-Offs)",
        "SIG_NIE": "Significant Items in NIE (FDIC Special Assessment)",
        "SIG_PCL": "Significant Items in PCL (Disclosed One-Offs)",
    },
    "C": {
        "SIG_NIR": "Significant Items in NIR (Disclosed One-Offs)",
        "SIG_NIE": "Significant Items in NIE (FDIC Special Assessment)",
        "SIG_PCL": "Significant Items in PCL (Disclosed One-Offs)",
    },
    "WFC": {
        "SIG_NIR": "Significant Items in NIR (Disclosed One-Offs)",
        "SIG_NIE": "Significant Items in NIE (FDIC Special Assessment)",
        "SIG_PCL": "Significant Items in PCL (Disclosed One-Offs)",
    },
    "GS": {
        "SIG_NIR": "Significant Items in NIR (Apple Card Transition)",
        "SIG_NIE": "Significant Items in NIE (GreenSky / FDIC)",
        "SIG_PCL": "Significant Items in PCL (Apple Card Reserve Release)",
    },
    "MS": {
        "SIG_NIR": "Significant Items in NIR (Disclosed One-Offs)",
        "SIG_NIE": "Significant Items in NIE (FDIC / Legal Charge)",
        "SIG_PCL": "Significant Items in PCL (Disclosed One-Offs)",
    },
}
ENTITY_MIN_NI_FLOOR: dict[str, int] = {
    "JPM": 1000,
    "BAC": 1000,
    "C": 100,
    "WFC": 1000,
    "GS": 100,
    "MS": 100,
}


def workbook_path_for(entity_id: str) -> Path:
    """Return canonical output workbook path for an entity."""
    return OUTPUT_DIR / f"{entity_id}_FY25_FY26_FPA_Model.xlsx"

# Institutional FP&A styles
FONT_NAME = "Calibri"
FONT_INPUT = Font(name=FONT_NAME, size=10, color="0000FF")
FONT_FORMULA = Font(name=FONT_NAME, size=10, color="000000")
FONT_LINK = Font(name=FONT_NAME, size=10, color="008000")
FONT_FORMULA_BOLD = Font(name=FONT_NAME, size=10, bold=True, color="000000")
FONT_LINK_BOLD = Font(name=FONT_NAME, size=10, bold=True, color="008000")
FONT_HEADER = Font(name=FONT_NAME, size=10, bold=True, color="FFFFFF")
FONT_TITLE = Font(name=FONT_NAME, size=14, bold=True, color="1F2937")
FONT_SUBTITLE = Font(name=FONT_NAME, size=10, italic=True, color="4B5563")
FONT_SECTION = Font(name=FONT_NAME, size=11, bold=True, color="1F2937")

FILL_HEADER = PatternFill("solid", fgColor="1F2937")
FILL_SUBHEADER = PatternFill("solid", fgColor="334155")
FILL_TOTAL = PatternFill("solid", fgColor="F1F5F9")
FILL_INPUT_BOX = PatternFill("solid", fgColor="EFF6FF")
FILL_PASS = PatternFill("solid", fgColor="DCFCE7")

THIN_GRAY = Side(style="thin", color="CBD5E1")
DOUBLE_NAVY = Side(style="double", color="1F2937")
BORDER_DATA = Border(bottom=THIN_GRAY)
BORDER_TOTAL = Border(top=THIN_GRAY, bottom=DOUBLE_NAVY)

FMT_CCY = '#,##0.0;(#,##0.0);"-"'
FMT_PCT = "0.0%"
FMT_DEC = "0.000"


def _style_header_row(ws, row: int, start_col: int, end_col: int, fill=FILL_HEADER) -> None:
    """Apply dark slate header styling across a row range."""
    for c in range(start_col, end_col + 1):
        cell = ws.cell(row=row, column=c)
        cell.font = FONT_HEADER
        cell.fill = fill
        cell.alignment = Alignment(
            horizontal="left" if c == start_col else "right", vertical="center"
        )


def _auto_fit_columns(ws, min_width: int = 11, max_width: int = 40) -> None:
    """Auto-fit column widths with padding."""
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = cell.value
            if val is None:
                continue
            s = str(val)
            max_len = max(max_len, 12 if s.startswith("=") else len(s))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, min_width), max_width)


def _load_workbook_inputs(db_path: Path | str = DB_PATH, entity_id: str = "JPM") -> dict:
    """Query historical actuals, significant items, and ALFRED macro series for an entity."""
    with get_connection(db_path) as con:
        hist_df = con.execute(
            f"""
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ?
              AND segment = 'CONSOLIDATED'
              AND filing_date <= DATE '{CURRENT_CUTOFF_DATE}'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1
            ORDER BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

        hist24_df = con.execute(
            """
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ?
              AND segment = 'CONSOLIDATED'
              AND filing_date <= DATE '2024-12-31'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1
            ORDER BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

        sig_df = con.execute(
            f"""
            SELECT period_end, metric_id, SUM(amount_usd_m) AS sig_m
            FROM significant_items
            WHERE entity_id = ? AND filing_date <= DATE '{CURRENT_CUTOFF_DATE}'
            GROUP BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

        sig24_df = con.execute(
            """
            SELECT period_end, metric_id, SUM(amount_usd_m) AS sig_m
            FROM significant_items
            WHERE entity_id = ? AND filing_date <= DATE '2024-12-31'
            GROUP BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

        macro_q24 = con.execute(
            """
            WITH latest_v AS (
                SELECT series_id, obs_date, value
                FROM raw_fred_macro
                WHERE release_date <= DATE '2024-12-31'
                  AND obs_date <= DATE '2024-12-31'
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY series_id, obs_date ORDER BY release_date DESC
                ) = 1
            )
            SELECT
                DATE_TRUNC('quarter', obs_date) AS qtr,
                AVG(CASE WHEN series_id = 'DFF' THEN value END) AS dff,
                AVG(CASE WHEN series_id = 'UNRATE' THEN value END) AS unrate
            FROM latest_v
            GROUP BY 1
            ORDER BY 1;
            """
        ).df()

        macro_q26 = con.execute(
            f"""
            WITH latest_v AS (
                SELECT series_id, obs_date, value
                FROM raw_fred_macro
                WHERE release_date <= DATE '{CURRENT_CUTOFF_DATE}'
                  AND obs_date <= DATE '{CURRENT_MAX_PERIOD}'
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY series_id, obs_date ORDER BY release_date DESC
                ) = 1
            )
            SELECT
                DATE_TRUNC('quarter', obs_date) AS qtr,
                AVG(CASE WHEN series_id = 'DFF' THEN value END) AS dff,
                AVG(CASE WHEN series_id = 'UNRATE' THEN value END) AS unrate
            FROM latest_v
            GROUP BY 1
            ORDER BY 1;
            """
        ).df()

        naive_fy25 = con.execute(
            """
            SELECT metric_id, SUM(benchmark_usd_m) AS naive_m
            FROM model_benchmarks
            WHERE run_id = 'FY25_PSEUDO_OOS'
              AND entity_id = ?
              AND benchmark_name = 'TRAILING_4Q_NAIVE'
            GROUP BY metric_id;
            """,
            [entity_id],
        ).df()

    hist_piv = (
        hist_df.pivot(
            index=["period_end", "fiscal_year", "fiscal_quarter"],
            columns="metric_id",
            values="value_usd_m",
        )
        .reset_index()
        .sort_values("period_end")
        .reset_index(drop=True)
    )

    hist24_piv = (
        hist24_df.pivot(
            index=["period_end", "fiscal_year", "fiscal_quarter"],
            columns="metric_id",
            values="value_usd_m",
        )
        .reset_index()
        .sort_values("period_end")
        .reset_index(drop=True)
    )

    sig_map: dict[tuple[str, str], float] = {}
    for row in sig_df.itertuples(index=False):
        sig_map[(str(row.period_end)[:10], row.metric_id)] = float(row.sig_m)

    sig24_map: dict[tuple[str, str], float] = {}
    for row in sig24_df.itertuples(index=False):
        sig24_map[(str(row.period_end)[:10], row.metric_id)] = float(row.sig_m)

    def _median_pos_pcl(cutoff: str) -> float:
        act = _load_pit_core_actuals(cutoff, db_path, entity_id=entity_id)
        pos = act.loc[act["PCL"] > 0, "PCL"]
        return float(pos.median()) if not pos.empty else 0.0

    return {
        "entity_id": entity_id,
        "hist": hist_piv,
        "hist24": hist24_piv,
        "sig_map": sig_map,
        "sig24_map": sig24_map,
        "macro_q24": macro_q24,
        "macro_q26": macro_q26,
        "naive_fy25": dict(zip(naive_fy25["metric_id"], naive_fy25["naive_m"])),
        "median_pos_pcl_25": _median_pos_pcl("2024-12-31"),
        "median_pos_pcl_26": _median_pos_pcl(CURRENT_CUTOFF_DATE),
    }


def _build_historical_tab(
    wb: openpyxl.Workbook,
    hist,
    hist24,
    sig_map: dict[tuple[str, str], float],
    sig24_map: dict[tuple[str, str], float],
    macro_q24,
    macro_q26,
    entity_id: str = "JPM",
) -> dict[str, str]:
    """Build 02_Historical_Actuals with Reported, Significant Items, Core P&L, and Macro."""
    ws = wb.create_sheet("02_Historical_Actuals")
    ws.freeze_panes = "C5"

    ws["A1"] = f"{ENTITY_NAMES[entity_id]} — Consolidated Historical Actuals, Significant Items & Core P&L ($M)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Blue = Reported SEC / ALFRED Input, Black = Formula. Core P&L strips disclosed one-offs."
    ws["A2"].font = FONT_SUBTITLE

    ws["A4"] = "Metric ID"
    ws["B4"] = "Line Item"

    quarters = list(hist.itertuples(index=False))
    annual_groups = [
        ("FY22", [i for i, q in enumerate(quarters) if q.fiscal_year == 2022]),
        ("FY23", [i for i, q in enumerate(quarters) if q.fiscal_year == 2023]),
        ("FY24", [i for i, q in enumerate(quarters) if q.fiscal_year == 2024]),
        ("FY25", [i for i, q in enumerate(quarters) if q.fiscal_year == 2025]),
        ("9M FY26", [i for i, q in enumerate(quarters) if q.fiscal_year == 2026]),
    ]

    col_map: dict[str, str] = {}
    col_idx = 3
    q_col_letters: list[str] = []
    for q in quarters:
        cl = get_column_letter(col_idx)
        ws.cell(row=4, column=col_idx, value=f"Q{q.fiscal_quarter} '{str(q.fiscal_year)[2:]}")
        col_map[str(q.period_end)[:10]] = cl
        q_col_letters.append(cl)
        col_idx += 1

    for ann_label, _idxs in annual_groups:
        cl = get_column_letter(col_idx)
        ws.cell(row=4, column=col_idx, value=ann_label)
        col_map[ann_label] = cl
        col_idx += 1

    _style_header_row(ws, 4, 1, col_idx - 1)

    row_specs = [
        # Reported GAAP
        ("NII", "Net Interest Income (Reported)", "input", FMT_CCY),
        ("NIR", "Noninterest Revenue (Reported)", "input", FMT_CCY),
        ("NET_REV", "Net Revenue (Derived)", "formula", FMT_CCY),
        ("NIE_COMP", "Compensation & Benefits (Reported)", "input", FMT_CCY),
        ("NIE_OTHER", "Other Noninterest Expense (Derived)", "formula", FMT_CCY),
        ("NIE", "Total Noninterest Expense (Reported)", "input", FMT_CCY),
        ("PPNR", "PPNR (Reported)", "formula", FMT_CCY),
        ("PCL", "Provision for Credit Losses (Reported)", "input", FMT_CCY),
        ("PTI", "Pre-Tax Income (Derived)", "formula", FMT_CCY),
        ("TAX", "Income Tax Expense (Reported)", "input", FMT_CCY),
        ("NET_INC", "Net Income (Derived)", "formula", FMT_CCY),
        ("EFF_RATIO", "Efficiency Ratio (Reported)", "formula", FMT_PCT),
        ("REP_NET_REV", "SEC Reported Net Revenue", "input", FMT_CCY),
        ("REP_PTI", "SEC Reported Pre-Tax Income", "input", FMT_CCY),
        ("REP_NET_INC", "SEC Reported Net Income", "input", FMT_CCY),
        # Significant / One-Off Items (Blue inputs)
        ("SIG_NIR", ENTITY_SIG_LABELS[entity_id]["SIG_NIR"], "sig_NIR", FMT_CCY),
        ("SIG_NIE", ENTITY_SIG_LABELS[entity_id]["SIG_NIE"], "sig_NIE", FMT_CCY),
        ("SIG_PCL", ENTITY_SIG_LABELS[entity_id]["SIG_PCL"], "sig_PCL", FMT_CCY),
        # Core P&L (Live Black Formulas)
        ("CORE_NII", "Core Net Interest Income", "core_eq_NII", FMT_CCY),
        ("CORE_NIR", "Core Noninterest Revenue", "core_sub_NIR_SIG_NIR", FMT_CCY),
        ("CORE_NET_REV", "Core Net Revenue", "core_rev", FMT_CCY),
        ("CORE_NIE_COMP", "Core Compensation & Benefits", "core_eq_NIE_COMP", FMT_CCY),
        ("CORE_NIE_OTHER", "Core Other Noninterest Expense", "core_nie_oth", FMT_CCY),
        ("CORE_NIE", "Core Noninterest Expense", "core_sub_NIE_SIG_NIE", FMT_CCY),
        ("CORE_PPNR", "Core PPNR", "core_ppnr", FMT_CCY),
        ("CORE_PCL", "Core Provision for Credit Losses", "core_sub_PCL_SIG_PCL", FMT_CCY),
        ("CORE_PTI", "Core Pre-Tax Income", "core_pti", FMT_CCY),
        ("CORE_TAX", "Core Tax Expense", "core_tax", FMT_CCY),
        ("CORE_NET_INC", "Core Net Income", "core_ni", FMT_CCY),
        # ALFRED Macro Quarterly Anchors (Blue inputs, vintage-isolated)
        ("MAC_DFF_V24", "ALFRED DFF (2024-12-31 Vintage, %)", "macro24_dff", FMT_DEC),
        ("MAC_UNRATE_V24", "ALFRED UNRATE (2024-12-31 Vintage, %)", "macro24_unrate", FMT_DEC),
        ("MAC_DFF", f"ALFRED DFF ({CURRENT_CUTOFF_DATE} Vintage, %)", "macro26_dff", FMT_DEC),
        ("MAC_UNRATE", f"ALFRED UNRATE ({CURRENT_CUTOFF_DATE} Vintage, %)", "macro26_unrate", FMT_DEC),
        # PiT-isolated 2024-12-31 Core P&L (prevents post-2024 restatement leakage into FY25_PSEUDO_OOS)
        ("CORE_NII_V24", "Core NII (2024-12-31 PiT)", "v24_NII", FMT_CCY),
        ("CORE_NIR_V24", "Core NIR (2024-12-31 PiT)", "v24_NIR", FMT_CCY),
        ("CORE_NET_REV_V24", "Core Net Rev (2024-12-31 PiT)", "v24_rev", FMT_CCY),
        ("CORE_NIE_COMP_V24", "Core Comp (2024-12-31 PiT)", "v24_NIE_COMP", FMT_CCY),
        ("CORE_NIE_OTHER_V24", "Core Other NIE (2024-12-31 PiT)", "v24_nie_oth", FMT_CCY),
        ("CORE_NIE_V24", "Core NIE (2024-12-31 PiT)", "v24_NIE", FMT_CCY),
        ("CORE_PPNR_V24", "Core PPNR (2024-12-31 PiT)", "v24_ppnr", FMT_CCY),
        ("CORE_PCL_V24", "Core PCL (2024-12-31 PiT)", "v24_PCL", FMT_CCY),
        ("CORE_PTI_V24", "Core PTI (2024-12-31 PiT)", "v24_pti", FMT_CCY),
        ("CORE_TAX_V24", "Core Tax (2024-12-31 PiT)", "v24_tax", FMT_CCY),
        ("CORE_NET_INC_V24", "Core Net Income (2024-12-31 PiT)", "v24_ni", FMT_CCY),
        ("REP_PTI_V24", "Reported PTI (2024-12-31 PiT)", "v24_rep_pti", FMT_CCY),
        ("REP_TAX_V24", "Reported Tax (2024-12-31 PiT)", "v24_rep_tax", FMT_CCY),
    ]

    metric_row: dict[str, int] = {
        mid: 5 + offset for offset, (mid, *_rest) in enumerate(row_specs)
    }

    hist24_by_p = {str(r.period_end)[:10]: r for r in hist24.itertuples(index=False)}
    macro24_by_qtr = {str(r.qtr)[:7]: r for r in macro_q24.itertuples(index=False)}
    macro26_by_qtr = {str(r.qtr)[:7]: r for r in macro_q26.itertuples(index=False)}

    for mid, label, kind, num_fmt in row_specs:
        r = metric_row[mid]
        bold = mid in ("NET_REV", "NIE", "PPNR", "PTI", "NET_INC", "CORE_NET_REV", "CORE_PPNR", "CORE_NET_INC")
        ws.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

        for q_i, q in enumerate(quarters):
            c = 3 + q_i
            cl = get_column_letter(c)
            p_str = str(q.period_end)[:10]
            q_ym = f"{q.fiscal_year}-{(q.fiscal_quarter - 1) * 3 + 1:02d}"
            cell = ws.cell(row=r, column=c)

            if kind == "input":
                src = {"REP_NET_REV": "NET_REV", "REP_PTI": "PTI", "REP_NET_INC": "NET_INC"}.get(mid, mid)
                cell.value = float(getattr(q, src))
                cell.font = FONT_INPUT
            elif kind.startswith("sig_"):
                sig_m = kind.split("_", 1)[1]
                cell.value = sig_map.get((p_str, sig_m), 0.0)
                cell.font = FONT_INPUT
            elif kind.startswith("macro24_"):
                m_attr = kind.split("_", 1)[1]
                m_row = macro24_by_qtr.get(q_ym)
                cell.value = float(getattr(m_row, m_attr)) if m_row is not None else 0.0
                cell.font = FONT_INPUT
            elif kind.startswith("macro26_"):
                m_attr = kind.split("_", 1)[1]
                m_row = macro26_by_qtr.get(q_ym)
                cell.value = float(getattr(m_row, m_attr)) if m_row is not None else 0.0
                cell.font = FONT_INPUT
            elif kind == "formula":
                exprs = {
                    "NET_REV": f"={cl}{metric_row['NII']}+{cl}{metric_row['NIR']}",
                    "NIE_OTHER": f"={cl}{metric_row['NIE']}-{cl}{metric_row['NIE_COMP']}",
                    "PPNR": f"={cl}{metric_row['NET_REV']}-{cl}{metric_row['NIE']}",
                    "PTI": f"={cl}{metric_row['PPNR']}-{cl}{metric_row['PCL']}",
                    "NET_INC": f"={cl}{metric_row['PTI']}-{cl}{metric_row['TAX']}",
                    "EFF_RATIO": f"={cl}{metric_row['NIE']}/{cl}{metric_row['NET_REV']}",
                }
                cell.value = exprs[mid]
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
            elif kind.startswith("core_eq_"):
                src_m = kind.replace("core_eq_", "")
                cell.value = f"={cl}{metric_row[src_m]}"
                cell.font = FONT_FORMULA
            elif kind.startswith("core_sub_"):
                _, _, base_m, sig_id = kind.split("_", 3)
                cell.value = f"={cl}{metric_row[base_m]}-{cl}{metric_row[sig_id]}"
                cell.font = FONT_FORMULA
            elif kind.startswith("v24_"):
                h24 = hist24_by_p.get(p_str)
                if h24 is None:
                    cell.value = None
                elif kind in ("v24_NII", "v24_NIE_COMP"):
                    cell.value = float(getattr(h24, kind[4:]))
                    cell.font = FONT_INPUT
                elif kind == "v24_rep_pti":
                    cell.value = float(h24.PTI)
                    cell.font = FONT_INPUT
                elif kind == "v24_rep_tax":
                    cell.value = float(h24.TAX)
                    cell.font = FONT_INPUT
                elif kind in ("v24_NIR", "v24_NIE", "v24_PCL"):
                    m_name = kind[4:]
                    cell.value = float(getattr(h24, m_name)) - sig24_map.get((p_str, m_name), 0.0)
                    cell.font = FONT_INPUT
                elif kind == "v24_rev":
                    cell.value = f"={cl}{metric_row['CORE_NII_V24']}+{cl}{metric_row['CORE_NIR_V24']}"
                    cell.font = FONT_FORMULA
                elif kind == "v24_nie_oth":
                    cell.value = f"={cl}{metric_row['CORE_NIE_V24']}-{cl}{metric_row['CORE_NIE_COMP_V24']}"
                    cell.font = FONT_FORMULA
                elif kind == "v24_ppnr":
                    cell.value = f"={cl}{metric_row['CORE_NET_REV_V24']}-{cl}{metric_row['CORE_NIE_V24']}"
                    cell.font = FONT_FORMULA
                elif kind == "v24_pti":
                    cell.value = f"={cl}{metric_row['CORE_PPNR_V24']}-{cl}{metric_row['CORE_PCL_V24']}"
                    cell.font = FONT_FORMULA
                elif kind == "v24_tax":
                    cell.value = f"={cl}{metric_row['REP_TAX_V24']}-({cl}{metric_row['REP_PTI_V24']}-{cl}{metric_row['CORE_PTI_V24']})*0.21"
                    cell.font = FONT_FORMULA
                elif kind == "v24_ni":
                    cell.value = f"={cl}{metric_row['CORE_PTI_V24']}-{cl}{metric_row['CORE_TAX_V24']}"
                    cell.font = FONT_FORMULA
            else:
                core_exprs = {
                    "core_rev": f"={cl}{metric_row['CORE_NII']}+{cl}{metric_row['CORE_NIR']}",
                    "core_nie_oth": f"={cl}{metric_row['CORE_NIE']}-{cl}{metric_row['CORE_NIE_COMP']}",
                    "core_ppnr": f"={cl}{metric_row['CORE_NET_REV']}-{cl}{metric_row['CORE_NIE']}",
                    "core_pti": f"={cl}{metric_row['CORE_PPNR']}-{cl}{metric_row['CORE_PCL']}",
                    "core_tax": f"={cl}{metric_row['TAX']}-({cl}{metric_row['PTI']}-{cl}{metric_row['CORE_PTI']})*0.21",
                    "core_ni": f"={cl}{metric_row['CORE_PTI']}-{cl}{metric_row['CORE_TAX']}",
                }
                cell.value = core_exprs[kind]
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

            cell.number_format = num_fmt
            cell.border = BORDER_TOTAL if bold else BORDER_DATA

        for a_i, (ann_label, idxs) in enumerate(annual_groups):
            c = 3 + len(quarters) + a_i
            cl = get_column_letter(c)
            c1, c2 = q_col_letters[idxs[0]], q_col_letters[idxs[-1]]
            cell = ws.cell(row=r, column=c)
            if mid == "EFF_RATIO":
                cell.value = f"={cl}{metric_row['NIE']}/{cl}{metric_row['NET_REV']}"
            elif kind.startswith("macro24_") or kind.startswith("macro26_"):
                cell.value = f"=AVERAGE({c1}{r}:{c2}{r})"
            elif kind.startswith("v24_"):
                if ann_label in ("FY22", "FY23"):
                    cell.value = f"=SUM({c1}{r}:{c2}{r})"
                else:
                    cell.value = None
            else:
                cell.value = f"=SUM({c1}{r}:{c2}{r})"
            cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
            cell.number_format = num_fmt
            cell.fill = FILL_TOTAL
            cell.border = BORDER_TOTAL if bold else BORDER_DATA

    _auto_fit_columns(ws)
    return {**col_map, **{f"ROW_{k}": str(v) for k, v in metric_row.items()}}


def _build_drivers_tab(
    wb: openpyxl.Workbook,
    hist_map: dict[str, str],
    naive_fy25: dict[str, float],
    median_pos_pcl_25: float = 0.0,
    median_pos_pcl_26: float = 0.0,
) -> dict[str, str]:
    """Build 03_Drivers_Assumptions with live formula anchors linking to 02_Historical_Actuals."""
    ws = wb.create_sheet("03_Drivers_Assumptions")
    ws.freeze_panes = "A4"

    ws["A1"] = "Model Drivers, Scenario Switch & Live PiT Calibration Anchors"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Blue = Editable Scenario Parameters, Green = Live Cross-Sheet Links to 02_Historical_Actuals."
    ws["A2"].font = FONT_SUBTITLE

    ws["B4"] = "Active Scenario Selector"
    ws["B4"].font = FONT_SECTION
    ws["C4"] = "BASE"
    ws["C4"].font = FONT_INPUT
    ws["C4"].fill = FILL_INPUT_BOX
    ws["C4"].alignment = Alignment(horizontal="center")
    ws["D4"] = "Valid options: BASE, BULL, BEAR"
    ws["D4"].font = FONT_SUBTITLE

    for idx, h in enumerate(["Parameter", "BASE", "BULL", "BEAR", "Active (Formula)", "Notes"], start=1):
        ws.cell(row=6, column=idx, value=h)
    _style_header_row(ws, 6, 1, 6)

    param_rows = [
        ("Deposit Beta (Pass-Through)", "deposit_beta", FMT_DEC, "BEAR=0.25 sticky floor amplifies rate-cut drag"),
        ("NII Rate Sensitivity / 100 bps", "nii_rate_sens_per_pp", FMT_DEC, "NII sensitivity per 1.00 pp unhedged rate move"),
        ("Scenario Rate Shift (pp)", "rate_shift_pp", FMT_DEC, "Incremental Fed Funds shock vs. PiT anchor"),
        ("NIR Growth Factor", "nir_growth", FMT_DEC, "Macro/activity multiplier on seasonal Core NIR"),
        ("Wage Inflation Factor", "wage_inflation", FMT_DEC, "Base compensation inflation multiplier"),
        ("Other Expense Inflation Factor", "other_exp_inflation", FMT_DEC, "Core non-comp expense inflation"),
        ("Unemployment Shift (pp)", "unrate_shift_pp", FMT_DEC, "Scenario unemployment delta added to ALFRED trend"),
    ]

    refs: dict[str, str] = {"ACTIVE_SCEN": "03_Drivers_Assumptions!$C$4"}
    for i, (label, attr, fmt, note) in enumerate(param_rows):
        r = 7 + i
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA
        for col_i, scen_name in enumerate(("BASE", "BULL", "BEAR"), start=2):
            c = ws.cell(row=r, column=col_i, value=float(getattr(SCENARIOS[scen_name], attr)))
            c.font = FONT_INPUT
            c.number_format = fmt
            refs[f"{attr}_{scen_name}"] = f"03_Drivers_Assumptions!${get_column_letter(col_i)}${r}"
        act_cell = ws.cell(row=r, column=5, value=f"=INDEX(B{r}:D{r},1,MATCH($C$4,$B$6:$D$6,0))")
        act_cell.font = FONT_FORMULA_BOLD
        act_cell.number_format = fmt
        act_cell.fill = FILL_TOTAL
        ws.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[f"{attr}_ACTIVE"] = f"03_Drivers_Assumptions!$E${r}"

    constants = [
        ("PCL Unrate Multiplier", 0.35, FMT_DEC, "PCL sensitivity per 1.00 pp UNRATE shift", "PCL_MULT"),
        ("PCL Multiplier Floor", 0.75, FMT_DEC, "Minimum credit provision stress floor", "PCL_FLOOR"),
        ("Comp Blend Weight (Revenue-Linked)", 0.50, FMT_PCT, "50% revenue-linked comp / 50% wage-inflated base", "COMP_BLEND"),
        ("Effective Tax Rate Floor", 0.18, FMT_PCT, "Minimum effective tax rate", "TAX_FLOOR"),
        ("Effective Tax Rate Cap", 0.25, FMT_PCT, "Maximum effective tax rate", "TAX_CAP"),
        ("Negative-PCL BEAR Stress Rate", 0.02, FMT_PCT, "BEAR PCL % of Net Rev when trailing PCL <= 0", "NEG_PCL_RATE"),
    ]
    for i, (label, val, fmt, note, key) in enumerate(constants):
        r = 15 + i
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA
        c = ws.cell(row=r, column=2, value=val)
        c.font = FONT_INPUT
        c.number_format = fmt
        ws.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[key] = f"03_Drivers_Assumptions!$B${r}"

    # Live PiT Calibration Anchors (rows 22..38) — ALL FORMULAS linking to 02_Historical_Actuals!
    ws["A22"] = "Live Point-in-Time Core Calibration Anchors (Formulas Linking to 02_Historical_Actuals)"
    ws["A22"].font = FONT_SECTION
    for idx, h in enumerate(["Anchor / Metric", "FY25_PSEUDO_OOS", "FY26_9P3_ROLLING", "Notes"], start=1):
        ws.cell(row=23, column=idx, value=h)
    _style_header_row(ws, 23, 1, 4, fill=FILL_SUBHEADER)

    # Quarter column ranges on 02_Historical_Actuals:
    # FY25 cutoff (2024-12-31): trailing 4Q = Q4'23..Q3'24 (2023-12-31 .. 2024-09-30); history = Q1'22..Q3'24
    # FY26 cutoff (2026-11-06): trailing 4Q = Q4'25..Q3'26 (2025-12-31 .. 2026-09-30); history = Q1'22..Q3'26
    c25_t1, c25_t4 = hist_map["2023-12-31"], hist_map["2024-09-30"]
    c26_t1, c26_t4 = hist_map["2025-12-31"], hist_map["2026-09-30"]
    h25_1, h25_n = hist_map["2022-03-31"], hist_map["2024-09-30"]
    h26_1, h26_n = hist_map["2022-03-31"], hist_map["2026-09-30"]

    def _r(m: str) -> str:
        return hist_map[f"ROW_{m}"]

    def _q_avg(m: str, cols: list[str]) -> str:
        parts = [f"'02_Historical_Actuals'!{c}{_r(m)}" for c in cols]
        return f"AVERAGE({','.join(parts)})"

    q1_25_cols = [hist_map[p] for p in ("2022-03-31", "2023-03-31", "2024-03-31")]
    q2_25_cols = [hist_map[p] for p in ("2022-06-30", "2023-06-30", "2024-06-30")]
    q3_25_cols = [hist_map[p] for p in ("2022-09-30", "2023-09-30", "2024-09-30")]
    q4_25_cols = [hist_map[p] for p in ("2022-12-31", "2023-12-31")]

    q1_26_cols = [hist_map[p] for p in ("2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31")]
    q2_26_cols = [hist_map[p] for p in ("2022-06-30", "2023-06-30", "2024-06-30", "2025-06-30", "2026-06-30")]
    q3_26_cols = [hist_map[p] for p in ("2022-09-30", "2023-09-30", "2024-09-30", "2025-09-30", "2026-09-30")]
    q4_26_cols = [hist_map[p] for p in ("2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31")]

    # Cutoff dates row 24 (proper dates)
    ws.cell(row=24, column=1, value="PiT Cutoff Date").font = FONT_FORMULA
    for col_i, dt_v in ((2, date(2024, 12, 31)), (3, date(2026, 11, 6))):
        c = ws.cell(row=24, column=col_i, value=dt_v)
        c.font = FONT_INPUT
        c.number_format = "yyyy-mm-dd"
    ws.cell(row=24, column=4, value="FY26 cutoff 2026-11-06 covers Q3 FY26 10-Q (filed 2026-11-03); macro over complete quarters <= 2026-09-30").font = FONT_SUBTITLE

    # Unweighted mean of the 4 quarterly Core NIR means (matches Python _nir_seasonal_weights)
    # FY25_PSEUDO_OOS strictly references *_V24 rows (filing_date <= 2024-12-31) to prevent restatement leakage.
    nir_4q_mean_25 = f"AVERAGE({_q_avg('CORE_NIR_V24', q1_25_cols)},{_q_avg('CORE_NIR_V24', q2_25_cols)},{_q_avg('CORE_NIR_V24', q3_25_cols)},{_q_avg('CORE_NIR_V24', q4_25_cols)})"
    nir_4q_mean_26 = f"AVERAGE({_q_avg('CORE_NIR', q1_26_cols)},{_q_avg('CORE_NIR', q2_26_cols)},{_q_avg('CORE_NIR', q3_26_cols)},{_q_avg('CORE_NIR', q4_26_cols)})"

    live_anchors = [
        ("Trailing 4Q Core NII ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_NII_V24')}:{c25_t4}{_r('CORE_NII_V24')})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{_r('CORE_NII')}:{c26_t4}{_r('CORE_NII')})", FMT_CCY, "BASE_NII"),
        ("Trailing 4Q Core NIR ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_NIR_V24')}:{c25_t4}{_r('CORE_NIR_V24')})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{_r('CORE_NIR')}:{c26_t4}{_r('CORE_NIR')})", FMT_CCY, "BASE_NIR"),
        ("Trailing 4Q Core Comp ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_NIE_COMP_V24')}:{c25_t4}{_r('CORE_NIE_COMP_V24')})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{_r('CORE_NIE_COMP')}:{c26_t4}{_r('CORE_NIE_COMP')})", FMT_CCY, "BASE_COMP"),
        ("Trailing 4Q Core Other NIE ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_NIE_OTHER_V24')}:{c25_t4}{_r('CORE_NIE_OTHER_V24')})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{_r('CORE_NIE_OTHER')}:{c26_t4}{_r('CORE_NIE_OTHER')})", FMT_CCY, "BASE_OTHER"),
        ("Trailing 4Q Core PCL ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_PCL_V24')}:{c25_t4}{_r('CORE_PCL_V24')})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{_r('CORE_PCL')}:{c26_t4}{_r('CORE_PCL')})", FMT_CCY, "BASE_PCL"),
        ("Trailing 4Q Core Comp Ratio", f"=SUM('02_Historical_Actuals'!{c25_t1}{_r('CORE_NIE_COMP_V24')}:{c25_t4}{_r('CORE_NIE_COMP_V24')})/SUM('02_Historical_Actuals'!{c25_t1}{_r('CORE_NET_REV_V24')}:{c25_t4}{_r('CORE_NET_REV_V24')})", f"=SUM('02_Historical_Actuals'!{c26_t1}{_r('CORE_NIE_COMP')}:{c26_t4}{_r('CORE_NIE_COMP')})/SUM('02_Historical_Actuals'!{c26_t1}{_r('CORE_NET_REV')}:{c26_t4}{_r('CORE_NET_REV')})", FMT_PCT, "COMP_RATIO"),
        ("Trailing 4Q Effective Tax Rate", f"=SUM('02_Historical_Actuals'!{c25_t1}{_r('CORE_TAX_V24')}:{c25_t4}{_r('CORE_TAX_V24')})/SUM('02_Historical_Actuals'!{c25_t1}{_r('CORE_PTI_V24')}:{c25_t4}{_r('CORE_PTI_V24')})", f"=SUM('02_Historical_Actuals'!{c26_t1}{_r('CORE_TAX')}:{c26_t4}{_r('CORE_TAX')})/SUM('02_Historical_Actuals'!{c26_t1}{_r('CORE_PTI')}:{c26_t4}{_r('CORE_PTI')})", FMT_PCT, "TAX_RAW"),
        ("ALFRED DFF Delta (pp)", f"='02_Historical_Actuals'!{hist_map['2024-12-31']}{_r('MAC_DFF_V24')}-AVERAGE('02_Historical_Actuals'!{hist_map['2024-03-31']}{_r('MAC_DFF_V24')}:{hist_map['2024-12-31']}{_r('MAC_DFF_V24')})", f"='02_Historical_Actuals'!{hist_map['2026-09-30']}{_r('MAC_DFF')}-AVERAGE('02_Historical_Actuals'!{hist_map['2025-12-31']}{_r('MAC_DFF')}:{hist_map['2026-09-30']}{_r('MAC_DFF')})", FMT_DEC, "DFF_DELTA"),
        ("ALFRED UNRATE Delta (pp)", f"='02_Historical_Actuals'!{hist_map['2024-12-31']}{_r('MAC_UNRATE_V24')}-AVERAGE('02_Historical_Actuals'!{hist_map['2024-03-31']}{_r('MAC_UNRATE_V24')}:{hist_map['2024-12-31']}{_r('MAC_UNRATE_V24')})", f"='02_Historical_Actuals'!{hist_map['2026-09-30']}{_r('MAC_UNRATE')}-AVERAGE('02_Historical_Actuals'!{hist_map['2025-12-31']}{_r('MAC_UNRATE')}:{hist_map['2026-09-30']}{_r('MAC_UNRATE')})", FMT_DEC, "UNRATE_DELTA"),
        ("Core NIR Seasonal Weight Q1", f"={_q_avg('CORE_NIR_V24', q1_25_cols)}/{nir_4q_mean_25}", f"={_q_avg('CORE_NIR', q1_26_cols)}/{nir_4q_mean_26}", FMT_DEC, "NIR_W1"),
        ("Core NIR Seasonal Weight Q2", f"={_q_avg('CORE_NIR_V24', q2_25_cols)}/{nir_4q_mean_25}", f"={_q_avg('CORE_NIR', q2_26_cols)}/{nir_4q_mean_26}", FMT_DEC, "NIR_W2"),
        ("Core NIR Seasonal Weight Q3", f"={_q_avg('CORE_NIR_V24', q3_25_cols)}/{nir_4q_mean_25}", f"={_q_avg('CORE_NIR', q3_26_cols)}/{nir_4q_mean_26}", FMT_DEC, "NIR_W3"),
        ("Core NIR Seasonal Weight Q4", f"={_q_avg('CORE_NIR_V24', q4_25_cols)}/{nir_4q_mean_25}", f"={_q_avg('CORE_NIR', q4_26_cols)}/{nir_4q_mean_26}", FMT_DEC, "NIR_W4"),
    ]

    for i, (label, expr25, expr26, fmt, key) in enumerate(live_anchors):
        r = 25 + i
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA
        c25 = ws.cell(row=r, column=2, value=expr25)
        c26 = ws.cell(row=r, column=3, value=expr26)
        for c in (c25, c26):
            c.font = FONT_LINK
            c.number_format = fmt
        ws.cell(row=r, column=4, value="Live formula referencing 02_Historical_Actuals").font = FONT_SUBTITLE
        refs[f"{key}_25"] = f"03_Drivers_Assumptions!$B${r}"
        refs[f"{key}_26"] = f"03_Drivers_Assumptions!$C${r}"

    # Naive Benchmark Reference (FY25 Trailing-4Q Core Persistence)
    r_naive = 39
    ws.cell(row=r_naive, column=1, value="FY25 Naive Persistence Benchmark (4x Trailing 4Q Core NI)").font = FONT_FORMULA_BOLD
    c_n = ws.cell(row=r_naive, column=2, value=f"=4*AVERAGE('02_Historical_Actuals'!{c25_t1}{_r('CORE_NET_INC_V24')}:{c25_t4}{_r('CORE_NET_INC_V24')})")
    c_n.font = FONT_LINK_BOLD
    c_n.number_format = FMT_CCY
    refs["NAIVE_FY25_NI"] = f"03_Drivers_Assumptions!$B${r_naive}"

    # Static positive historical median PCL fallback (avoids _xlfn.MEDIAN/FILTER in LibreOffice)
    r_med_pcl = 40
    ws.cell(row=r_med_pcl, column=1, value="MEDIAN_POS_PCL (Historical Positive Core PCL Median, $M)").font = FONT_FORMULA
    c_mp25 = ws.cell(row=r_med_pcl, column=2, value=median_pos_pcl_25)
    c_mp26 = ws.cell(row=r_med_pcl, column=3, value=median_pos_pcl_26)
    for c in (c_mp25, c_mp26):
        c.font = FONT_INPUT
        c.fill = FILL_INPUT_BOX
        c.number_format = FMT_CCY
    ws.cell(
        row=r_med_pcl,
        column=4,
        value="Python pos_hist_pcl.median() fallback (0.0 if empty) used when Trailing 4Q Core PCL <= 0",
    ).font = FONT_SUBTITLE
    refs["MEDIAN_POS_PCL_25"] = f"03_Drivers_Assumptions!$B${r_med_pcl}"
    refs["MEDIAN_POS_PCL_26"] = f"03_Drivers_Assumptions!$C${r_med_pcl}"

    _auto_fit_columns(ws)
    return refs


def _write_forecast_column(
    ws, col: int, row_map: dict[str, int], refs: dict[str, str], run_suffix: str, q_num: int, scen_suffix: str
) -> None:
    """Populate one quarterly forecast column using live Excel driver formulas."""
    cl = get_column_letter(col)

    def _set(mid: str, formula: str, fmt: str = FMT_CCY, bold: bool = False) -> None:
        cell = ws.cell(row=row_map[mid], column=col, value=formula)
        cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        cell.number_format = fmt
        cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

    beta = refs[f"deposit_beta_{scen_suffix}"]
    sens = refs[f"nii_rate_sens_per_pp_{scen_suffix}"]
    rshift = refs[f"rate_shift_pp_{scen_suffix}"]
    nir_g = refs[f"nir_growth_{scen_suffix}"]
    wage_i = refs[f"wage_inflation_{scen_suffix}"]
    oth_i = refs[f"other_exp_inflation_{scen_suffix}"]
    ushift = refs[f"unrate_shift_pp_{scen_suffix}"]

    base_nii = refs[f"BASE_NII_{run_suffix}"]
    base_nir = refs[f"BASE_NIR_{run_suffix}"]
    base_comp = refs[f"BASE_COMP_{run_suffix}"]
    base_oth = refs[f"BASE_OTHER_{run_suffix}"]
    base_pcl = refs[f"BASE_PCL_{run_suffix}"]
    comp_ratio = refs[f"COMP_RATIO_{run_suffix}"]
    tax_raw = refs[f"TAX_RAW_{run_suffix}"]
    dff_delta = refs[f"DFF_DELTA_{run_suffix}"]
    unrate_d = refs[f"UNRATE_DELTA_{run_suffix}"]
    nir_w = refs[f"NIR_W{q_num}_{run_suffix}"]

    _set("NII", f"={base_nii}*(1+{sens}*({rshift})*(1-{beta}))")
    _set("NIR", f"={base_nir}*{nir_w}*{nir_g}")
    _set("NET_REV", f"={cl}{row_map['NII']}+{cl}{row_map['NIR']}", bold=True)
    _set("NIE_COMP", f"={refs['COMP_BLEND']}*({cl}{row_map['NET_REV']}*{comp_ratio})+(1-{refs['COMP_BLEND']})*({base_comp}*{wage_i})")
    _set("NIE_OTHER", f"={base_oth}*{oth_i}")
    _set("NIE", f"={cl}{row_map['NIE_COMP']}+{cl}{row_map['NIE_OTHER']}", bold=True)
    _set("PPNR", f"={cl}{row_map['NET_REV']}-{cl}{row_map['NIE']}", bold=True)
    scen_ref = refs["ACTIVE_SCEN"] if scen_suffix == "ACTIVE" else f'"{scen_suffix}"'
    med_pcl = refs[f"MEDIAN_POS_PCL_{run_suffix}"]
    pcl_mult_expr = f"MAX({refs['PCL_FLOOR']},1+{refs['PCL_MULT']}*({unrate_d}+{ushift}))"
    # Mirrors src/model_engine.py pos_hist_pcl.median() fallback without _xlfn. functions.
    _set(
        "PCL",
        f"=IF({base_pcl}>0,{base_pcl}*{pcl_mult_expr},IF({med_pcl}>0,{med_pcl}*{pcl_mult_expr},IF({scen_ref}=\"BEAR\",{refs['NEG_PCL_RATE']}*({base_nii}+{base_nir}),0)))",
    )
    _set("PTI", f"={cl}{row_map['PPNR']}-{cl}{row_map['PCL']}", bold=True)
    _set("TAX", f"={cl}{row_map['PTI']}*MIN({refs['TAX_CAP']},MAX({refs['TAX_FLOOR']},{tax_raw}))")
    _set("NET_INC", f"={cl}{row_map['PTI']}-{cl}{row_map['TAX']}", bold=True)
    _set("EFF_RATIO", f"={cl}{row_map['NIE']}/{cl}{row_map['NET_REV']}", fmt=FMT_PCT)


def _build_forecast_tab(
    wb: openpyxl.Workbook,
    hist_map: dict[str, str],
    refs: dict[str, str],
    entity_id: str = "JPM",
) -> dict[str, str]:
    """Build 04_Model_Forecast with live Core driver formulas and scenario matrix."""
    ws = wb.create_sheet("04_Model_Forecast")
    ws.freeze_panes = "C5"

    ws["A1"] = f"{ENTITY_SHORT[entity_id]} — Bottom-Up Core FP&A Forecast (FY25 Pseudo-OOS & FY26 9+3)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "All forecast lines, subtotals, and ratios are live Excel formulas referencing 03_Drivers_Assumptions."
    ws["A2"].font = FONT_SUBTITLE

    cols_b1 = [
        ("Q1 '25 Fcst", "FY25", 1, "25", "ACTIVE"),
        ("Q2 '25 Fcst", "FY25", 2, "25", "ACTIVE"),
        ("Q3 '25 Fcst", "FY25", 3, "25", "ACTIVE"),
        ("Q4 '25 Fcst", "FY25", 4, "25", "ACTIVE"),
        ("FY25 Total", "SUM", 3, 6, None),
        ("Q1 '26 Act", "HIST", "2026-03-31", None, None),
        ("Q2 '26 Act", "HIST", "2026-06-30", None, None),
        ("Q3 '26 Act", "HIST", "2026-09-30", None, None),
        ("Q4 '26 Fcst", "FY26", 4, "26", "ACTIVE"),
        ("FY26 9+3 Total", "SUM", 8, 11, None),
    ]

    ws["A4"] = "Metric ID"
    ws["B4"] = "Line Item (Active Scenario)"
    for idx, (hdr, *_rest) in enumerate(cols_b1, start=3):
        ws.cell(row=4, column=idx, value=hdr)
    _style_header_row(ws, 4, 1, 2 + len(cols_b1))

    line_items = [
        ("NII", "Net Interest Income", FMT_CCY, False),
        ("NIR", "Noninterest Revenue", FMT_CCY, False),
        ("NET_REV", "Net Revenue", FMT_CCY, True),
        ("NIE_COMP", "Compensation & Benefits", FMT_CCY, False),
        ("NIE_OTHER", "Other Noninterest Expense", FMT_CCY, False),
        ("NIE", "Total Noninterest Expense", FMT_CCY, True),
        ("PPNR", "Pre-Provision Net Revenue (PPNR)", FMT_CCY, True),
        ("PCL", "Provision for Credit Losses", FMT_CCY, False),
        ("PTI", "Pre-Tax Income", FMT_CCY, True),
        ("TAX", "Income Tax Expense", FMT_CCY, False),
        ("NET_INC", "Net Income", FMT_CCY, True),
        ("EFF_RATIO", "Efficiency Ratio", FMT_PCT, False),
    ]
    row_map: dict[str, int] = {}
    for i, (mid, label, _fmt, bold) in enumerate(line_items):
        r = 5 + i
        row_map[mid] = r
        ws.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

    out_refs: dict[str, str] = {}
    for idx, (hdr, kind, arg1, arg2, scen) in enumerate(cols_b1, start=3):
        cl = get_column_letter(idx)
        out_refs[hdr] = cl
        if kind in ("FY25", "FY26"):
            _write_forecast_column(ws, idx, row_map, refs, arg2, arg1, scen)
        elif kind == "HIST":
            h_col = hist_map[arg1]
            for mid, _lbl, fmt, bold in line_items:
                r = row_map[mid]
                h_row = hist_map[f"ROW_{mid}"]
                cell = ws.cell(row=r, column=idx, value=f"='02_Historical_Actuals'!{h_col}{h_row}")
                cell.font = FONT_LINK_BOLD if bold else FONT_LINK
                cell.number_format = fmt
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA
        elif kind == "SUM":
            c1, c2 = get_column_letter(arg1), get_column_letter(arg2)
            for mid, _lbl, fmt, bold in line_items:
                r = row_map[mid]
                cell = ws.cell(row=r, column=idx)
                cell.value = (
                    f"={cl}{row_map['NIE']}/{cl}{row_map['NET_REV']}"
                    if mid == "EFF_RATIO"
                    else f"=SUM({c1}{r}:{c2}{r})"
                )
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                cell.number_format = fmt
                cell.fill = FILL_TOTAL
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

    ws["A19"] = "Scenario Matrix (Fixed BASE / BULL / BEAR — Feeds Exec Summary & Variance Bridge)"
    ws["A19"].font = FONT_SECTION
    cols_b2 = [
        ("FY25 Q1 BASE", "FY25", 1, "25", "BASE"),
        ("FY25 Q2 BASE", "FY25", 2, "25", "BASE"),
        ("FY25 Q3 BASE", "FY25", 3, "25", "BASE"),
        ("FY25 Q4 BASE", "FY25", 4, "25", "BASE"),
        ("FY25 BASE Total", "SUM", 3, 6, None),
        ("FY26 Q4 BEAR", "FY26", 4, "26", "BEAR"),
        ("FY26 Q4 BASE", "FY26", 4, "26", "BASE"),
        ("FY26 Q4 BULL", "FY26", 4, "26", "BULL"),
        ("FY26 9+3 BEAR", "FY26_FULL", 8, None, None),
        ("FY26 9+3 BASE", "FY26_FULL", 9, None, None),
        ("FY26 9+3 BULL", "FY26_FULL", 10, None, None),
    ]
    ws["A20"] = "Metric ID"
    ws["B20"] = "Line Item (Scenario Matrix)"
    for idx, (hdr, *_rest) in enumerate(cols_b2, start=3):
        ws.cell(row=20, column=idx, value=hdr)
    _style_header_row(ws, 20, 1, 2 + len(cols_b2), fill=FILL_SUBHEADER)

    b2_row_map: dict[str, int] = {}
    for i, (mid, label, _fmt, bold) in enumerate(line_items):
        r = 21 + i
        b2_row_map[mid] = r
        ws.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

    q1_26_cl, q3_26_cl = out_refs["Q1 '26 Act"], out_refs["Q3 '26 Act"]
    for idx, (hdr, kind, arg1, arg2, scen) in enumerate(cols_b2, start=3):
        cl = get_column_letter(idx)
        out_refs[hdr] = cl
        if kind in ("FY25", "FY26"):
            _write_forecast_column(ws, idx, b2_row_map, refs, arg2, arg1, scen)
        elif kind == "SUM":
            c1, c2 = get_column_letter(arg1), get_column_letter(arg2)
            for mid, _lbl, fmt, bold in line_items:
                r = b2_row_map[mid]
                cell = ws.cell(row=r, column=idx)
                cell.value = (
                    f"={cl}{b2_row_map['NIE']}/{cl}{b2_row_map['NET_REV']}"
                    if mid == "EFF_RATIO"
                    else f"=SUM({c1}{r}:{c2}{r})"
                )
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                cell.number_format = fmt
                cell.fill = FILL_TOTAL
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA
        elif kind == "FY26_FULL":
            q4_cl = get_column_letter(arg1)
            for mid, _lbl, fmt, bold in line_items:
                r = b2_row_map[mid]
                r_b1 = row_map[mid]
                cell = ws.cell(row=r, column=idx)
                cell.value = (
                    f"={cl}{b2_row_map['NIE']}/{cl}{b2_row_map['NET_REV']}"
                    if mid == "EFF_RATIO"
                    else f"=SUM({q1_26_cl}{r_b1}:{q3_26_cl}{r_b1})+{q4_cl}{r}"
                )
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                cell.number_format = fmt
                cell.fill = FILL_TOTAL
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

    for k, v in b2_row_map.items():
        out_refs[f"B2_ROW_{k}"] = str(v)
    for k, v in row_map.items():
        out_refs[f"B1_ROW_{k}"] = str(v)

    _auto_fit_columns(ws)
    return out_refs


def _build_variance_bridge_tab(
    wb: openpyxl.Workbook, hist_map: dict[str, str], fcst_map: dict[str, str]
) -> dict[str, int]:
    """Build 05_Variance_Bridge reconciling FY25 Actual - Core BASE Forecast."""
    ws = wb.create_sheet("05_Variance_Bridge")
    ws.freeze_panes = "C5"

    ws["A1"] = "FY25 Pseudo-OOS Backtest (Core BASE) vs. Reported Actuals — Variance Bridge ($M)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Green = Cross-Sheet Link, Black = Formula. Decomposes (Reported Actual - Core Forecast) Net Income."
    ws["A2"].font = FONT_SUBTITLE

    for idx, h in enumerate(["Code", "Section / Component", "Q1 '25", "Q2 '25", "Q3 '25", "Q4 '25", "FY25 Total"], start=1):
        ws.cell(row=4, column=idx, value=h)
    _style_header_row(ws, 4, 1, 7)

    fy25_periods = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    fcst_cols = [fcst_map[f"FY25 Q{i} BASE"] for i in range(1, 5)]
    act_cols = [hist_map[p] for p in fy25_periods]
    bridge_metrics = ["NII", "NIR", "NIE_COMP", "NIE_OTHER", "PCL", "TAX", "NET_INC"]
    row_tracker: dict[str, int] = {}

    def _populate_block(start_row: int, title: str, sheet: str, cols: list[str], row_prefix: str, key_prefix: str) -> int:
        ws.cell(row=start_row, column=2, value=title).font = FONT_SECTION
        r = start_row + 1
        for mid in bridge_metrics:
            row_tracker[f"{key_prefix}_{mid}"] = r
            ws.cell(row=r, column=1, value=f"{key_prefix}_{mid}").font = FONT_FORMULA
            ws.cell(row=r, column=2, value=mid).font = FONT_FORMULA_BOLD if mid == "NET_INC" else FONT_FORMULA
            src_r = fcst_map[f"{row_prefix}{mid}"] if sheet == "04_Model_Forecast" else hist_map[f"{row_prefix}{mid}"]
            for i, src_c in enumerate(cols):
                c = ws.cell(row=r, column=3 + i, value=f"='{sheet}'!{src_c}{src_r}")
                c.font = FONT_LINK_BOLD if mid == "NET_INC" else FONT_LINK
                c.number_format = FMT_CCY
                c.border = BORDER_TOTAL if mid == "NET_INC" else BORDER_DATA
            tot = ws.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
            tot.font = FONT_FORMULA_BOLD if mid == "NET_INC" else FONT_FORMULA
            tot.number_format = FMT_CCY
            tot.fill = FILL_TOTAL
            tot.border = BORDER_TOTAL if mid == "NET_INC" else BORDER_DATA
            r += 1
        return r + 1

    r = _populate_block(5, "A. FY25 Core Forecast (BASE)", "04_Model_Forecast", fcst_cols, "B2_ROW_", "FCST")
    r = _populate_block(r, "B. FY25 Core Actuals (ex One-Offs)", "02_Historical_Actuals", act_cols, "ROW_CORE_", "ACT")

    rep_ni_r = r
    row_tracker["ACT_REP_NET_INC"] = rep_ni_r
    ws.cell(row=rep_ni_r, column=1, value="ACT_REP_NET_INC").font = FONT_FORMULA
    ws.cell(row=rep_ni_r, column=2, value="Reported Net Income (SEC)").font = FONT_FORMULA_BOLD
    for i, src_c in enumerate(act_cols):
        c = ws.cell(row=rep_ni_r, column=3 + i, value=f"='02_Historical_Actuals'!{src_c}{hist_map['ROW_NET_INC']}")
        c.font = FONT_LINK_BOLD
        c.number_format = FMT_CCY
    tot_rep = ws.cell(row=rep_ni_r, column=7, value=f"=SUM(C{rep_ni_r}:F{rep_ni_r})")
    tot_rep.font = FONT_FORMULA_BOLD
    tot_rep.number_format = FMT_CCY
    tot_rep.fill = FILL_TOTAL
    r += 2

    ws.cell(row=r, column=2, value="C. Additive Net Income Variance Bridge (Core + One-Offs)").font = FONT_SECTION
    r += 1
    bridge_defs = [
        ("NII_VAR", "Net Interest Income Variance (+)", "NII", 1),
        ("NIR_VAR", "Noninterest Revenue Variance (+)", "NIR", 1),
        ("NIE_COMP_VAR", "Compensation Expense Impact (-)", "NIE_COMP", -1),
        ("NIE_OTHER_VAR", "Other Expense Impact (-)", "NIE_OTHER", -1),
        ("PCL_VAR", "Core Credit Provision Impact (-)", "PCL", -1),
        ("TAX_VAR", "Core Income Tax Impact (-)", "TAX", -1),
    ]
    first_bridge_r = r
    for code, label, mid, sign in bridge_defs:
        row_tracker[code] = r
        ws.cell(row=r, column=1, value=code).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA
        ar, fr = row_tracker[f"ACT_{mid}"], row_tracker[f"FCST_{mid}"]
        for c_idx in range(3, 7):
            cl = get_column_letter(c_idx)
            cell = ws.cell(row=r, column=c_idx, value=f"={cl}{ar}-{cl}{fr}" if sign == 1 else f"=-({cl}{ar}-{cl}{fr})")
            cell.font = FONT_FORMULA
            cell.number_format = FMT_CCY
            cell.border = BORDER_DATA
        tot = ws.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
        tot.font = FONT_FORMULA
        tot.number_format = FMT_CCY
        tot.fill = FILL_TOTAL
        tot.border = BORDER_DATA
        r += 1

    row_tracker["ONE_OFF_VAR"] = r
    ws.cell(row=r, column=1, value="ONE_OFF_VAR").font = FONT_FORMULA
    ws.cell(row=r, column=2, value="Disclosed One-Offs (Net of 21% Tax)").font = FONT_FORMULA
    for c_idx in range(3, 7):
        cl = get_column_letter(c_idx)
        cell = ws.cell(row=r, column=c_idx, value=f"={cl}{rep_ni_r}-{cl}{row_tracker['ACT_NET_INC']}")
        cell.font = FONT_FORMULA
        cell.number_format = FMT_CCY
        cell.border = BORDER_DATA
    tot_oo = ws.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
    tot_oo.font = FONT_FORMULA
    tot_oo.number_format = FMT_CCY
    tot_oo.fill = FILL_TOTAL
    tot_oo.border = BORDER_DATA
    last_bridge_r = r
    r += 1

    for code, label, kind in [
        ("TOTAL_BRIDGE", "Total Explained Net Income Variance", "SUM"),
        ("NI_MISS", "Reported Actual - Core Forecast Net Income", "MISS"),
        ("BRIDGE_DIFF", "Reconciliation Check (Must = 0.0)", "DIFF"),
    ]:
        row_tracker[code] = r
        ws.cell(row=r, column=1, value=code).font = FONT_FORMULA_BOLD
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD
        for c_idx in range(3, 8):
            cl = get_column_letter(c_idx)
            cell = ws.cell(row=r, column=c_idx)
            if kind == "SUM":
                cell.value = f"=SUM({cl}{first_bridge_r}:{cl}{last_bridge_r})"
            elif kind == "MISS":
                cell.value = f"={cl}{rep_ni_r}-{cl}{row_tracker['FCST_NET_INC']}"
            else:
                cell.value = f"={cl}{row_tracker['TOTAL_BRIDGE']}-{cl}{row_tracker['NI_MISS']}"
            cell.font = FONT_FORMULA_BOLD
            cell.number_format = FMT_CCY
            cell.fill = FILL_TOTAL
            cell.border = BORDER_TOTAL
        r += 1

    _auto_fit_columns(ws)
    return row_tracker


def _build_exec_summary_tab(
    wb: openpyxl.Workbook,
    hist_map: dict[str, str],
    fcst_map: dict[str, str],
    bridge_rows: dict[str, int],
    refs: dict[str, str],
    entity_id: str = "JPM",
) -> None:
    """Build 01_Exec_Summary with KPI tables, Naive Benchmark comparison, and BarChart."""
    ws = wb.create_sheet("01_Exec_Summary", index=0)
    ws.views.sheetView[0].showGridLines = False

    ws["A1"] = f"{ENTITY_NAMES[entity_id]} — Point-in-Time Core FP&A Executive Summary ($M)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "FY25 Pseudo-OOS Backtest (Cutoff 2024-12-31, ex One-Offs) & FY26 9+3 Rolling Forecast (Cutoff 2026-11-06)"
    ws["A2"].font = FONT_SUBTITLE

    ws["A4"] = "1. FY25 Core Forecast (BASE) vs. Reported Actuals & Naive Benchmark"
    ws["A4"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "FY25 Core Fcst", "FY25 Actual", "Var ($M)", "Var (%)"], start=1):
        ws.cell(row=5, column=i, value=h)
    _style_header_row(ws, 5, 1, 5)

    t1_metrics = [
        ("Net Interest Income (NII)", "NII", FMT_CCY),
        ("Noninterest Revenue (NIR)", "NIR", FMT_CCY),
        ("Net Revenue", "NET_REV", FMT_CCY),
        ("Total Noninterest Expense (NIE)", "NIE", FMT_CCY),
        ("PPNR", "PPNR", FMT_CCY),
        ("Provision for Credit Losses (PCL)", "PCL", FMT_CCY),
        ("Pre-Tax Income (PTI)", "PTI", FMT_CCY),
        ("Income Tax Expense", "TAX", FMT_CCY),
        ("Net Income", "NET_INC", FMT_CCY),
        ("Efficiency Ratio", "EFF_RATIO", FMT_PCT),
    ]
    fcst_tot_col, act_tot_col = fcst_map["FY25 BASE Total"], hist_map["FY25"]
    for idx, (label, mid, fmt) in enumerate(t1_metrics):
        r = 6 + idx
        bold = mid in ("NET_REV", "PPNR", "NET_INC")
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        f_r, a_r = fcst_map[f"B2_ROW_{mid}"], hist_map[f"ROW_{mid}"]
        c_f = ws.cell(row=r, column=2, value=f"='04_Model_Forecast'!{fcst_tot_col}{f_r}")
        c_a = ws.cell(row=r, column=3, value=f"='02_Historical_Actuals'!{act_tot_col}{a_r}")
        c_d = ws.cell(row=r, column=4, value=f"=C{r}-B{r}")
        c_p = ws.cell(row=r, column=5, value=f"=D{r}/B{r}")
        for c, f_link in ((c_f, True), (c_a, True), (c_d, False), (c_p, False)):
            c.font = (FONT_LINK_BOLD if bold else FONT_LINK) if f_link else (FONT_FORMULA_BOLD if bold else FONT_FORMULA)
            c.number_format = FMT_PCT if c == c_p else fmt
            c.border = BORDER_TOTAL if bold else BORDER_DATA

    # Naive Benchmark row right under Table 1
    ws.cell(row=16, column=1, value="Naive Trailing-4Q Core NI Benchmark").font = FONT_FORMULA
    c_nv = ws.cell(row=16, column=2, value=f"={refs['NAIVE_FY25_NI']}")
    c_nv.font = FONT_LINK
    c_nv.number_format = FMT_CCY
    c_na = ws.cell(row=16, column=3, value="=C14")
    c_na.font = FONT_FORMULA
    c_na.number_format = FMT_CCY
    c_nd = ws.cell(row=16, column=4, value="=C16-B16")
    c_nd.font = FONT_FORMULA
    c_nd.number_format = FMT_CCY
    c_np = ws.cell(row=16, column=5, value="=D16/B16")
    c_np.font = FONT_FORMULA
    c_np.number_format = FMT_PCT

    ws["A18"] = "2. FY26 9+3 Rolling Forecast Range (9M Actual + Core Q4 Forecast)"
    ws["A18"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "9M FY26 Act", "FY26 BEAR", "FY26 BASE", "FY26 BULL"], start=1):
        ws.cell(row=19, column=i, value=h)
    _style_header_row(ws, 19, 1, 5)

    c_9m = hist_map["9M FY26"]
    c_bear, c_base, c_bull = fcst_map["FY26 9+3 BEAR"], fcst_map["FY26 9+3 BASE"], fcst_map["FY26 9+3 BULL"]
    for idx, (label, mid, fmt) in enumerate([
        ("Net Revenue", "NET_REV", FMT_CCY),
        ("Total Noninterest Expense", "NIE", FMT_CCY),
        ("PPNR", "PPNR", FMT_CCY),
        ("Provision for Credit Losses", "PCL", FMT_CCY),
        ("Net Income", "NET_INC", FMT_CCY),
        ("Efficiency Ratio", "EFF_RATIO", FMT_PCT),
    ]):
        r = 20 + idx
        bold = mid in ("PPNR", "NET_INC")
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        a_r, f_r = hist_map[f"ROW_{mid}"], fcst_map[f"B2_ROW_{mid}"]
        for col_i, expr in (
            (2, f"='02_Historical_Actuals'!{c_9m}{a_r}"),
            (3, f"='04_Model_Forecast'!{c_bear}{f_r}"),
            (4, f"='04_Model_Forecast'!{c_base}{f_r}"),
            (5, f"='04_Model_Forecast'!{c_bull}{f_r}"),
        ):
            cell = ws.cell(row=r, column=col_i, value=expr)
            cell.font = FONT_LINK_BOLD if bold else FONT_LINK
            cell.number_format = fmt
            cell.border = BORDER_TOTAL if bold else BORDER_DATA

    ws["A28"] = "3. FY25 Net Income Variance Bridge (Reported Actual - Core Forecast)"
    ws["A28"].font = FONT_SECTION
    ws.cell(row=29, column=1, value="Bridge Component")
    ws.cell(row=29, column=2, value="Net Income Impact ($M)")
    _style_header_row(ws, 29, 1, 2, fill=FILL_SUBHEADER)

    for idx, (code, label) in enumerate([
        ("NII_VAR", "NII Variance"),
        ("NIR_VAR", "NIR Variance"),
        ("NIE_COMP_VAR", "Comp Expense Impact"),
        ("NIE_OTHER_VAR", "Other Expense Impact"),
        ("PCL_VAR", "Core PCL Impact"),
        ("TAX_VAR", "Core Tax Impact"),
        ("ONE_OFF_VAR", "One-Offs (Net of 21% Tax)"),
        ("TOTAL_BRIDGE", "Total Variance"),
    ]):
        r = 30 + idx
        bold = code == "TOTAL_BRIDGE"
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        c = ws.cell(row=r, column=2, value=f"='05_Variance_Bridge'!G{bridge_rows[code]}")
        c.font = FONT_LINK_BOLD if bold else FONT_LINK
        c.number_format = FMT_CCY
        c.border = BORDER_TOTAL if bold else BORDER_DATA

    chart = BarChart()
    chart.type = "col"
    chart.title = "FY25 Net Income Variance Bridge ($M)"
    chart.y_axis.title = "$ Millions"
    chart.legend = None
    chart.add_data(Reference(ws, min_col=2, min_row=29, max_row=36), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=30, max_row=36))
    chart.width = 16
    chart.height = 11
    ws.add_chart(chart, "G4")

    ws["A39"] = "Notes & Basis of Presentation"
    ws["A39"].font = FONT_SECTION
    ws["A40"] = (
        "• FY26 9+3 Mix: Combines Reported 9M FY26 actuals (including Q2 '26 Visa/equity gains) "
        "with a Core Q4 FY26 forecast."
    )
    ws["A40"].font = FONT_SUBTITLE
    ws["A41"] = (
        "• NET_INC Basis (Big-6 Peer Comparison): C and WFC use IncomeLossFromContinuingOperationsIncludingPortionAttributableToNoncontrollingInterest "
        "(pre-NCI / continuing ops) and MS uses ProfitLoss; JPM, BAC, and GS use NetIncomeLoss."
    )
    ws["A41"].font = FONT_SUBTITLE
    if entity_id == "BAC":
        ws["A42"] = (
            "• BAC PAM / ITC Accounting Change (Jan 2026 Form 8-K): Effective Q4 2025, BAC retrospectively adopted proportional amortization "
            "(PAM) for affordable housing/wind tax-credit investments (~+$0.9B-$1.0B/qtr in NIR and TAX vs. pre-change 2024 baseline; immaterial NI impact)."
        )
        ws["A42"].font = FONT_SUBTITLE

    _auto_fit_columns(ws)


def _build_checks_tab(
    wb: openpyxl.Workbook,
    hist,
    hist_map: dict[str, str],
    fcst_map: dict[str, str],
    bridge_rows: dict[str, int],
    entity_id: str = "JPM",
) -> None:
    """Build 06_Checks hardened against #N/A, formula errors, and implausible values."""
    ws = wb.create_sheet("06_Checks")
    ws.freeze_panes = "A5"

    ws["A1"] = "Automated Model Audit & Plausibility Checks (Hardened)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Every check requires explicit PASS (ISERROR or implausible values trigger FAIL). Q3 FY26 (filed 2026-11-03) used strictly for 9M baseline."
    ws["A2"].font = FONT_SUBTITLE

    for idx, h in enumerate(["Check Category", "Scope", "Metric / Residual", "Status"], start=1):
        ws.cell(row=4, column=idx, value=h)
    _style_header_row(ws, 4, 1, 4)

    first_h_col, last_h_col = get_column_letter(3), get_column_letter(3 + len(hist) - 1)
    r_net_rev, r_rep_rev = hist_map["ROW_NET_REV"], hist_map["ROW_REP_NET_REV"]
    r_pti, r_rep_pti = hist_map["ROW_PTI"], hist_map["ROW_REP_PTI"]
    r_ni, r_rep_ni = hist_map["ROW_NET_INC"], hist_map["ROW_REP_NET_INC"]

    min_ni_floor = ENTITY_MIN_NI_FLOOR[entity_id]
    min_ni_label = f"${min_ni_floor // 1000}B" if min_ni_floor >= 1000 else f"${min_ni_floor}M"
    residual_checks = [
        ("Historical GAAP Revenue Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_net_rev}:{last_h_col}{r_net_rev}-'02_Historical_Actuals'!{first_h_col}{r_rep_rev}:{last_h_col}{r_rep_rev}))", '<1.5'),
        ("Historical GAAP PTI Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_pti}:{last_h_col}{r_pti}-'02_Historical_Actuals'!{first_h_col}{r_rep_pti}:{last_h_col}{r_rep_pti}))", '<1.5'),
        ("Historical GAAP Net Income Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_ni}:{last_h_col}{r_ni}-'02_Historical_Actuals'!{first_h_col}{r_rep_ni}:{last_h_col}{r_rep_ni}))", '<1.5'),
        ("Forecast GAAP Revenue Tie", "04_Model_Forecast Block 1", f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{fcst_map['B1_ROW_NII']}:L{fcst_map['B1_ROW_NII']}+'04_Model_Forecast'!C{fcst_map['B1_ROW_NIR']}:L{fcst_map['B1_ROW_NIR']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_NET_REV']}:L{fcst_map['B1_ROW_NET_REV']}))", '<1.5'),
        ("Forecast GAAP Net Income Tie", "04_Model_Forecast Block 1", f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{fcst_map['B1_ROW_PTI']}:L{fcst_map['B1_ROW_PTI']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_TAX']}:L{fcst_map['B1_ROW_TAX']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_NET_INC']}:L{fcst_map['B1_ROW_NET_INC']}))", '<1.5'),
        ("Variance Bridge Reconciliation", "05_Variance_Bridge (Q1-Q4 & FY25)", f"=SUMPRODUCT(ABS('05_Variance_Bridge'!C{bridge_rows['BRIDGE_DIFF']}:G{bridge_rows['BRIDGE_DIFF']}))", '<1.5'),
        (f"Forecast Plausibility: Min Quarterly NI > {min_ni_label}", "04_Model_Forecast Block 1", f"=MIN('04_Model_Forecast'!C{fcst_map['B1_ROW_NET_INC']}:L{fcst_map['B1_ROW_NET_INC']})", f'>{min_ni_floor}'),
        ("Valid Active Scenario Selected", "03_Drivers_Assumptions!$C$4", "=IF(OR('03_Drivers_Assumptions'!$C$4=\"BASE\",'03_Drivers_Assumptions'!$C$4=\"BULL\",'03_Drivers_Assumptions'!$C$4=\"BEAR\"),1,0)", '=1'),
        ("Driver Bounds: Deposit Beta in [0, 1]", "03_Drivers_Assumptions!B7:D7", "=IF(AND(MIN('03_Drivers_Assumptions'!B7:D7)>=0,MAX('03_Drivers_Assumptions'!B7:D7)<=1),1,0)", '=1'),
        ("Driver Bounds: Comp Blend [0,1], Tax [0,1], Neg-PCL Stress [0,0.10]", "03_Drivers_Assumptions!B17:B20", "=IF(AND('03_Drivers_Assumptions'!B17>=0,'03_Drivers_Assumptions'!B17<=1,'03_Drivers_Assumptions'!B18>=0,'03_Drivers_Assumptions'!B19<=1,'03_Drivers_Assumptions'!B18<='03_Drivers_Assumptions'!B19,'03_Drivers_Assumptions'!B20>=0,'03_Drivers_Assumptions'!B20<=0.10),1,0)", '=1'),
        ("Driver Bounds: NII Sens [0,0.15], Rate [-3,3], Growth/Infl [0.7,1.3], Unrate [-1.5,5]", "03_Drivers_Assumptions!B8:D13", "=IF(AND(MIN('03_Drivers_Assumptions'!B8:D8)>=0,MAX('03_Drivers_Assumptions'!B8:D8)<=0.15,MIN('03_Drivers_Assumptions'!B9:D9)>=-3,MAX('03_Drivers_Assumptions'!B9:D9)<=3,MIN('03_Drivers_Assumptions'!B10:D12)>=0.7,MAX('03_Drivers_Assumptions'!B10:D12)<=1.3,MIN('03_Drivers_Assumptions'!B13:D13)>=-1.5,MAX('03_Drivers_Assumptions'!B13:D13)<=5,MIN('03_Drivers_Assumptions'!B15:B15)>=0,MAX('03_Drivers_Assumptions'!B15:B15)<=2,MIN('03_Drivers_Assumptions'!B16:B16)>=0,MAX('03_Drivers_Assumptions'!B16:B16)<=1),1,0)", '=1'),
        (f"Block 2 Scenario Matrix Plausibility (Min NI > {min_ni_label})", "04_Model_Forecast!C31:M31", f"=MIN('04_Model_Forecast'!C{fcst_map['B2_ROW_NET_INC']}:M{fcst_map['B2_ROW_NET_INC']})", f'>{min_ni_floor}'),
    ]

    for i, (cat, scope, expr, cond) in enumerate(residual_checks):
        r = 5 + i
        ws.cell(row=r, column=1, value=cat).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=scope).font = FONT_FORMULA
        c_res = ws.cell(row=r, column=3, value=expr)
        c_res.font = FONT_LINK
        c_res.number_format = FMT_CCY
        c_st = ws.cell(row=r, column=4, value=f'=IF(ISERROR(C{r}),"FAIL",IF(C{r}{cond},"PASS","FAIL"))')
        c_st.font = FONT_FORMULA_BOLD
        c_st.fill = FILL_PASS
        c_st.alignment = Alignment(horizontal="center")

    tot_r = 5 + len(residual_checks) + 1
    ws.cell(row=tot_r, column=1, value="OVERALL MODEL AUDIT STATUS").font = FONT_FORMULA_BOLD
    ws.cell(row=tot_r, column=2, value=f"Requires ALL {len(residual_checks)} Checks == PASS").font = FONT_FORMULA_BOLD
    c_all = ws.cell(row=tot_r, column=4, value=f'=IF(COUNTIF(D5:D{5 + len(residual_checks) - 1},"PASS")={len(residual_checks)},"PASS","FAIL")')
    c_all.font = FONT_FORMULA_BOLD
    c_all.fill = FILL_PASS
    c_all.alignment = Alignment(horizontal="center")

    _auto_fit_columns(ws)


def _find_soffice() -> str | None:
    """Return LibreOffice soffice executable path if available."""
    found = shutil.which("soffice")
    if found:
        return found
    win_default = Path(r"C:\Program Files\LibreOffice\program\soffice.exe")
    return str(win_default) if win_default.exists() else None


def recalculate_with_libreoffice(xlsx_path: Path) -> bool:
    """Recalculate all workbook formulas headlessly via LibreOffice."""
    soffice = _find_soffice()
    if not soffice:
        print("WARNING: LibreOffice (soffice) not found; skipping headless recalculation.")
        return False

    with tempfile.TemporaryDirectory() as tmp_dir:
        cmd = [soffice, "--headless", "--convert-to", "xlsx", "--outdir", tmp_dir, str(xlsx_path)]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        recalc_file = Path(tmp_dir) / xlsx_path.name
        if res.returncode != 0 or not recalc_file.exists():
            print(f"WARNING: LibreOffice recalc failed ({res.returncode}): {res.stderr}")
            return False
        shutil.copy2(recalc_file, xlsx_path)
    return True


def build_workbook(
    entity_id: str = "JPM",
    db_path: Path | str = DB_PATH,
    out_path: Path | str | None = None,
) -> tuple[Path, bool]:
    """Build and recalculate the 6-tab institutional FP&A Excel workbook for one entity."""
    data = _load_workbook_inputs(db_path, entity_id=entity_id)
    wb = openpyxl.Workbook()
    default_ws = wb.active

    hist_map = _build_historical_tab(
        wb,
        data["hist"],
        data["hist24"],
        data["sig_map"],
        data["sig24_map"],
        data["macro_q24"],
        data["macro_q26"],
        entity_id=entity_id,
    )
    refs = _build_drivers_tab(
        wb,
        hist_map,
        data["naive_fy25"],
        median_pos_pcl_25=data["median_pos_pcl_25"],
        median_pos_pcl_26=data["median_pos_pcl_26"],
    )
    fcst_map = _build_forecast_tab(wb, hist_map, refs, entity_id=entity_id)
    bridge_rows = _build_variance_bridge_tab(wb, hist_map, fcst_map)
    _build_exec_summary_tab(wb, hist_map, fcst_map, bridge_rows, refs, entity_id=entity_id)
    _build_checks_tab(wb, data["hist"], hist_map, fcst_map, bridge_rows, entity_id=entity_id)

    wb.remove(default_ws)
    out_file = Path(out_path) if out_path is not None else workbook_path_for(entity_id)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_file)

    recalc_ok = recalculate_with_libreoffice(out_file)
    return out_file, recalc_ok


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build per-bank live-formula FP&A Excel workbooks.")
    parser.add_argument(
        "--entity",
        choices=(*ENTITIES, "ALL"),
        default="ALL",
        help="Target entity workbook to build (default: ALL).",
    )
    parser.add_argument(
        "--allow-uncalculated",
        action="store_true",
        help="Exit 0 even if LibreOffice headless recalculation is unavailable.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    args = _parse_args()
    targets = list(ENTITIES) if args.entity == "ALL" else [args.entity]
    all_ok = True
    for eid in targets:
        out_file, recalc_ok = build_workbook(entity_id=eid)
        size_kb = out_file.stat().st_size / 1024.0
        print(f"[{eid}] Built Excel workbook: {out_file} ({size_kb:.1f} KB)")
        print(f"[{eid}] LibreOffice headless recalculation: {'SUCCEEDED' if recalc_ok else 'FAILED'}")
        if not recalc_ok:
            all_ok = False
    if not all_ok and not args.allow_uncalculated:
        sys.exit(1)

    from src.export_excel_preview import export_previews

    preview_stats = export_previews(targets)
    for eid, size_b in preview_stats.items():
        print(f"[{eid}] Exported preview JSON: web/public/data/preview/{eid}.json ({size_b:,} bytes)")
