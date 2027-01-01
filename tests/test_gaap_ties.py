"""GAAP arithmetic and macro data completeness tests for JPM, GS, and MS."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD, EXPECTED_QUARTERS

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
TOLERANCE_USD_M = 1.5
REQUIRED_FRED_SERIES = ("DFF", "UNRATE")
REQUIRED_METRICS = {"NII", "NIR", "NET_REV", "NIE", "NIE_COMP", "PCL", "PTI", "TAX", "NET_INC"}
ENTITIES = ("JPM", "BAC", "C", "WFC", "GS", "MS")


def _pivot_quarters_strict(
    rows: list[tuple[object, str, float]], label: str
) -> dict[str, dict[str, float]]:
    """Group rows into quarters and FAIL if any quarter is missing required metrics."""
    by_period: dict[str, dict[str, float]] = {}
    for period_end, metric_id, val in rows:
        assert val is not None, f"[{label}] NULL value for {period_end} {metric_id}"
        by_period.setdefault(str(period_end), {})[metric_id] = float(val)

    for p, metrics in sorted(by_period.items()):
        missing = REQUIRED_METRICS - set(metrics.keys())
        assert not missing, f"[{label}] {p} missing metrics: {sorted(missing)}"

    return dict(sorted(by_period.items()))


def _assert_gaap_ties(quarters: dict[str, dict[str, float]], label: str) -> None:
    """Assert core banking P&L identities within $1.5M rounding tolerance."""
    assert quarters, f"No quarters found in {label}"
    for period, m in quarters.items():
        rev_diff = (m["NII"] + m["NIR"]) - m["NET_REV"]
        assert abs(rev_diff) <= TOLERANCE_USD_M, (
            f"[{label}] {period}: NII + NIR != NET_REV (diff={rev_diff:+.2f}M)"
        )

        pti_diff = (m["NET_REV"] - m["NIE"] - m["PCL"]) - m["PTI"]
        assert abs(pti_diff) <= TOLERANCE_USD_M, (
            f"[{label}] {period}: NET_REV - NIE - PCL != PTI (diff={pti_diff:+.2f}M)"
        )

        ni_diff = (m["PTI"] - m["TAX"]) - m["NET_INC"]
        assert abs(ni_diff) <= TOLERANCE_USD_M, (
            f"[{label}] {period}: PTI - TAX != NET_INC (diff={ni_diff:+.2f}M)"
        )


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_pit_2024_12_31_complete_and_ties(entity_id: str) -> None:
    """All 11 quarters visible <= 2024-12-31 must be complete (no dropped PCL) and tie."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m
            FROM v_pit_2024_12_31
            WHERE entity_id = ? AND segment = 'CONSOLIDATED';
            """,
            [entity_id],
        ).fetchall()
    quarters = _pivot_quarters_strict(rows, f"v_pit_2024_12_31[{entity_id}]")
    assert len(quarters) == 11
    _assert_gaap_ties(quarters, f"v_pit_2024_12_31[{entity_id}]")


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_pit_2026_11_06_gaap_ties(entity_id: str) -> None:
    """All quarters visible as of CURRENT_CUTOFF_DATE must be complete and tie under US GAAP."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m
            FROM v_pit_latest
            WHERE entity_id = ? AND segment = 'CONSOLIDATED';
            """,
            [entity_id],
        ).fetchall()
    quarters = _pivot_quarters_strict(rows, f"v_pit_latest[{entity_id}]")
    assert len(quarters) == EXPECTED_QUARTERS
    _assert_gaap_ties(quarters, f"v_pit_latest[{entity_id}]")


@pytest.mark.parametrize("entity_id", ENTITIES + ("HSBC", "STAN", "BCS", "NWG", "LYG"))
def test_standalone_quarter_net_rev_magnitude(entity_id: str) -> None:
    """Guard against 9M/12M YTD leakage into standalone quarters (e.g., C6, STAN C8)."""
    import statistics

    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, filing_date, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ?
              AND segment = 'CONSOLIDATED'
              AND metric_id = 'NET_REV'
            ORDER BY period_end, filing_date;
            """,
            [entity_id],
        ).fetchall()
    assert rows
    med_rev = statistics.median(float(v) for _p, _f, v in rows)
    assert med_rev > 0
    for p_end, f_date, val in rows:
        ratio = float(val) / med_rev
        assert 0.35 <= ratio <= 2.0, (
            f"[{entity_id}] {p_end} (filed {f_date}) NET_REV=${val:,.1f}M is "
            f"{ratio:.2f}x median (${med_rev:,.1f}M) — possible YTD/9M leakage!"
        )


def test_fred_macro_series_active_and_populated() -> None:
    """raw_fred_macro must have DFF/UNRATE with 3 obs/qtr (except Oct 2025 BLS shutdown)."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        series = {
            r[0]
            for r in con.execute("SELECT DISTINCT series_id FROM raw_fred_macro;").fetchall()
        }
        q_counts = con.execute(
            f"""
            SELECT CAST(DATE_TRUNC('quarter', obs_date) AS VARCHAR) AS qtr, COUNT(*) AS cnt
            FROM raw_fred_macro
            WHERE series_id = 'UNRATE'
              AND release_date = DATE '{CURRENT_CUTOFF_DATE}'
              AND obs_date <= DATE '{CURRENT_MAX_PERIOD}'
            GROUP BY 1
            ORDER BY 1;
            """
        ).fetchall()
    assert series == set(REQUIRED_FRED_SERIES)
    for qtr, cnt in q_counts:
        if qtr.startswith("2025-10-01"):
            # BLS canceled the Oct 2025 CPS household survey during the 43-day shutdown
            assert cnt == 2
        else:
            assert cnt == 3, f"Unexpected UNRATE count for {qtr}: {cnt}"
