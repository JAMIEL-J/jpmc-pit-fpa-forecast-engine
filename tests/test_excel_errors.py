"""Verify Excel workbook structure, live formula auditability, and zero formula errors."""

from __future__ import annotations

from pathlib import Path

import openpyxl

XLSX_PATH = (
    Path(__file__).resolve().parent.parent / "output" / "JPMC_FY25_FY26_FPA_Model.xlsx"
)
REQUIRED_TABS = [
    "01_Exec_Summary",
    "02_Historical_Actuals",
    "03_Drivers_Assumptions",
    "04_Model_Forecast",
    "05_Variance_Bridge",
    "06_Checks",
]
ERROR_TOKENS = ("#REF!", "#DIV/0!", "#VALUE!", "#NAME?", "#N/A", "#NUM!")


def test_required_tabs_and_live_formulas() -> None:
    """Assert all 6 tabs exist and forecast/bridge/checks cells use live formulas."""
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=False)
    assert wb.sheetnames == REQUIRED_TABS

    # Check 04_Model_Forecast numeric cells are formulas (start with '=') and no _xlfn.
    ws_fcst = wb["04_Model_Forecast"]
    for row in list(range(5, 17)) + list(range(21, 33)):
        for col in range(3, 13):
            val = ws_fcst.cell(row=row, column=col).value
            assert isinstance(val, str) and val.startswith("="), (
                f"04_Model_Forecast!R{row}C{col} is not a formula: {val!r}"
            )
            assert "_xlfn." not in val, f"Unsupported Excel function in {val!r}"

    # Check 05_Variance_Bridge numeric cells are formulas
    ws_bridge = wb["05_Variance_Bridge"]
    for row in range(6, 36):
        val = ws_bridge.cell(row=row, column=3).value
        if val is not None:
            assert isinstance(val, str) and val.startswith("="), (
                f"05_Variance_Bridge!C{row} is not a formula: {val!r}"
            )
            assert "_xlfn." not in val

    # Check 06_Checks status cells are formulas
    ws_chk = wb["06_Checks"]
    for row in range(5, 11):
        val = ws_chk.cell(row=row, column=4).value
        assert isinstance(val, str) and val.startswith("=IF("), (
            f"06_Checks!D{row} missing IF check formula: {val!r}"
        )


def test_zero_excel_errors_and_passing_audit_checks() -> None:
    """Assert zero Excel error tokens across all cells and PASS on 06_Checks."""
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    for name in wb.sheetnames:
        ws = wb[name]
        for row in ws.iter_rows(values_only=True):
            for val in row:
                if isinstance(val, str):
                    for err in ERROR_TOKENS:
                        assert err not in val, f"Found {err} in {name}: {val!r}"

    ws_chk = wb["06_Checks"]
    statuses = [ws_chk.cell(row=r, column=4).value for r in range(5, 11)]
    assert all(s == "PASS" for s in statuses), f"Audit check failed: {statuses}"
    assert ws_chk.cell(row=12, column=4).value == "PASS"
