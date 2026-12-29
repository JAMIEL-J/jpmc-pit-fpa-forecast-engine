"""Additive Net Income variance bridge for FY25 Blind Backtest vs. Actuals."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

BRIDGE_COMPONENTS = (
    ("NII_VAR", "NII", 1.0),
    ("NIR_VAR", "NIR", 1.0),
    ("NIE_COMP_VAR", "NIE_COMP", -1.0),
    ("NIE_OTHER_VAR", "NIE_OTHER", -1.0),
    ("PCL_VAR", "PCL", -1.0),
    ("TAX_VAR", "TAX", -1.0),
)


def _ensure_bridge_table(db_path: Path | str = DB_PATH) -> None:
    """Create the variance_bridge table if it does not exist."""
    with get_connection(db_path) as con:
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS variance_bridge (
                run_id           VARCHAR NOT NULL,
                entity_id        VARCHAR NOT NULL DEFAULT 'JPM',
                scenario         VARCHAR NOT NULL DEFAULT 'BASE',
                period_end       DATE NOT NULL,
                component        VARCHAR NOT NULL,
                forecast_usd_m   DOUBLE NOT NULL,
                actual_usd_m     DOUBLE NOT NULL,
                net_inc_impact_m DOUBLE NOT NULL,
                PRIMARY KEY (run_id, entity_id, scenario, period_end, component)
            );
            """
        )


def build_variance_bridge(
    run_id: str = "FY25_BLIND_BACKTEST",
    scenario: str = "BASE",
    db_path: Path | str = DB_PATH,
) -> pd.DataFrame:
    """Compute quarterly additive variance bridge and upsert into DuckDB."""
    init_db(db_path)
    _ensure_bridge_table(db_path)

    with get_connection(db_path) as con:
        fcst_df = con.execute(
            """
            SELECT target_period AS period_end, metric_id, forecast_usd_m
            FROM forecast_runs
            WHERE run_id = ? AND entity_id = 'JPM' AND scenario = ?;
            """,
            [run_id, scenario],
        ).df()

        act_df = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m AS actual_usd_m
            FROM v_pit_2026_10_31
            WHERE entity_id = 'JPM'
              AND segment = 'CONSOLIDATED'
              AND fiscal_year = 2025;
            """
        ).df()

    fcst_piv = fcst_df.pivot(
        index="period_end", columns="metric_id", values="forecast_usd_m"
    )
    act_piv = act_df.pivot(
        index="period_end", columns="metric_id", values="actual_usd_m"
    )
    act_piv["NIE_OTHER"] = act_piv["NIE"] - act_piv["NIE_COMP"]

    rows: list[dict[str, object]] = []
    for period_end in sorted(fcst_piv.index):
        for comp_name, metric_id, sign in BRIDGE_COMPONENTS:
            f_val = float(fcst_piv.loc[period_end, metric_id])
            a_val = float(act_piv.loc[period_end, metric_id])
            impact = sign * (a_val - f_val)
            rows.append(
                {
                    "run_id": run_id,
                    "entity_id": "JPM",
                    "scenario": scenario,
                    "period_end": str(period_end)[:10],
                    "component": comp_name,
                    "forecast_usd_m": round(f_val, 4),
                    "actual_usd_m": round(a_val, 4),
                    "net_inc_impact_m": round(impact, 4),
                }
            )

    bridge_df = pd.DataFrame(rows)
    with get_connection(db_path) as con:
        con.register("bridge_df", bridge_df)
        con.execute(
            """
            INSERT INTO variance_bridge (
                run_id, entity_id, scenario, period_end,
                component, forecast_usd_m, actual_usd_m, net_inc_impact_m
            )
            SELECT
                run_id,
                entity_id,
                scenario,
                CAST(period_end AS DATE),
                component,
                CAST(forecast_usd_m AS DOUBLE),
                CAST(actual_usd_m AS DOUBLE),
                CAST(net_inc_impact_m AS DOUBLE)
            FROM bridge_df
            ON CONFLICT (run_id, entity_id, scenario, period_end, component)
            DO UPDATE SET
                forecast_usd_m   = excluded.forecast_usd_m,
                actual_usd_m     = excluded.actual_usd_m,
                net_inc_impact_m = excluded.net_inc_impact_m;
            """
        )
    return bridge_df


if __name__ == "__main__":
    bridge = build_variance_bridge()
    with get_connection() as con:
        summary = con.execute(
            """
            WITH fcst AS (
                SELECT metric_id, SUM(forecast_usd_m) AS fcst_fy25
                FROM forecast_runs
                WHERE run_id = 'FY25_BLIND_BACKTEST' AND scenario = 'BASE'
                GROUP BY metric_id
            ),
            act AS (
                SELECT metric_id, SUM(value_usd_m) AS act_fy25
                FROM v_pit_2026_10_31
                WHERE entity_id = 'JPM' AND segment = 'CONSOLIDATED' AND fiscal_year = 2025
                GROUP BY metric_id
            )
            SELECT
                f.metric_id,
                f.fcst_fy25,
                a.act_fy25,
                a.act_fy25 - f.fcst_fy25 AS delta_m
            FROM fcst f
            JOIN act a USING (metric_id)
            ORDER BY CASE f.metric_id
                WHEN 'NII' THEN 1 WHEN 'NIR' THEN 2 WHEN 'NET_REV' THEN 3
                WHEN 'NIE_COMP' THEN 4 WHEN 'NIE' THEN 5 WHEN 'PCL' THEN 6
                WHEN 'PTI' THEN 7 WHEN 'TAX' THEN 8 WHEN 'NET_INC' THEN 9
                ELSE 10 END;
            """
        ).fetchall()

    print("FY25 Blind Backtest (BASE) vs. Actuals Full-Year Summary ($M):")
    print(f"  {'Metric':10s} {'Forecast':>12s} {'Actual':>12s} {'Act - Fcst':>12s}")
    for metric_id, fcst_v, act_v, delta_v in summary:
        print(f"  {metric_id:10s} {fcst_v:12,.1f} {act_v:12,.1f} {delta_v:+12,.1f}")

    fy25_bridge = bridge.groupby("component")["net_inc_impact_m"].sum()
    print("\nFY25 Net Income Variance Bridge ($M):")
    for comp, _, _ in BRIDGE_COMPONENTS:
        print(f"  {comp:15s}: {fy25_bridge[comp]:+10,.1f}")
    print(f"  {'TOTAL_BRIDGE':15s}: {fy25_bridge.sum():+10,.1f}")
