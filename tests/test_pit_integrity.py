"""Point-in-time integrity, monotonic stress, forecast GAAP ties, and variance bridge tests."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
GAAP_TOLERANCE_M = 0.05
BRIDGE_TOLERANCE_M = 0.50
ENTITIES = ("JPM", "BAC", "C", "WFC", "GS", "MS")


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_fy25_pseudo_oos_pit_cutoff(entity_id: str) -> None:
    """FY25_PSEUDO_OOS must use cutoff 2024-12-31 with zero look-ahead filings."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        cutoffs = con.execute(
            """
            SELECT DISTINCT cutoff_date
            FROM forecast_runs
            WHERE run_id = 'FY25_PSEUDO_OOS' AND entity_id = ?;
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
    """FY26_9P3_ROLLING must only forecast Q4 FY26 (2026-12-31) with cutoff 2026-11-06."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT DISTINCT target_period, cutoff_date
            FROM forecast_runs
            WHERE run_id = 'FY26_9P3_ROLLING' AND entity_id = ?;
            """,
            [entity_id],
        ).fetchall()
        max_pit_filing = con.execute(
            "SELECT MAX(filing_date) FROM v_pit_latest WHERE entity_id = ?;",
            [entity_id],
        ).fetchone()[0]

    assert rows == [(date(2026, 12, 31), date.fromisoformat(CURRENT_CUTOFF_DATE))]
    assert max_pit_filing <= date.fromisoformat(CURRENT_CUTOFF_DATE)


def test_forecast_runs_gaap_identities_and_monotonic_stress() -> None:
    """Every US GAAP row in forecast_runs must tie under GAAP and maintain BEAR >= BASE >= BULL on PCL."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        df = con.execute(
            """
            SELECT run_id, entity_id, scenario, target_period, metric_id, forecast_usd_m
            FROM forecast_runs
            WHERE entity_id IN ('JPM', 'BAC', 'C', 'WFC', 'GS', 'MS');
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

    # Monotonic credit stress & no recessionary credit-loss gains: PCL_BEAR > 0 and BEAR >= BASE >= BULL
    pcl_piv = piv["PCL"].unstack("scenario")
    for idx, row in pcl_piv.iterrows():
        assert row["BEAR"] > 0, f"Recession scenario booked credit gain at {idx}: BEAR={row['BEAR']}"
        assert row["BEAR"] >= row["BASE"] >= row["BULL"], (
            f"Inverted credit stress at {idx}: BEAR={row['BEAR']}, BASE={row['BASE']}, BULL={row['BULL']}"
        )


@pytest.mark.parametrize("entity_id", ("HSBC", "STAN", "BCS", "NWG", "LYG"))
def test_ifrs_monotonic_credit_stress(entity_id: str) -> None:
    """IFRS 9 entities must also preserve PCL_BEAR > 0 and BEAR >= BASE >= BULL."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        df = con.execute(
            """
            SELECT run_id, scenario, target_period, forecast_usd_m
            FROM forecast_runs
            WHERE entity_id = ? AND metric_id = 'PCL';
            """,
            [entity_id],
        ).df()
    assert not df.empty
    pcl_piv = df.pivot(index=["run_id", "target_period"], columns="scenario", values="forecast_usd_m")
    for idx, row in pcl_piv.iterrows():
        assert row["BEAR"] > 0, f"[{entity_id}] Recession scenario booked credit gain at {idx}: BEAR={row['BEAR']}"
        assert row["BEAR"] >= row["BASE"] >= row["BULL"], (
            f"[{entity_id}] Inverted credit stress at {idx}: BEAR={row['BEAR']}, BASE={row['BASE']}, BULL={row['BULL']}"
        )


def test_non_contiguous_quarter_raises(tmp_path: Path) -> None:
    """Deleting a middle quarter (Q2'24) must raise ValueError rather than silently skipping."""
    import shutil
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.model_engine import _forecast_quarters

    mut_db = tmp_path / "mut.duckdb"
    shutil.copy2(DB_PATH, mut_db)
    with duckdb.connect(str(mut_db)) as con:
        con.execute("DELETE FROM raw_sec_line_items WHERE entity_id='JPM' AND period_end = DATE '2024-06-30';")

    with pytest.raises(ValueError, match="Non-contiguous quarters"):
        _forecast_quarters("FY25_PSEUDO_OOS", "JPM", "2024-12-31", [(date(2025, 3, 31), 1)], db_path=mut_db)


def test_latest_quarter_deletion_raises(tmp_path: Path) -> None:
    """Deleting the latest pre-cutoff quarter (Q3'24) must raise ValueError."""
    import shutil
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.model_engine import _forecast_quarters

    mut_db = tmp_path / "mut_end.duckdb"
    shutil.copy2(DB_PATH, mut_db)
    with duckdb.connect(str(mut_db)) as con:
        con.execute("DELETE FROM raw_sec_line_items WHERE entity_id='JPM' AND period_end = DATE '2024-09-30';")

    with pytest.raises(ValueError, match="Missing latest quarter"):
        _forecast_quarters("FY25_PSEUDO_OOS", "JPM", "2024-12-31", [(date(2025, 3, 31), 1)], db_path=mut_db)


def test_excel_v24_isolated_from_post_2024_restatements(tmp_path: Path) -> None:
    """A synthetic 2026-06-01 restatement of Q3'24 must not alter Excel hist24 inputs."""
    import shutil
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from src.build_excel import _load_workbook_inputs

    mut_db = tmp_path / "mut_leak.duckdb"
    shutil.copy2(DB_PATH, mut_db)
    with duckdb.connect(str(mut_db)) as con:
        con.execute(
            """
            INSERT INTO raw_sec_line_items VALUES (
                'JPM', 'US_GAAP', 'USD', 'NII', 'Net Interest Income', 'CONSOLIDATED',
                DATE '2024-09-30', 2024, 3, 99999.0, '10-Q/A', DATE '2026-06-01', 'https://example.com'
            );
            """
        )
    data = _load_workbook_inputs(mut_db)
    q3_24_v24 = data["hist24"][data["hist24"]["period_end"].astype(str).str.startswith("2024-09-30")]["NII"].iloc[0]
    assert float(q3_24_v24) < 30000.0


@pytest.mark.parametrize("entity_id", ENTITIES)
def test_variance_bridge_reconciles_to_net_income(entity_id: str) -> None:
    """variance_bridge must reconcile to Actual - Forecast Net Income within $0.5M."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            WITH bridge_q AS (
                SELECT period_end, SUM(net_inc_impact_m) AS bridge_sum
                FROM variance_bridge
                WHERE run_id = 'FY25_PSEUDO_OOS'
                  AND entity_id = ?
                  AND scenario = 'BASE'
                GROUP BY period_end
            ),
            fcst_ni AS (
                SELECT target_period AS period_end, forecast_usd_m AS fcst_ni
                FROM forecast_runs
                WHERE run_id = 'FY25_PSEUDO_OOS'
                  AND entity_id = ?
                  AND scenario = 'BASE'
                  AND metric_id = 'NET_INC'
            ),
            act_ni AS (
                SELECT period_end, value_usd_m AS act_ni
                FROM v_pit_latest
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


def test_no_gs_q4_2024_splice_row() -> None:
    """C3/H5 guard: GS 2024-12-31 must not contain pre-reclass NII ($1,583.0M) or NIR ($12,286.0M) splice rows."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        bad_nii = con.execute(
            """
            SELECT COUNT(*)
            FROM raw_sec_line_items
            WHERE entity_id = 'GS'
              AND period_end = DATE '2024-12-31'
              AND metric_id = 'NII'
              AND ABS(value_usd_m - 1583.0) < 1.0;
            """
        ).fetchone()[0]
        bad_nir = con.execute(
            """
            SELECT COUNT(*)
            FROM raw_sec_line_items
            WHERE entity_id = 'GS'
              AND period_end = DATE '2024-12-31'
              AND metric_id = 'NIR'
              AND ABS(value_usd_m - 12286.0) < 1.0;
            """
        ).fetchone()[0]
    assert bad_nii == 0
    assert bad_nir == 0
