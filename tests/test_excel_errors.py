"""Verify Excel workbook structure, live formula anchors, Python parity, and zero errors."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import openpyxl

ROOT = Path(__file__).resolve().parent.parent
XLSX_PATH = ROOT / "output" / "JPMC_FY25_FY26_FPA_Model.xlsx"
DB_PATH = ROOT / "output" / "jpmc_fpa.duckdb"
REQUIRED_TABS = [
    "01_Exec_Summary",
    "02_Historical_Actuals",
    "03_Drivers_Assumptions",
    "04_Model_Forecast",
    "05_Variance_Bridge",
    "06_Checks",
]
ERROR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!")
PARITY_TOLERANCE_M = 1.0


def test_required_tabs_and_live_formulas() -> None:
    """Assert all 6 tabs exist and drivers/forecast/bridge/checks use live formulas."""
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=False)
    assert wb.sheetnames == REQUIRED_TABS

    ws_drv = wb["03_Drivers_Assumptions"]
    for row in range(25, 38):
        for col in (2, 3):
            val = ws_drv.cell(row=row, column=col).value
            assert isinstance(val, str) and val.startswith("="), (
                f"03_Drivers_Assumptions!R{row}C{col} is pasted instead of live formula: {val!r}"
            )
            assert "_xlfn." not in val

    ws_fcst = wb["04_Model_Forecast"]
    for row in list(range(5, 17)) + list(range(21, 33)):
        for col in range(3, 13):
            val = ws_fcst.cell(row=row, column=col).value
            assert isinstance(val, str) and val.startswith("="), (
                f"04_Model_Forecast!R{row}C{col} is not a formula: {val!r}"
            )
            assert "_xlfn." not in val

    ws_bridge = wb["05_Variance_Bridge"]
    for row in range(6, 39):
        val = ws_bridge.cell(row=row, column=3).value
        if val is not None:
            assert isinstance(val, str) and val.startswith("="), (
                f"05_Variance_Bridge!C{row} is not a formula: {val!r}"
            )
            assert "_xlfn." not in val

    ws_chk = wb["06_Checks"]
    for row in range(5, 17):
        val = ws_chk.cell(row=row, column=4).value
        assert isinstance(val, str) and val.startswith("=IF(ISERROR("), (
            f"06_Checks!D{row} missing hardened ISERROR IF formula: {val!r}"
        )


def test_zero_excel_errors_and_passing_audit_checks() -> None:
    """Assert zero Excel error tokens across all cells and PASS on all 12 06_Checks."""
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    for err in ERROR_TOKENS:
                        assert err not in val, f"Found {err} in {name}: {val!r}"

    ws_chk = wb["06_Checks"]
    statuses = [ws_chk.cell(row=r, column=4).value for r in range(5, 17)]
    assert all(s == "PASS" for s in statuses), f"Audit check failed: {statuses}"
    assert ws_chk.cell(row=18, column=4).value == "PASS"

    # H8 guard: FY22 & FY23 annual CORE_NET_INC_V24 must be > 0 (not zeroed out)
    ws_hist = wb["02_Historical_Actuals"]
    assert float(ws_hist["V48"].value) > 0
    assert float(ws_hist["W48"].value) > 0


def test_excel_matches_python_within_1m() -> None:
    """Every forecast line on 04_Model_Forecast & 05_Variance_Bridge must match DuckDB."""
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    ws_fcst = wb["04_Model_Forecast"]
    ws_bridge = wb["05_Variance_Bridge"]

    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT run_id, scenario, target_period, metric_id, forecast_usd_m
            FROM forecast_runs
            WHERE entity_id = 'JPM';
            """
        ).fetchall()
        bridge_db = dict(
            con.execute(
                """
                SELECT component, SUM(net_inc_impact_m)
                FROM variance_bridge
                WHERE run_id = 'FY25_PSEUDO_OOS' AND entity_id = 'JPM' AND scenario = 'BASE'
                GROUP BY component;
                """
            ).fetchall()
        )

    db_vals = {
        (run_id, scen, tgt, mid): float(val) for run_id, scen, tgt, mid, val in rows
    }

    col_targets = [
        (3, "FY25_PSEUDO_OOS", "BASE", date(2025, 3, 31)),
        (4, "FY25_PSEUDO_OOS", "BASE", date(2025, 6, 30)),
        (5, "FY25_PSEUDO_OOS", "BASE", date(2025, 9, 30)),
        (6, "FY25_PSEUDO_OOS", "BASE", date(2025, 12, 31)),
        (8, "FY26_9P3_ROLLING", "BEAR", date(2026, 12, 31)),
        (9, "FY26_9P3_ROLLING", "BASE", date(2026, 12, 31)),
        (10, "FY26_9P3_ROLLING", "BULL", date(2026, 12, 31)),
    ]

    for row_idx in range(21, 32):
        metric_id = ws_fcst.cell(row=row_idx, column=1).value
        for col_idx, run_id, scen, tgt in col_targets:
            xl_val = float(ws_fcst.cell(row=row_idx, column=col_idx).value)
            py_val = db_vals[(run_id, scen, tgt, metric_id)]
            assert abs(xl_val - py_val) <= PARITY_TOLERANCE_M, (
                f"Parity mismatch {run_id} {scen} {tgt} {metric_id}: "
                f"Excel={xl_val:,.2f} vs Python={py_val:,.2f}"
            )

    # Verify 05_Variance_Bridge annual components match DuckDB variance_bridge within $0.1M
    xl_bridge = {
        ws_bridge.cell(row=r, column=1).value: ws_bridge.cell(row=r, column=7).value
        for r in range(24, 34)
        if ws_bridge.cell(row=r, column=1).value
    }
    for comp, db_v in bridge_db.items():
        assert abs(float(xl_bridge[comp]) - float(db_v)) <= 0.1, (
            f"05_Variance_Bridge {comp} mismatch: Excel={xl_bridge[comp]} vs DB={db_v}"
        )
