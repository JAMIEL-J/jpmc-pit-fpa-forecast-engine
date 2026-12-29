"""Point-in-time integrity, forecast GAAP ties, and variance bridge tests (JPM & GS)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import duckdb
import pytest

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
GAAP_TOLERANCE_M = 0.05
BRIDGE_TOLERANCE_M = 0.50
ENTITIES = ("JPM", "GS", "MS")


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_fy25_blind_backtest_pit_cutoff(entity_id: str) -> None:
    """FY25_BLIND_BACKTEST must use cutoff 2024-12-31 with zero look-ahead filings."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        cutoffs = con.execute(
            """
            SELECT DISTINCT cutoff_date
            FROM forecast_runs
            WHERE run_id = 'FY25_BLIND_BACKTEST' AND entity_id = ?;
            """,
            [entity_id],
        ).fetchall()
        max_pit_filing = con.execute(
            "SELECT MAX(filing_date) FROM v_pit_2024_12_31 WHERE entity_id = ?;",
            [entity_id],
        ).fetchone()[0]

    assert cutoffs == [(date(2024, 12, 31),)]
    assert max_pit_filing <= date(2024, 12, 31)


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_fy26_rolling_only_forecasts_q4(entity_id: str) -> None:
    """FY26_9P3_ROLLING must only forecast Q4 FY26 (2026-12-31) for each entity."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        periods = con.execute(
            """
            SELECT DISTINCT target_period
            FROM forecast_runs
            WHERE run_id = 'FY26_9P3_ROLLING' AND entity_id = ?;
            """,
            [entity_id],
        ).fetchall()
    assert periods == [(date(2026, 12, 31),)]


def test_forecast_runs_gaap_identities() -> None:
    """Every (run_id, entity_id, scenario, target_period) in forecast_runs must tie."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        df = con.execute(
            """
            SELECT run_id, entity_id, scenario, target_period, metric_id, forecast_usd_m
            FROM forecast_runs;
            """
        ).df()

    piv = df.pivot(
        index=["run_id", "entity_id", "scenario", "target_period"],
        columns="metric_id",
        values="forecast_usd_m",
    )
    assert not piv.empty
    assert set(piv.index.get_level_values("entity_id")) == set(ENTITIES)
    for idx, row in piv.iterrows():
        assert abs((row["NII"] + row["NIR"]) - row["NET_REV"]) <= GAAP_TOLERANCE_M, idx
        assert abs((row["NIE_COMP"] + row["NIE_OTHER"]) - row["NIE"]) <= GAAP_TOLERANCE_M, idx
        assert abs((row["NET_REV"] - row["NIE"]) - row["PPNR"]) <= GAAP_TOLERANCE_M, idx
        assert abs((row["NET_REV"] - row["NIE"] - row["PCL"]) - row["PTI"]) <= GAAP_TOLERANCE_M, idx
        assert abs((row["PTI"] - row["TAX"]) - row["NET_INC"]) <= GAAP_TOLERANCE_M, idx


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_variance_bridge_reconciles_to_net_income(entity_id: str) -> None:
    """variance_bridge must reconcile to Actual - Forecast Net Income within $0.5M."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            WITH bridge_q AS (
                SELECT period_end, SUM(net_inc_impact_m) AS bridge_sum
                FROM variance_bridge
                WHERE run_id = 'FY25_BLIND_BACKTEST'
                  AND entity_id = ?
                  AND scenario = 'BASE'
                GROUP BY period_end
            ),
            fcst_ni AS (
                SELECT target_period AS period_end, forecast_usd_m AS fcst_ni
                FROM forecast_runs
                WHERE run_id = 'FY25_BLIND_BACKTEST'
                  AND entity_id = ?
                  AND scenario = 'BASE'
                  AND metric_id = 'NET_INC'
            ),
            act_ni AS (
                SELECT period_end, value_usd_m AS act_ni
                FROM v_pit_2026_10_31
                WHERE entity_id = ?
                  AND segment = 'CONSOLIDATED'
                  AND fiscal_year = 2025
                  AND metric_id = 'NET_INC'
            )
            SELECT
                b.period_end,
                b.bridge_sum,
                a.act_ni - f.fcst_ni AS ni_miss
            FROM bridge_q b
            JOIN fcst_ni f USING (period_end)
            JOIN act_ni a USING (period_end)
            ORDER BY b.period_end;
            """,
            [entity_id, entity_id, entity_id],
        ).fetchall()

    assert len(rows) == 4
    total_bridge = 0.0
    total_miss = 0.0
    for period_end, bridge_sum, ni_miss in rows:
        assert abs(bridge_sum - ni_miss) <= BRIDGE_TOLERANCE_M, (
            f"[{entity_id}] {period_end}: bridge={bridge_sum:+.2f}M vs miss={ni_miss:+.2f}M"
        )
        total_bridge += bridge_sum
        total_miss += ni_miss

    assert abs(total_bridge - total_miss) <= BRIDGE_TOLERANCE_M
