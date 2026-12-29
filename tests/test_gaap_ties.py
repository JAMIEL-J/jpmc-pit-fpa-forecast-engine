"""GAAP arithmetic and macro data completeness tests for JPM and GS."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
TOLERANCE_USD_M = 1.5
REQUIRED_FRED_SERIES = ("DFF", "DGS10", "UNRATE", "CPIAUCSL")
REQUIRED_METRICS = {"NII", "NIR", "NET_REV", "NIE", "PCL", "PTI", "TAX", "NET_INC"}
ENTITIES = ("JPM", "GS", "MS")


def _pivot_quarters(rows: list[tuple[object, str, float]]) -> dict[str, dict[str, float]]:
    """Group (period_end, metric_id, value_usd_m) rows into complete quarters."""
    by_period: dict[str, dict[str, float]] = {}
    for period_end, metric_id, val in rows:
        by_period.setdefault(str(period_end), {})[metric_id] = float(val)
    return {
        p: metrics
        for p, metrics in sorted(by_period.items())
        if REQUIRED_METRICS.issubset(metrics.keys())
    }


def _assert_gaap_ties(quarters: dict[str, dict[str, float]], label: str) -> None:
    """Assert core banking P&L identities within $1.5M rounding tolerance."""
    assert quarters, f"No complete quarters found in {label}"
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
def test_pit_2026_10_31_gaap_ties(entity_id: str) -> None:
    """All complete quarters visible as of 2026-10-31 must tie under US GAAP."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m
            FROM v_pit_2026_10_31
            WHERE entity_id = ? AND segment = 'CONSOLIDATED';
            """,
            [entity_id],
        ).fetchall()
    quarters = _pivot_quarters(rows)
    _assert_gaap_ties(quarters, f"v_pit_2026_10_31[{entity_id}]")


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_all_raw_sec_quarters_gaap_ties(entity_id: str) -> None:
    """Every complete quarter in raw_sec_line_items (latest filing) must tie."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ? AND segment = 'CONSOLIDATED'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1;
            """,
            [entity_id],
        ).fetchall()
    quarters = _pivot_quarters(rows)
    _assert_gaap_ties(quarters, f"raw_sec_line_items[{entity_id}]")


def test_fred_macro_series_populated() -> None:
    """raw_fred_macro must contain rows for DFF, DGS10, UNRATE, and CPIAUCSL."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        counts = dict(
            con.execute(
                """
                SELECT series_id, COUNT(*)
                FROM raw_fred_macro
                GROUP BY series_id;
                """
            ).fetchall()
        )
    for series_id in REQUIRED_FRED_SERIES:
        assert counts.get(series_id, 0) > 0, f"Missing FRED rows for {series_id}"
