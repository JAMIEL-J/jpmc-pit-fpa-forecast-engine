"""Build institutional, formula-driven FP&A Excel workbook from DuckDB."""

from __future__ import annotations

from datetime import date
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import openpyxl
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection
from src.model_engine import SCENARIOS, _load_macro_anchor, _load_pit_actuals, _nir_seasonal_weights

OUTPUT_XLSX = (
    Path(__file__).resolve().parent.parent / "output" / "JPMC_FY25_FY26_FPA_Model.xlsx"
)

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


def _auto_fit_columns(ws, min_width: int = 11, max_width: int = 38) -> None:
    """Auto-fit column widths with padding."""
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            val = cell.value
            if val is None:
                continue
            s = str(val)
            if s.startswith("="):
                max_len = max(max_len, 12)
            else:
                max_len = max(max_len, len(s))
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, min_width), max_width)


def _load_workbook_inputs(db_path: Path | str = DB_PATH) -> dict:
    """Query all required historical actuals and PiT calibration anchors from DuckDB."""
    with get_connection(db_path) as con:
        hist_df = con.execute(
            """
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = 'JPM' AND segment = 'CONSOLIDATED'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1
            ORDER BY period_end, metric_id;
            """
        ).df()

    hist_piv = hist_df.pivot(
        index=["period_end", "fiscal_year", "fiscal_quarter"],
        columns="metric_id",
        values="value_usd_m",
    ).reset_index()
    hist_piv = hist_piv.sort_values("period_end").reset_index(drop=True)

    pit24 = _load_pit_actuals("v_pit_2024_12_31", db_path)
    pit26 = _load_pit_actuals("v_pit_2026_10_31", db_path)
    macro24 = _load_macro_anchor("2024-12-31", db_path)
    macro26 = _load_macro_anchor("2026-10-31", db_path)

    return {
        "hist": hist_piv,
        "pit24": pit24,
        "pit26": pit26,
        "macro24": macro24,
        "macro26": macro26,
        "nir_w24": _nir_seasonal_weights(pit24),
        "nir_w26": _nir_seasonal_weights(pit26),
    }


def _build_historical_tab(wb: openpyxl.Workbook, hist) -> dict[str, str]:
    """Build 02_Historical_Actuals with blue raw inputs and black SUM/subtotal formulas."""
    ws = wb.create_sheet("02_Historical_Actuals")
    ws.freeze_panes = "C5"

    ws["A1"] = "JPMorgan Chase & Co. — Consolidated Historical Actuals ($ Millions)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Source: SEC EDGAR 10-Q / 10-K (Q4 derived as FY - 9M). Blue = Reported Input, Black = Formula."
    ws["A2"].font = FONT_SUBTITLE

    # Columns: B = Line Item, C.. = Quarters + Annual Totals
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
        label = f"Q{q.fiscal_quarter} '{str(q.fiscal_year)[2:]}"
        ws.cell(row=4, column=col_idx, value=label)
        col_map[str(q.period_end)[:10]] = cl
        q_col_letters.append(cl)
        col_idx += 1

    for ann_label, idxs in annual_groups:
        cl = get_column_letter(col_idx)
        ws.cell(row=4, column=col_idx, value=ann_label)
        col_map[ann_label] = cl
        col_idx += 1

    last_col = col_idx - 1
    _style_header_row(ws, 4, 1, last_col)

    # Row layout: raw SEC inputs (blue) + derived GAAP subtotals (black)
    row_specs = [
        ("NII", "Net Interest Income", "input", FMT_CCY),
        ("NIR", "Noninterest Revenue", "input", FMT_CCY),
        ("NET_REV", "Net Revenue (Derived)", "formula", FMT_CCY),
        ("NIE_COMP", "Compensation & Benefits", "input", FMT_CCY),
        ("NIE_OTHER", "Other Noninterest Expense", "formula", FMT_CCY),
        ("NIE", "Total Noninterest Expense", "input", FMT_CCY),
        ("PPNR", "Pre-Provision Net Revenue (PPNR)", "formula", FMT_CCY),
        ("PCL", "Provision for Credit Losses", "input", FMT_CCY),
        ("PTI", "Pre-Tax Income (Derived)", "formula", FMT_CCY),
        ("TAX", "Income Tax Expense", "input", FMT_CCY),
        ("NET_INC", "Net Income (Derived)", "formula", FMT_CCY),
        ("EFF_RATIO", "Efficiency Ratio (NIE / Net Rev)", "formula", FMT_PCT),
        ("REP_NET_REV", "Reported Net Revenue (SEC)", "input", FMT_CCY),
        ("REP_PTI", "Reported Pre-Tax Income (SEC)", "input", FMT_CCY),
        ("REP_NET_INC", "Reported Net Income (SEC)", "input", FMT_CCY),
    ]
    metric_row: dict[str, int] = {
        mid: 5 + offset for offset, (mid, *_rest) in enumerate(row_specs)
    }
    for offset, (mid, label, kind, num_fmt) in enumerate(row_specs):
        r = metric_row[mid]
        ws.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = (
            FONT_FORMULA_BOLD if mid in ("NET_REV", "NIE", "PPNR", "PTI", "NET_INC") else FONT_FORMULA
        )

        # Populate quarters
        for q_i, q in enumerate(quarters):
            c = 3 + q_i
            cl = get_column_letter(c)
            cell = ws.cell(row=r, column=c)
            if kind == "input":
                src_col = {
                    "REP_NET_REV": "NET_REV",
                    "REP_PTI": "PTI",
                    "REP_NET_INC": "NET_INC",
                }.get(mid, mid)
                cell.value = float(getattr(q, src_col))
                cell.font = FONT_INPUT
            else:
                if mid == "NET_REV":
                    cell.value = f"={cl}{metric_row['NII']}+{cl}{metric_row['NIR']}"
                elif mid == "NIE_OTHER":
                    cell.value = f"={cl}{metric_row['NIE']}-{cl}{metric_row['NIE_COMP']}"
                elif mid == "PPNR":
                    cell.value = f"={cl}{metric_row['NET_REV']}-{cl}{metric_row['NIE']}"
                elif mid == "PTI":
                    cell.value = f"={cl}{metric_row['PPNR']}-{cl}{metric_row['PCL']}"
                elif mid == "NET_INC":
                    cell.value = f"={cl}{metric_row['PTI']}-{cl}{metric_row['TAX']}"
                elif mid == "EFF_RATIO":
                    cell.value = f"={cl}{metric_row['NIE']}/{cl}{metric_row['NET_REV']}"
                cell.font = (
                    FONT_FORMULA_BOLD
                    if mid in ("NET_REV", "PPNR", "PTI", "NET_INC")
                    else FONT_FORMULA
                )
            cell.number_format = num_fmt
            cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

        # Populate annual SUMs
        for a_i, (ann_label, idxs) in enumerate(annual_groups):
            c = 3 + len(quarters) + a_i
            cl = get_column_letter(c)
            first_q_cl = q_col_letters[idxs[0]]
            last_q_cl = q_col_letters[idxs[-1]]
            cell = ws.cell(row=r, column=c)
            if mid == "EFF_RATIO":
                cell.value = f"={cl}{metric_row['NIE']}/{cl}{metric_row['NET_REV']}"
            else:
                cell.value = f"=SUM({first_q_cl}{r}:{last_q_cl}{r})"
            cell.font = FONT_FORMULA_BOLD if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else FONT_FORMULA
            cell.number_format = num_fmt
            cell.fill = FILL_TOTAL
            cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

    _auto_fit_columns(ws)
    return {**col_map, **{f"ROW_{k}": str(v) for k, v in metric_row.items()}}


def _build_drivers_tab(wb: openpyxl.Workbook, data: dict) -> dict[str, str]:
    """Build 03_Drivers_Assumptions with scenario switch and labeled parameter cells."""
    ws = wb.create_sheet("03_Drivers_Assumptions")
    ws.freeze_panes = "A4"

    ws["A1"] = "Model Drivers, Scenario Switch & Point-in-Time Governance"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Blue = Editable Input / Macro Anchor, Black = Formula. All forecast formulas reference these cells."
    ws["A2"].font = FONT_SUBTITLE

    # Scenario switch
    ws["B4"] = "Active Scenario Selector"
    ws["B4"].font = FONT_SECTION
    ws["C4"] = "BASE"
    ws["C4"].font = FONT_INPUT
    ws["C4"].fill = FILL_INPUT_BOX
    ws["C4"].alignment = Alignment(horizontal="center")
    ws["D4"] = "Valid options: BASE, BULL, BEAR"
    ws["D4"].font = FONT_SUBTITLE

    # Scenario parameter table (rows 6..18)
    headers = ["Parameter", "BASE", "BULL", "BEAR", "Active (Formula)", "Notes"]
    for idx, h in enumerate(headers, start=1):
        ws.cell(row=6, column=idx, value=h)
    _style_header_row(ws, 6, 1, 6)

    param_rows = [
        ("Deposit Beta (Pass-Through)", "deposit_beta", FMT_DEC, "Share of rate change passed to deposits"),
        ("NII Rate Sensitivity / 100 bps", "nii_rate_sens_per_pp", FMT_DEC, "NII sensitivity per 1.00 pp unhedged rate move"),
        ("Scenario Rate Shift (pp)", "rate_shift_pp", FMT_DEC, "Incremental Fed Funds shock vs. PiT anchor"),
        ("NIR Growth Factor", "nir_growth", FMT_DEC, "Macro/activity multiplier on seasonal NIR"),
        ("Wage Inflation Factor", "wage_inflation", FMT_DEC, "Base compensation inflation multiplier"),
        ("Other Expense Inflation Factor", "other_exp_inflation", FMT_DEC, "Non-comp sticky expense inflation"),
        ("Unemployment Shift (pp)", "unrate_shift_pp", FMT_DEC, "Scenario unemployment delta"),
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
        act_cell = ws.cell(
            row=r,
            column=5,
            value=f"=INDEX(B{r}:D{r},1,MATCH($C$4,$B$6:$D$6,0))",
        )
        act_cell.font = FONT_FORMULA_BOLD
        act_cell.number_format = fmt
        act_cell.fill = FILL_TOTAL
        ws.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[f"{attr}_ACTIVE"] = f"03_Drivers_Assumptions!$E${r}"

    # Shared structural constants (rows 15..19)
    constants = [
        ("PCL Unrate Multiplier", 0.35, FMT_DEC, "PCL sensitivity per 1.00 pp UNRATE shift", "PCL_MULT"),
        ("PCL Multiplier Floor", 0.75, FMT_DEC, "Minimum credit provision stress floor", "PCL_FLOOR"),
        ("Comp Blend Weight (Revenue-Linked)", 0.50, FMT_PCT, "50% revenue-linked comp / 50% wage-inflated base", "COMP_BLEND"),
        ("Effective Tax Rate Floor", 0.18, FMT_PCT, "Minimum effective tax rate", "TAX_FLOOR"),
        ("Effective Tax Rate Cap", 0.25, FMT_PCT, "Maximum effective tax rate", "TAX_CAP"),
    ]
    for i, (label, val, fmt, note, key) in enumerate(constants):
        r = 15 + i
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA
        c = ws.cell(row=r, column=2, value=val)
        c.font = FONT_INPUT
        c.number_format = fmt
        ws.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[key] = f"03_Drivers_Assumptions!$B${r}"

    # PiT Run Calibration Anchors (rows 21..36)
    ws["A21"] = "Point-in-Time Run Anchors (Strictly Isolated by Cutoff Date)"
    ws["A21"].font = FONT_SECTION
    for idx, h in enumerate(["Anchor / Metric", "FY25_BLIND_BACKTEST", "FY26_9P3_ROLLING", "Notes"], start=1):
        ws.cell(row=22, column=idx, value=h)
    _style_header_row(ws, 22, 1, 4, fill=FILL_SUBHEADER)

    pit24_t4 = data["pit24"].tail(4)
    pit26_t4 = data["pit26"].tail(4)

    anchor_rows = [
        ("PiT Cutoff Date", date(2024, 12, 31), date(2026, 10, 31), "Q3 FY26 actual (filed 2026-11-03, 3 days after cutoff) used strictly for 9M baseline", "yyyy-mm-dd", "CUTOFF"),
        ("Trailing 4Q Base NII ($M)", float(pit24_t4["NII"].mean()), float(pit26_t4["NII"].mean()), "Trailing 4Q mean from respective PiT view", FMT_CCY, "BASE_NII"),
        ("Trailing 4Q Base NIR ($M)", float(pit24_t4["NIR"].mean()), float(pit26_t4["NIR"].mean()), "Trailing 4Q mean from respective PiT view", FMT_CCY, "BASE_NIR"),
        ("Trailing 4Q Base Comp ($M)", float(pit24_t4["NIE_COMP"].mean()), float(pit26_t4["NIE_COMP"].mean()), "Trailing 4Q mean from respective PiT view", FMT_CCY, "BASE_COMP"),
        ("Trailing 4Q Base Other NIE ($M)", float(pit24_t4["NIE_OTHER"].mean()), float(pit26_t4["NIE_OTHER"].mean()), "Trailing 4Q mean from respective PiT view", FMT_CCY, "BASE_OTHER"),
        ("Trailing 4Q Base PCL ($M)", float(pit24_t4["PCL"].mean()), float(pit26_t4["PCL"].mean()), "Trailing 4Q mean from respective PiT view", FMT_CCY, "BASE_PCL"),
        ("Trailing 4Q Comp Ratio", float(pit24_t4["NIE_COMP"].sum() / pit24_t4["NET_REV"].sum()), float(pit26_t4["NIE_COMP"].sum() / pit26_t4["NET_REV"].sum()), "SUM(NIE_COMP)/SUM(NET_REV) over trailing 4Q", FMT_PCT, "COMP_RATIO"),
        ("Trailing 4Q Effective Tax Rate (Raw)", float(pit24_t4["TAX"].sum() / pit24_t4["PTI"].sum()), float(pit26_t4["TAX"].sum() / pit26_t4["PTI"].sum()), "Clipped between Tax Floor & Tax Cap in model", FMT_PCT, "TAX_RAW"),
        ("FRED DFF Delta (pp)", float(data["macro24"]["dff_delta_pp"]), float(data["macro26"]["dff_delta_pp"]), "Latest quarter avg DFF minus trailing 4Q avg DFF", FMT_DEC, "DFF_DELTA"),
        ("NIR Seasonal Weight Q1", float(data["nir_w24"][1]), float(data["nir_w26"][1]), "Normalized historical Q1 NIR share", FMT_DEC, "NIR_W1"),
        ("NIR Seasonal Weight Q2", float(data["nir_w24"][2]), float(data["nir_w26"][2]), "Normalized historical Q2 NIR share", FMT_DEC, "NIR_W2"),
        ("NIR Seasonal Weight Q3", float(data["nir_w24"][3]), float(data["nir_w26"][3]), "Normalized historical Q3 NIR share", FMT_DEC, "NIR_W3"),
        ("NIR Seasonal Weight Q4", float(data["nir_w24"][4]), float(data["nir_w26"][4]), "Normalized historical Q4 NIR share", FMT_DEC, "NIR_W4"),
    ]

    for i, (label, v25, v26, note, fmt, key) in enumerate(anchor_rows):
        r = 23 + i
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA
        c25 = ws.cell(row=r, column=2, value=v25)
        c26 = ws.cell(row=r, column=3, value=v26)
        for c in (c25, c26):
            c.font = FONT_INPUT
            if fmt:
                c.number_format = fmt
        ws.cell(row=r, column=4, value=note).font = FONT_SUBTITLE
        refs[f"{key}_25"] = f"03_Drivers_Assumptions!$B${r}"
        refs[f"{key}_26"] = f"03_Drivers_Assumptions!$C${r}"

    _auto_fit_columns(ws)
    return refs


def _write_forecast_column(
    ws,
    col: int,
    row_map: dict[str, int],
    refs: dict[str, str],
    run_suffix: str,
    q_num: int,
    scen_suffix: str,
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
    nir_w = refs[f"NIR_W{q_num}_{run_suffix}"]

    _set("NII", f"={base_nii}*(1+{sens}*({dff_delta}+{rshift})*(1-{beta}))")
    _set("NIR", f"={base_nir}*{nir_w}*{nir_g}")
    _set("NET_REV", f"={cl}{row_map['NII']}+{cl}{row_map['NIR']}", bold=True)
    _set(
        "NIE_COMP",
        f"={refs['COMP_BLEND']}*({cl}{row_map['NET_REV']}*{comp_ratio})+(1-{refs['COMP_BLEND']})*({base_comp}*{wage_i})",
    )
    _set("NIE_OTHER", f"={base_oth}*{oth_i}")
    _set("NIE", f"={cl}{row_map['NIE_COMP']}+{cl}{row_map['NIE_OTHER']}", bold=True)
    _set("PPNR", f"={cl}{row_map['NET_REV']}-{cl}{row_map['NIE']}", bold=True)
    _set("PCL", f"={base_pcl}*MAX({refs['PCL_FLOOR']},1+{refs['PCL_MULT']}*{ushift})")
    _set("PTI", f"={cl}{row_map['PPNR']}-{cl}{row_map['PCL']}", bold=True)
    _set("TAX", f"={cl}{row_map['PTI']}*MIN({refs['TAX_CAP']},MAX({refs['TAX_FLOOR']},{tax_raw}))")
    _set("NET_INC", f"={cl}{row_map['PTI']}-{cl}{row_map['TAX']}", bold=True)
    _set("EFF_RATIO", f"={cl}{row_map['NIE']}/{cl}{row_map['NET_REV']}", fmt=FMT_PCT)


def _build_forecast_tab(
    wb: openpyxl.Workbook, hist_map: dict[str, str], refs: dict[str, str]
) -> dict[str, str]:
    """Build 04_Model_Forecast with live driver formulas and scenario comparison."""
    ws = wb.create_sheet("04_Model_Forecast")
    ws.freeze_panes = "C5"

    ws["A1"] = "JPMorgan Chase — Bottom-Up FP&A Forecast (FY25 Blind Backtest & FY26 9+3)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "All forecast lines, subtotals, and ratios are live Excel formulas referencing 03_Drivers_Assumptions."
    ws["A2"].font = FONT_SUBTITLE

    # Block 1: Active Scenario P&L (Cols C..L)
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
    for i, (mid, label, fmt, bold) in enumerate(line_items):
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
                cell = ws.cell(
                    row=r,
                    column=idx,
                    value=f"='02_Historical_Actuals'!{h_col}{h_row}",
                )
                cell.font = FONT_LINK_BOLD if bold else FONT_LINK
                cell.number_format = fmt
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA
        elif kind == "SUM":
            c1 = get_column_letter(arg1)
            c2 = get_column_letter(arg2)
            for mid, _lbl, fmt, bold in line_items:
                r = row_map[mid]
                cell = ws.cell(row=r, column=idx)
                if mid == "EFF_RATIO":
                    cell.value = f"={cl}{row_map['NIE']}/{cl}{row_map['NET_REV']}"
                else:
                    cell.value = f"=SUM({c1}{r}:{c2}{r})"
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                cell.number_format = fmt
                cell.fill = FILL_TOTAL
                cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "NET_INC") else BORDER_DATA

    # Block 2: Fixed BASE / BULL / BEAR Quarterly & Full-Year Engine (rows 20..33)
    # Ensures BASE bridge & Exec Summary scenario range remain invariant to active switch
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
    for i, (mid, label, fmt, bold) in enumerate(line_items):
        r = 21 + i
        b2_row_map[mid] = r
        ws.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

    q1_26_cl = out_refs["Q1 '26 Act"]
    q3_26_cl = out_refs["Q3 '26 Act"]

    for idx, (hdr, kind, arg1, arg2, scen) in enumerate(cols_b2, start=3):
        cl = get_column_letter(idx)
        out_refs[hdr] = cl
        if kind in ("FY25", "FY26"):
            _write_forecast_column(ws, idx, b2_row_map, refs, arg2, arg1, scen)
        elif kind == "SUM":
            c1 = get_column_letter(arg1)
            c2 = get_column_letter(arg2)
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
                if mid == "EFF_RATIO":
                    cell.value = f"={cl}{b2_row_map['NIE']}/{cl}{b2_row_map['NET_REV']}"
                else:
                    cell.value = f"=SUM({q1_26_cl}{r_b1}:{q3_26_cl}{r_b1})+{q4_cl}{r}"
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
    """Build 05_Variance_Bridge with live formulas reconciling FY25 Actual - BASE Forecast."""
    ws = wb.create_sheet("05_Variance_Bridge")
    ws.freeze_panes = "C5"

    ws["A1"] = "FY25 Blind Backtest (BASE) vs. Actuals — Additive Net Income Variance Bridge ($M)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Green = Cross-Sheet Link, Black = Formula. Bridge decomposes (Actual - Forecast) Net Income."
    ws["A2"].font = FONT_SUBTITLE

    headers = ["Code", "Section / Component", "Q1 '25", "Q2 '25", "Q3 '25", "Q4 '25", "FY25 Total"]
    for idx, h in enumerate(headers, start=1):
        ws.cell(row=4, column=idx, value=h)
    _style_header_row(ws, 4, 1, 7)

    fy25_periods = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    fcst_cols = [
        fcst_map["FY25 Q1 BASE"],
        fcst_map["FY25 Q2 BASE"],
        fcst_map["FY25 Q3 BASE"],
        fcst_map["FY25 Q4 BASE"],
    ]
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
            src_r = fcst_map[f"{row_prefix}{mid}"] if sheet == "04_Model_Forecast" else hist_map[f"ROW_{mid}"]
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

    r = _populate_block(5, "A. FY25 Blind Backtest Forecast (BASE)", "04_Model_Forecast", fcst_cols, "B2_ROW_", "FCST")
    r = _populate_block(r, "B. FY25 Reported Actuals", "02_Historical_Actuals", act_cols, "ROW_", "ACT")

    # Section C: Additive Net Income Impact Bridge
    ws.cell(row=r, column=2, value="C. Additive Net Income Variance Bridge (Actual - Forecast)").font = FONT_SECTION
    r += 1
    bridge_defs = [
        ("NII_VAR", "Net Interest Income Variance (+)", "NII", 1),
        ("NIR_VAR", "Noninterest Revenue Variance (+)", "NIR", 1),
        ("NIE_COMP_VAR", "Compensation Expense Impact (-)", "NIE_COMP", -1),
        ("NIE_OTHER_VAR", "Other Expense Impact (-)", "NIE_OTHER", -1),
        ("PCL_VAR", "Credit Provision Impact (-)", "PCL", -1),
        ("TAX_VAR", "Income Tax Impact (-)", "TAX", -1),
    ]
    first_bridge_r = r
    for code, label, mid, sign in bridge_defs:
        row_tracker[code] = r
        ws.cell(row=r, column=1, value=code).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA
        ar = row_tracker[f"ACT_{mid}"]
        fr = row_tracker[f"FCST_{mid}"]
        for c_idx in range(3, 7):
            cl = get_column_letter(c_idx)
            expr = f"={cl}{ar}-{cl}{fr}" if sign == 1 else f"=-({cl}{ar}-{cl}{fr})"
            cell = ws.cell(row=r, column=c_idx, value=expr)
            cell.font = FONT_FORMULA
            cell.number_format = FMT_CCY
            cell.border = BORDER_DATA
        tot = ws.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
        tot.font = FONT_FORMULA
        tot.number_format = FMT_CCY
        tot.fill = FILL_TOTAL
        tot.border = BORDER_DATA
        r += 1
    last_bridge_r = r - 1

    # Totals & Reconciliation Check
    summary_rows = [
        ("TOTAL_BRIDGE", "Total Explained Net Income Variance", "SUM"),
        ("NI_MISS", "Actual - Forecast Net Income", "MISS"),
        ("BRIDGE_DIFF", "Reconciliation Check (Must = 0.0)", "DIFF"),
    ]
    for code, label, kind in summary_rows:
        row_tracker[code] = r
        ws.cell(row=r, column=1, value=code).font = FONT_FORMULA_BOLD
        ws.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD
        for c_idx in range(3, 8):
            cl = get_column_letter(c_idx)
            cell = ws.cell(row=r, column=c_idx)
            if kind == "SUM":
                cell.value = f"=SUM({cl}{first_bridge_r}:{cl}{last_bridge_r})"
            elif kind == "MISS":
                cell.value = f"={cl}{row_tracker['ACT_NET_INC']}-{cl}{row_tracker['FCST_NET_INC']}"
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
) -> None:
    """Build 01_Exec_Summary (moved to front) with KPI tables and native bar chart."""
    ws = wb.create_sheet("01_Exec_Summary", index=0)
    ws.views.sheetView[0].showGridLines = False

    ws["A1"] = "JPMorgan Chase & Co. — Point-in-Time FP&A Executive Summary ($ Millions)"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "FY25 Blind Out-of-Sample Backtest (Cutoff 2024-12-31) & FY26 9+3 Rolling Forecast (Cutoff 2026-10-31)"
    ws["A2"].font = FONT_SUBTITLE

    # Table 1: FY25 Forecast (BASE) vs Actual
    ws["A4"] = "1. FY25 Blind Backtest (BASE) vs. Reported Actuals"
    ws["A4"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "FY25 Forecast", "FY25 Actual", "Var ($M)", "Var (%)"], start=1):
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
    fcst_tot_col = fcst_map["FY25 BASE Total"]
    act_tot_col = hist_map["FY25"]
    for idx, (label, mid, fmt) in enumerate(t1_metrics):
        r = 6 + idx
        bold = mid in ("NET_REV", "PPNR", "NET_INC")
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        f_r = fcst_map[f"B2_ROW_{mid}"]
        a_r = hist_map[f"ROW_{mid}"]
        c_f = ws.cell(row=r, column=2, value=f"='04_Model_Forecast'!{fcst_tot_col}{f_r}")
        c_a = ws.cell(row=r, column=3, value=f"='02_Historical_Actuals'!{act_tot_col}{a_r}")
        c_d = ws.cell(row=r, column=4, value=f"=C{r}-B{r}")
        c_p = ws.cell(row=r, column=5, value=f"=D{r}/B{r}")
        for c, f_link in ((c_f, True), (c_a, True), (c_d, False), (c_p, False)):
            c.font = (FONT_LINK_BOLD if bold else FONT_LINK) if f_link else (FONT_FORMULA_BOLD if bold else FONT_FORMULA)
            c.number_format = FMT_PCT if c == c_p else fmt
            c.border = BORDER_TOTAL if bold else BORDER_DATA

    # Table 2: FY26 9+3 Scenario Range
    ws["A18"] = "2. FY26 9+3 Rolling Forecast Range (9M Actual + Q4 Forecast)"
    ws["A18"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "9M FY26 Act", "FY26 BEAR", "FY26 BASE", "FY26 BULL"], start=1):
        ws.cell(row=19, column=i, value=h)
    _style_header_row(ws, 19, 1, 5)

    t2_metrics = [
        ("Net Revenue", "NET_REV", FMT_CCY),
        ("Total Noninterest Expense", "NIE", FMT_CCY),
        ("PPNR", "PPNR", FMT_CCY),
        ("Provision for Credit Losses", "PCL", FMT_CCY),
        ("Net Income", "NET_INC", FMT_CCY),
        ("Efficiency Ratio", "EFF_RATIO", FMT_PCT),
    ]
    c_9m = hist_map["9M FY26"]
    c_bear = fcst_map["FY26 9+3 BEAR"]
    c_base = fcst_map["FY26 9+3 BASE"]
    c_bull = fcst_map["FY26 9+3 BULL"]
    for idx, (label, mid, fmt) in enumerate(t2_metrics):
        r = 20 + idx
        bold = mid in ("PPNR", "NET_INC")
        ws.cell(row=r, column=1, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        a_r = hist_map[f"ROW_{mid}"]
        f_r = fcst_map[f"B2_ROW_{mid}"]
        vals = [
            (2, f"='02_Historical_Actuals'!{c_9m}{a_r}"),
            (3, f"='04_Model_Forecast'!{c_bear}{f_r}"),
            (4, f"='04_Model_Forecast'!{c_base}{f_r}"),
            (5, f"='04_Model_Forecast'!{c_bull}{f_r}"),
        ]
        for col_i, expr in vals:
            cell = ws.cell(row=r, column=col_i, value=expr)
            cell.font = FONT_LINK_BOLD if bold else FONT_LINK
            cell.number_format = fmt
            cell.border = BORDER_TOTAL if bold else BORDER_DATA

    # Table 3: FY25 Net Income Variance Bridge Summary + Bar Chart
    ws["A28"] = "3. FY25 Net Income Variance Bridge (Actual - Forecast)"
    ws["A28"].font = FONT_SECTION
    ws.cell(row=29, column=1, value="Bridge Component")
    ws.cell(row=29, column=2, value="Net Income Impact ($M)")
    _style_header_row(ws, 29, 1, 2, fill=FILL_SUBHEADER)

    bridge_items = [
        ("NII_VAR", "NII Variance"),
        ("NIR_VAR", "NIR Variance"),
        ("NIE_COMP_VAR", "Comp Expense Impact"),
        ("NIE_OTHER_VAR", "Other Expense Impact"),
        ("PCL_VAR", "PCL Impact"),
        ("TAX_VAR", "Tax Impact"),
        ("TOTAL_BRIDGE", "Total Variance"),
    ]
    for idx, (code, label) in enumerate(bridge_items):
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
    data_ref = Reference(ws, min_col=2, min_row=29, max_row=35)
    cats_ref = Reference(ws, min_col=1, min_row=30, max_row=35)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.width = 16
    chart.height = 11
    ws.add_chart(chart, "G4")

    _auto_fit_columns(ws)


def _build_checks_tab(
    wb: openpyxl.Workbook,
    hist,
    hist_map: dict[str, str],
    fcst_map: dict[str, str],
    bridge_rows: dict[str, int],
) -> None:
    """Build 06_Checks with live IF(ABS(...)<1.5,'PASS','FAIL') audit formulas."""
    ws = wb.create_sheet("06_Checks")
    ws.freeze_panes = "A5"

    ws["A1"] = "Automated Model Audit & Reconciliation Checks"
    ws["A1"].font = FONT_TITLE
    ws["A2"] = "Note: Q3 FY26 actuals (filed 2026-11-03, 3 days after 2026-10-31 cutoff) are used strictly for the reported 9M FY26 baseline."
    ws["A2"].font = FONT_SUBTITLE

    for idx, h in enumerate(["Check Category", "Scope", "Max Abs Residual ($M)", "Status"], start=1):
        ws.cell(row=4, column=idx, value=h)
    _style_header_row(ws, 4, 1, 4)

    r_net_rev = hist_map["ROW_NET_REV"]
    r_rep_rev = hist_map["ROW_REP_NET_REV"]
    r_pti = hist_map["ROW_PTI"]
    r_rep_pti = hist_map["ROW_REP_PTI"]
    r_ni = hist_map["ROW_NET_INC"]
    r_rep_ni = hist_map["ROW_REP_NET_INC"]

    first_h_col = get_column_letter(3)
    last_h_col = get_column_letter(3 + len(hist) - 1)

    checks = [
        (
            "Historical GAAP Revenue Tie (Derived vs. SEC Reported)",
            "FY22 Q1 - FY26 Q3",
            f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_net_rev}:{last_h_col}{r_net_rev}-'02_Historical_Actuals'!{first_h_col}{r_rep_rev}:{last_h_col}{r_rep_rev}))",
        ),
        (
            "Historical GAAP PTI Tie (Derived vs. SEC Reported)",
            "FY22 Q1 - FY26 Q3",
            f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_pti}:{last_h_col}{r_pti}-'02_Historical_Actuals'!{first_h_col}{r_rep_pti}:{last_h_col}{r_rep_pti}))",
        ),
        (
            "Historical GAAP Net Income Tie (Derived vs. SEC Reported)",
            "FY22 Q1 - FY26 Q3",
            f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{first_h_col}{r_ni}:{last_h_col}{r_ni}-'02_Historical_Actuals'!{first_h_col}{r_rep_ni}:{last_h_col}{r_rep_ni}))",
        ),
        (
            "Forecast GAAP Revenue Tie (NII + NIR - NET_REV)",
            "04_Model_Forecast Block 1",
            f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{fcst_map['B1_ROW_NII']}:L{fcst_map['B1_ROW_NII']}+'04_Model_Forecast'!C{fcst_map['B1_ROW_NIR']}:L{fcst_map['B1_ROW_NIR']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_NET_REV']}:L{fcst_map['B1_ROW_NET_REV']}))",
        ),
        (
            "Forecast GAAP Net Income Tie (PTI - TAX - NET_INC)",
            "04_Model_Forecast Block 1",
            f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{fcst_map['B1_ROW_PTI']}:L{fcst_map['B1_ROW_PTI']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_TAX']}:L{fcst_map['B1_ROW_TAX']}-'04_Model_Forecast'!C{fcst_map['B1_ROW_NET_INC']}:L{fcst_map['B1_ROW_NET_INC']}))",
        ),
        (
            "Variance Bridge Quarterly & Full-Year Reconciliation",
            "05_Variance_Bridge (Q1-Q4 & FY25)",
            f"=SUMPRODUCT(ABS('05_Variance_Bridge'!C{bridge_rows['BRIDGE_DIFF']}:G{bridge_rows['BRIDGE_DIFF']}))",
        ),
    ]

    for i, (cat, scope, resid_expr) in enumerate(checks):
        r = 5 + i
        ws.cell(row=r, column=1, value=cat).font = FONT_FORMULA
        ws.cell(row=r, column=2, value=scope).font = FONT_FORMULA
        c_res = ws.cell(row=r, column=3, value=resid_expr)
        c_res.font = FONT_LINK
        c_res.number_format = FMT_CCY
        c_st = ws.cell(row=r, column=4, value=f'=IF(ABS(C{r})<1.5,"PASS","FAIL")')
        c_st.font = FONT_FORMULA_BOLD
        c_st.fill = FILL_PASS
        c_st.alignment = Alignment(horizontal="center")

    # Overall status row
    tot_r = 5 + len(checks) + 1
    ws.cell(row=tot_r, column=1, value="OVERALL MODEL AUDIT STATUS").font = FONT_FORMULA_BOLD
    ws.cell(row=tot_r, column=2, value="All Checks").font = FONT_FORMULA_BOLD
    c_all = ws.cell(
        row=tot_r,
        column=4,
        value=f'=IF(COUNTIF(D5:D{5 + len(checks) - 1},"FAIL")=0,"PASS","FAIL")',
    )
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
        cmd = [
            soffice,
            "--headless",
            "--convert-to",
            "xlsx",
            "--outdir",
            tmp_dir,
            str(xlsx_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        recalc_file = Path(tmp_dir) / xlsx_path.name
        if res.returncode != 0 or not recalc_file.exists():
            print(f"WARNING: LibreOffice recalc failed ({res.returncode}): {res.stderr}")
            return False
        shutil.copy2(recalc_file, xlsx_path)
    return True


def _suppress_benign_excel_warnings(xlsx_path: Path) -> None:
    """Suppress Excel green-triangle layout warnings (omits-cells / inconsistent-formula).

    Leaves evalError enabled so real #REF!/#DIV/0!/#VALUE! errors are never hidden.
    """
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ET.register_namespace("", ns)
    insert_before_tags = {
        f"{{{ns}}}drawing",
        f"{{{ns}}}legacyDrawing",
        f"{{{ns}}}extLst",
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_zip = Path(tmp_dir) / xlsx_path.name
        with zipfile.ZipFile(xlsx_path, "r") as zin, zipfile.ZipFile(
            tmp_zip, "w", compression=zipfile.ZIP_DEFLATED
        ) as zout:
            for item in zin.infolist():
                raw = zin.read(item.filename)
                if item.filename.startswith("xl/worksheets/sheet") and item.filename.endswith(".xml"):
                    root = ET.fromstring(raw)
                    # Remove any existing ignoredErrors element
                    for old in list(root.findall(f"{{{ns}}}ignoredErrors")):
                        root.remove(old)

                    ig_errors = ET.Element(f"{{{ns}}}ignoredErrors")
                    ET.SubElement(
                        ig_errors,
                        f"{{{ns}}}ignoredError",
                        {
                            "sqref": "A1:Z200",
                            "formula": "1",
                            "formulaRange": "1",
                            "numberStoredAsText": "1",
                        },
                    )
                    insert_idx = len(root)
                    for idx, child in enumerate(root):
                        if child.tag in insert_before_tags:
                            insert_idx = idx
                            break
                    root.insert(insert_idx, ig_errors)
                    raw = ET.tostring(root, encoding="utf-8", xml_declaration=True)
                zout.writestr(item, raw)
        shutil.copy2(tmp_zip, xlsx_path)


def build_workbook(
    db_path: Path | str = DB_PATH, out_path: Path | str = OUTPUT_XLSX
) -> tuple[Path, bool]:
    """Build and recalculate the 6-tab institutional FP&A Excel workbook."""
    data = _load_workbook_inputs(db_path)
    wb = openpyxl.Workbook()
    # Remove default sheet after creating custom tabs
    default_ws = wb.active

    hist_map = _build_historical_tab(wb, data["hist"])
    refs = _build_drivers_tab(wb, data)
    fcst_map = _build_forecast_tab(wb, hist_map, refs)
    bridge_rows = _build_variance_bridge_tab(wb, hist_map, fcst_map)
    _build_exec_summary_tab(wb, hist_map, fcst_map, bridge_rows)
    _build_checks_tab(wb, data["hist"], hist_map, fcst_map, bridge_rows)

    wb.remove(default_ws)
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_file)

    recalc_ok = recalculate_with_libreoffice(out_file)
    _suppress_benign_excel_warnings(out_file)
    return out_file, recalc_ok


if __name__ == "__main__":
    out_file, recalc_ok = build_workbook()
    size_kb = out_file.stat().st_size / 1024.0
    print(f"Built Excel workbook: {out_file} ({size_kb:.1f} KB)")
    print(f"LibreOffice headless recalculation: {'SUCCEEDED' if recalc_ok else 'SKIPPED/FAILED'}")
