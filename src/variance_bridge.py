"""Additive Net Income variance bridge (Core Forecast vs. Reported Actuals, JPM & GS)."""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

# Excluded: BAC (Q1'23 custom `bac:` PCL tag, $134M gap) and C (no 2026 companyfacts, composite PCL gap)
ENTITIES = ("JPM", "GS", "MS")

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
    entity_id: str = "JPM",
    run_id: str = "FY25_BLIND_BACKTEST",
    scenario: str = "BASE",
    db_path: Path | str = DB_PATH,
) -> pd.DataFrame:
    """Compute quarterly additive variance bridge for one entity and upsert."""
    init_db(db_path)
    _ensure_bridge_table(db_path)

    with get_connection(db_path) as con:
        fcst_df = con.execute(
            """
            SELECT target_period AS period_end, metric_id, forecast_usd_m
            FROM forecast_runs
            WHERE run_id = ? AND entity_id = ? AND scenario = ?;
            """,
            [run_id, entity_id, scenario],
        ).df()

        act_df = con.execute(
            """
            SELECT period_end, metric_id, value_usd_m AS actual_usd_m
            FROM v_pit_2026_10_31
            WHERE entity_id = ?
              AND segment = 'CONSOLIDATED'
              AND fiscal_year = 2025;
            """,
            [entity_id],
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
                    "entity_id": entity_id,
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


def build_all_bridges(
    entities: tuple[str, ...] = ENTITIES, db_path: Path | str = DB_PATH
) -> pd.DataFrame:
    """Compute and upsert FY25 variance bridges for all configured entities."""
    frames = [build_variance_bridge(entity_id=e, db_path=db_path) for e in entities]
    return pd.concat(frames, ignore_index=True)


if __name__ == "__main__":
    bridge = build_all_bridges()
    print(f"Upserted {len(bridge)} variance_bridge rows across {ENTITIES}.")

    with get_connection() as con:
        rows = con.execute(
            """
            WITH act AS (
                SELECT
                    entity_id,
                    SUM(CASE WHEN metric_id = 'NET_REV' THEN value_usd_m END) AS act_rev,
                    SUM(CASE WHEN metric_id = 'NIE' THEN value_usd_m END) AS act_nie,
                    SUM(CASE WHEN metric_id = 'NIE_COMP' THEN value_usd_m END) AS act_comp,
                    SUM(CASE WHEN metric_id = 'PCL' THEN value_usd_m END) AS act_pcl,
                    SUM(CASE WHEN metric_id = 'NET_INC' THEN value_usd_m END) AS act_ni
                FROM v_pit_2026_10_31
                WHERE segment = 'CONSOLIDATED' AND fiscal_year = 2025
                GROUP BY entity_id
            ),
            fcst25 AS (
                SELECT entity_id, SUM(forecast_usd_m) AS fcst_ni
                FROM forecast_runs
                WHERE run_id = 'FY25_BLIND_BACKTEST' AND scenario = 'BASE' AND metric_id = 'NET_INC'
                GROUP BY entity_id
            ),
            bench25 AS (
                SELECT entity_id, SUM(benchmark_usd_m) AS naive_ni
                FROM model_benchmarks
                WHERE run_id = 'FY25_BLIND_BACKTEST' AND benchmark_name = 'TRAILING_4Q_NAIVE' AND metric_id = 'NET_INC'
                GROUP BY entity_id
            ),
            act24 AS (
                SELECT entity_id, SUM(value_usd_m) AS act_ni24
                FROM v_pit_2026_10_31
                WHERE segment = 'CONSOLIDATED' AND fiscal_year = 2024 AND metric_id = 'NET_INC'
                GROUP BY entity_id
            ),
            fcst24 AS (
                SELECT entity_id, SUM(forecast_usd_m) AS fcst_ni24
                FROM forecast_runs
                WHERE run_id = 'FY24_ROLLING_ORIGIN' AND scenario = 'BASE' AND metric_id = 'NET_INC'
                GROUP BY entity_id
            ),
            bench24 AS (
                SELECT entity_id, SUM(benchmark_usd_m) AS naive_ni24
                FROM model_benchmarks
                WHERE run_id = 'FY24_ROLLING_ORIGIN' AND benchmark_name = 'TRAILING_4Q_NAIVE' AND metric_id = 'NET_INC'
                GROUP BY entity_id
            )
            SELECT
                a.entity_id,
                a.act_rev,
                a.act_nie / a.act_rev * 100.0 AS eff_pct,
                a.act_comp / a.act_rev * 100.0 AS comp_pct,
                a.act_pcl / a.act_rev * 100.0 AS pcl_pct,
                (f24.fcst_ni24 - a24.act_ni24) / a24.act_ni24 * 100.0 AS err24_pct,
                (b24.naive_ni24 - a24.act_ni24) / a24.act_ni24 * 100.0 AS nerr24_pct,
                (f25.fcst_ni - a.act_ni) / a.act_ni * 100.0 AS err25_pct,
                (b25.naive_ni - a.act_ni) / a.act_ni * 100.0 AS nerr25_pct
            FROM act a
            JOIN fcst25 f25 USING (entity_id)
            JOIN bench25 b25 USING (entity_id)
            JOIN act24 a24 USING (entity_id)
            JOIN fcst24 f24 USING (entity_id)
            JOIN bench24 b24 USING (entity_id)
            ORDER BY CASE a.entity_id WHEN 'JPM' THEN 1 WHEN 'GS' THEN 2 ELSE 3 END;
            """
        ).fetchall()

    print("\n4-Bank Side-by-Side Summary (FY25 Actuals & FY24/FY25 Core BASE vs. Naive):")
    print(f"  {'Entity':6s} {'FY25 Rev ($M)':>14s} {'Eff':>7s} {'Comp':>7s} {'PCL/Rev':>8s} {'FY24 BASE':>10s} {'FY24 Naive':>11s} {'FY25 BASE':>10s} {'FY25 Naive':>11s}")
    for eid, rev, eff_p, comp_p, pcl_p, e24, ne24, e25, ne25 in rows:
        print(f"  {eid:6s} {rev:14,.1f} {eff_p:6.1f}% {comp_p:6.1f}% {pcl_p:7.1f}% {e24:+9.1f}% {ne24:+10.1f}% {e25:+9.1f}% {ne25:+10.1f}%")
