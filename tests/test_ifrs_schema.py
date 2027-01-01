"""Verify long-format IFRS 9 CSV validation, DuckDB coverage, and regime warnings."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.ingest_ifrs_csv import REQUIRED_COLUMNS, ingest_ifrs_directory
from src.regime_map import comparison_warning

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
IFRS_ENTITIES = ("HSBC", "STAN")
TOL_M = 1.5


def _write_long_csv(path: Path, rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=REQUIRED_COLUMNS)
        w.writeheader()
        w.writerows(rows)


def _sample_period_rows(entity_id: str, pti: float = 9632.0, assoc: float = 666.0) -> list[dict[str, object]]:
    metrics = [
        ("NII", 9307.0),
        ("NIR", 9313.0),
        ("NET_REV", 18620.0),
        ("NIE", 8822.0),
        ("PCL", 832.0),
        ("ASSOCIATES_JV", assoc),
        ("PTI", pti),
        ("TAX", 2061.0),
        ("NET_INC", pti - 2061.0),
    ]
    return [
        {
            "entity_id": entity_id,
            "accounting_regime": "IFRS_9",
            "currency": "USD",
            "period_end": "2026-09-30",
            "fiscal_year": 2026,
            "fiscal_quarter": 3,
            "filing_date": "2026-10-27",
            "metric_id": mid,
            "value_m": val,
            "source_url": "https://example.org/datapack.xlsx",
            "ecl_stage_note": "test row",
        }
        for mid, val in metrics
    ]


def test_ifrs_rejects_broken_pti_bridge(tmp_path: Path) -> None:
    """Ingestor must raise ValueError when bridged PTI diverges by > $1.5M."""
    _write_long_csv(tmp_path / "bad.csv", _sample_period_rows("HSBC", pti=9999.0, assoc=666.0))
    with pytest.raises(ValueError, match="PTI"):
        ingest_ifrs_directory(ifrs_dir=tmp_path, db_path=tmp_path / "test.duckdb")


def test_ifrs_accepts_valid_tied_rows_and_skips_empty(tmp_path: Path) -> None:
    """Valid long-format rows with ASSOCIATES_JV tie cleanly; empty templates are skipped."""
    _write_long_csv(tmp_path / "hsbc.csv", _sample_period_rows("HSBC", pti=9632.0, assoc=666.0))
    _write_long_csv(tmp_path / "bcs.csv", [])
    n_rows, summary = ingest_ifrs_directory(ifrs_dir=tmp_path, db_path=tmp_path / "test.duckdb")
    assert n_rows == 9
    assert "HSBC" in summary
    assert "BCS" not in summary


@pytest.mark.parametrize("entity_id", IFRS_ENTITIES)
def test_ifrs_entities_complete_and_tied_in_duckdb(entity_id: str) -> None:
    """HSBC and STAN must have all 19 quarters (2022-03-31..2026-09-30) tied <= $1.5M."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ? AND accounting_std = 'IFRS_9';
            """,
            [entity_id],
        ).fetchall()

    by_p: dict[str, dict[str, float]] = {}
    for p_end, mid, val in rows:
        by_p.setdefault(str(p_end), {})[mid] = float(val)

    assert len(by_p) == 19, f"[{entity_id}] expected 19 quarters, got {len(by_p)}"
    for p_end, m in sorted(by_p.items()):
        assert abs((m["NII"] + m["NIR"]) - m["NET_REV"]) <= TOL_M, f"[{entity_id}] {p_end} REV"
        bridged = (
            m["NET_REV"]
            - m["NIE"]
            - m["PCL"]
            - m.get("OTHER_IMPAIRMENT", 0.0)
            + m.get("ASSOCIATES_JV", 0.0)
        )
        assert abs(bridged - m["PTI"]) <= TOL_M, f"[{entity_id}] {p_end} PTI"
        assert abs((m["PTI"] - m["TAX"]) - m["NET_INC"]) <= TOL_M, f"[{entity_id}] {p_end} NI"


def test_regime_comparison_warning() -> None:
    """Comparing US_GAAP and IFRS must surface an explicit CECL vs. IFRS 9 warning."""
    warning = comparison_warning("US_GAAP", "IFRS")
    assert warning is not None
    assert "CECL" in warning and "IFRS 9" in warning


@pytest.mark.parametrize("entity_id", ("HSBC", "STAN", "BCS", "NWG", "LYG"))
def test_ifrs_excel_and_bridge_parity(entity_id: str) -> None:
    """HSBC & STAN workbooks must have 0 errors, 12/12 PASS checks, and match DuckDB within $0.5M."""
    from datetime import date
    import openpyxl

    root = Path(__file__).resolve().parent.parent
    wb = openpyxl.load_workbook(root / "output" / f"{entity_id}_FY25_FY26_FPA_Model.xlsx", data_only=True)
    ws_chk = wb["06_Checks"]
    statuses = [ws_chk.cell(row=r, column=4).value for r in range(5, 17)]
    assert all(s == "PASS" for s in statuses), f"[{entity_id}] checks failed: {statuses}"
    assert ws_chk.cell(row=18, column=4).value == "PASS"

    ws_f = wb["04_Model_Forecast"]
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        db = {
            (r, s, t, m): float(v)
            for r, s, t, m, v in con.execute(
                "SELECT run_id, scenario, target_period, metric_id, forecast_usd_m FROM forecast_runs WHERE entity_id=?;",
                [entity_id],
            ).fetchall()
        }
    cols = [
        (3, "FY25_PSEUDO_OOS", "BASE", date(2025, 3, 31)),
        (4, "FY25_PSEUDO_OOS", "BASE", date(2025, 6, 30)),
        (5, "FY25_PSEUDO_OOS", "BASE", date(2025, 9, 30)),
        (6, "FY25_PSEUDO_OOS", "BASE", date(2025, 12, 31)),
        (8, "FY26_9P3_ROLLING", "BEAR", date(2026, 12, 31)),
        (9, "FY26_9P3_ROLLING", "BASE", date(2026, 12, 31)),
        (10, "FY26_9P3_ROLLING", "BULL", date(2026, 12, 31)),
    ]
    for row_idx, mid in ((26, "PCL"), (29, "PTI"), (31, "NET_INC")):
        for col_idx, run_id, scen, tgt in cols:
            xl_v = float(ws_f.cell(row=row_idx, column=col_idx).value)
            py_v = db[(run_id, scen, tgt, mid)]
            assert abs(xl_v - py_v) <= 0.5, f"[{entity_id}] {run_id} {scen} {tgt} {mid}: xl={xl_v} py={py_v}"


@pytest.mark.parametrize("entity_id,expected_is_qtrs", [("BCS", 19), ("NWG", 19), ("LYG", 19)])
def test_gbp_ifrs_native_ties_and_fx_translation(entity_id: str, expected_is_qtrs: int) -> None:
    """BCS, NWG, and LYG CSVs must tie <= £1.5M natively and populate FX-translated USD rows in DuckDB."""
    csv_path = Path(__file__).resolve().parent.parent / "data" / "ifrs" / f"{entity_id.lower()}_quarterly.csv"
    assert csv_path.exists()
    is_by_p: dict[str, dict[str, float]] = {}
    bs_by_p: dict[str, dict[str, float]] = {}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            assert row["currency"] == "GBP"
            mid = row["metric_id"]
            val = float(row["value_m"])
            if mid in ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_LOANS", "TOTAL_DEPOSITS", "TOTAL_EQUITY", "CET1_RATIO"):
                bs_by_p.setdefault(row["period_end"], {})[mid] = val
            else:
                is_by_p.setdefault(row["period_end"], {})[mid] = val

    assert len(is_by_p) == expected_is_qtrs
    for p_end, m in sorted(is_by_p.items()):
        assert abs((m["NII"] + m["NIR"]) - m["NET_REV"]) <= TOL_M, f"[{entity_id}] {p_end} REV"
        br = m["NET_REV"] - m["NIE"] - m["PCL"] - m.get("OTHER_IMPAIRMENT", 0.0) + m.get("ASSOCIATES_JV", 0.0)
        assert abs(br - m["PTI"]) <= TOL_M, f"[{entity_id}] {p_end} PTI"
        assert abs((m["PTI"] - m["TAX"]) - m["NET_INC"]) <= TOL_M, f"[{entity_id}] {p_end} NI"

    for p_end, bm in sorted(bs_by_p.items()):
        if all(k in bm for k in ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY")):
            assert abs(bm["TOTAL_ASSETS"] - (bm["TOTAL_LIABILITIES"] + bm["TOTAL_EQUITY"])) <= 5.0
        if "CET1_RATIO" in bm:
            assert 0.05 <= bm["CET1_RATIO"] <= 0.30

    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        n_fx = con.execute("SELECT COUNT(*) FROM raw_fx_rates WHERE pair='DEXUSUK';").fetchone()[0]
        assert n_fx >= 19
        n_usd = con.execute(
            "SELECT COUNT(DISTINCT period_end) FROM raw_sec_line_items WHERE entity_id=? AND reporting_ccy='GBP';",
            [entity_id],
        ).fetchone()[0]
        assert n_usd == expected_is_qtrs
