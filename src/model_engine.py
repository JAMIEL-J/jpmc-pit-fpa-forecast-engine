"""Point-in-time driver-based FP&A forecast engine for JPMorgan Chase."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db


@dataclass(frozen=True)
class ScenarioConfig:
    """Driver assumptions for a single forecast scenario."""

    name: str
    deposit_beta: float
    nii_rate_sens_per_pp: float
    rate_shift_pp: float
    nir_growth: float
    wage_inflation: float
    other_exp_inflation: float
    unrate_shift_pp: float


SCENARIOS: dict[str, ScenarioConfig] = {
    "BASE": ScenarioConfig(
        name="BASE",
        deposit_beta=0.45,
        nii_rate_sens_per_pp=0.035,
        rate_shift_pp=0.00,
        nir_growth=1.03,
        wage_inflation=1.03,
        other_exp_inflation=1.025,
        unrate_shift_pp=0.00,
    ),
    "BULL": ScenarioConfig(
        name="BULL",
        deposit_beta=0.35,
        nii_rate_sens_per_pp=0.035,
        rate_shift_pp=0.50,
        nir_growth=1.09,
        wage_inflation=1.04,
        other_exp_inflation=1.03,
        unrate_shift_pp=-0.30,
    ),
    "BEAR": ScenarioConfig(
        name="BEAR",
        deposit_beta=0.65,
        nii_rate_sens_per_pp=0.035,
        rate_shift_pp=-0.75,
        nir_growth=0.95,
        wage_inflation=1.02,
        other_exp_inflation=1.015,
        unrate_shift_pp=0.80,
    ),
}

FORECAST_METRICS = (
    "NII",
    "NIR",
    "NET_REV",
    "NIE_COMP",
    "NIE_OTHER",
    "NIE",
    "PPNR",
    "PCL",
    "PTI",
    "TAX",
    "NET_INC",
)


def _load_pit_actuals(pit_view: str, db_path: Path | str = DB_PATH) -> pd.DataFrame:
    """Load pivoted consolidated quarterly actuals strictly from a PiT view."""
    with get_connection(db_path) as con:
        df = con.execute(
            f"""
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM {pit_view}
            WHERE entity_id = 'JPM' AND segment = 'CONSOLIDATED'
            ORDER BY period_end, metric_id;
            """
        ).df()
    pivoted = df.pivot(
        index=["period_end", "fiscal_year", "fiscal_quarter"],
        columns="metric_id",
        values="value_usd_m",
    ).reset_index()
    pivoted["NIE_OTHER"] = pivoted["NIE"] - pivoted["NIE_COMP"]
    return pivoted.sort_values("period_end").reset_index(drop=True)


def _load_macro_anchor(cutoff_date: str, db_path: Path | str = DB_PATH) -> dict[str, float]:
    """Compute quarterly DFF delta and UNRATE anchor strictly <= cutoff_date."""
    with get_connection(db_path) as con:
        q_macro = con.execute(
            f"""
            SELECT
                DATE_TRUNC('quarter', obs_date) AS qtr,
                AVG(CASE WHEN series_id = 'DFF' THEN value END) AS dff,
                AVG(CASE WHEN series_id = 'UNRATE' THEN value END) AS unrate
            FROM raw_fred_macro
            WHERE obs_date <= DATE '{cutoff_date}'
              AND release_date <= DATE '{cutoff_date}'
            GROUP BY 1
            ORDER BY 1;
            """
        ).df()

    latest_dff = float(q_macro["dff"].dropna().iloc[-1])
    trailing_4q_dff = float(q_macro["dff"].dropna().iloc[-4:].mean())
    latest_unrate = float(q_macro["unrate"].dropna().iloc[-1])
    return {
        "dff_delta_pp": latest_dff - trailing_4q_dff,
        "latest_unrate": latest_unrate,
    }


def _nir_seasonal_weights(actuals: pd.DataFrame) -> dict[int, float]:
    """Derive normalized quarterly NIR seasonal weights from PiT history."""
    q_means = actuals.groupby("fiscal_quarter")["NIR"].mean().to_dict()
    overall_mean = sum(q_means.values()) / len(q_means)
    return {int(q): float(val / overall_mean) for q, val in q_means.items()}


def _forecast_quarters(
    run_id: str,
    cutoff_date: str,
    pit_view: str,
    target_quarters: list[tuple[date, int]],
    db_path: Path | str = DB_PATH,
) -> list[dict[str, object]]:
    """Run the shared bottom-up driver engine for a list of (period_end, quarter)."""
    actuals = _load_pit_actuals(pit_view, db_path)
    macro = _load_macro_anchor(cutoff_date, db_path)
    trailing_4q = actuals.tail(4)

    base_nii = float(trailing_4q["NII"].mean())
    base_nir = float(trailing_4q["NIR"].mean())
    base_nie_comp = float(trailing_4q["NIE_COMP"].mean())
    base_nie_other = float(trailing_4q["NIE_OTHER"].mean())
    base_pcl = float(trailing_4q["PCL"].mean())
    comp_ratio = float(trailing_4q["NIE_COMP"].sum() / trailing_4q["NET_REV"].sum())
    eff_tax_rate = float(
        min(max(trailing_4q["TAX"].sum() / trailing_4q["PTI"].sum(), 0.18), 0.25)
    )
    nir_weights = _nir_seasonal_weights(actuals)

    rows: list[dict[str, object]] = []
    for scenario in SCENARIOS.values():
        nii_factor = 1.0 + (
            scenario.nii_rate_sens_per_pp
            * (macro["dff_delta_pp"] + scenario.rate_shift_pp)
            * (1.0 - scenario.deposit_beta)
        )
        pcl_mult = max(0.75, 1.0 + 0.35 * scenario.unrate_shift_pp)

        for target_period, fq in target_quarters:
            nii = base_nii * nii_factor
            nir = base_nir * nir_weights[fq] * scenario.nir_growth
            net_rev = nii + nir

            # Blend revenue-linked variable comp with sticky wage-inflated base comp
            nie_comp = 0.5 * (net_rev * comp_ratio) + 0.5 * (
                base_nie_comp * scenario.wage_inflation
            )
            nie_other = base_nie_other * scenario.other_exp_inflation
            nie = nie_comp + nie_other

            ppnr = net_rev - nie
            pcl = base_pcl * pcl_mult
            pti = ppnr - pcl
            tax = pti * eff_tax_rate
            net_inc = pti - tax

            metrics = {
                "NII": nii,
                "NIR": nir,
                "NET_REV": net_rev,
                "NIE_COMP": nie_comp,
                "NIE_OTHER": nie_other,
                "NIE": nie,
                "PPNR": ppnr,
                "PCL": pcl,
                "PTI": pti,
                "TAX": tax,
                "NET_INC": net_inc,
            }
            for metric_id in FORECAST_METRICS:
                rows.append(
                    {
                        "run_id": run_id,
                        "entity_id": "JPM",
                        "cutoff_date": cutoff_date,
                        "scenario": scenario.name,
                        "target_period": target_period.isoformat(),
                        "metric_id": metric_id,
                        "forecast_usd_m": round(metrics[metric_id], 4),
                    }
                )
    return rows


def run_all_forecasts(db_path: Path | str = DB_PATH) -> pd.DataFrame:
    """Execute FY25_BLIND_BACKTEST and FY26_9P3_ROLLING and upsert to forecast_runs."""
    init_db(db_path)

    fy25_targets = [
        (date(2025, 3, 31), 1),
        (date(2025, 6, 30), 2),
        (date(2025, 9, 30), 3),
        (date(2025, 12, 31), 4),
    ]
    fy26_q4_target = [(date(2026, 12, 31), 4)]

    all_rows = _forecast_quarters(
        run_id="FY25_BLIND_BACKTEST",
        cutoff_date="2024-12-31",
        pit_view="v_pit_2024_12_31",
        target_quarters=fy25_targets,
        db_path=db_path,
    ) + _forecast_quarters(
        run_id="FY26_9P3_ROLLING",
        cutoff_date="2026-10-31",
        pit_view="v_pit_2026_10_31",
        target_quarters=fy26_q4_target,
        db_path=db_path,
    )
    df = pd.DataFrame(all_rows)

    with get_connection(db_path) as con:
        con.register("fcst_df", df)
        con.execute(
            """
            INSERT INTO forecast_runs (
                run_id, entity_id, cutoff_date, scenario,
                target_period, metric_id, forecast_usd_m
            )
            SELECT
                run_id,
                entity_id,
                CAST(cutoff_date AS DATE),
                scenario,
                CAST(target_period AS DATE),
                metric_id,
                CAST(forecast_usd_m AS DOUBLE)
            FROM fcst_df
            ON CONFLICT (run_id, entity_id, scenario, target_period, metric_id)
            DO UPDATE SET
                cutoff_date    = excluded.cutoff_date,
                forecast_usd_m = excluded.forecast_usd_m;
            """
        )
    return df


if __name__ == "__main__":
    df = run_all_forecasts()
    print(f"Upserted {len(df)} forecast rows into {DB_PATH}")
    with get_connection() as con:
        # FY26 9M actuals (Q1-Q2 from v_pit_2026_10_31, Q3 filed 2026-11-03 in raw_sec_line_items)
        ytd_9m_ni = con.execute(
            """
            WITH latest_2026 AS (
                SELECT period_end, value_usd_m
                FROM raw_sec_line_items
                WHERE entity_id = 'JPM'
                  AND segment = 'CONSOLIDATED'
                  AND metric_id = 'NET_INC'
                  AND fiscal_year = 2026
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY period_end ORDER BY filing_date DESC
                ) = 1
            )
            SELECT SUM(value_usd_m) FROM latest_2026;
            """
        ).fetchone()[0]
        q4_fcst = con.execute(
            """
            SELECT scenario, forecast_usd_m
            FROM forecast_runs
            WHERE run_id = 'FY26_9P3_ROLLING'
              AND target_period = DATE '2026-12-31'
              AND metric_id = 'NET_INC'
            ORDER BY CASE scenario WHEN 'BEAR' THEN 1 WHEN 'BASE' THEN 2 ELSE 3 END;
            """
        ).fetchall()

    print(f"\nFY26 9+3 Net Income Range (9M Actual = ${ytd_9m_ni:,.1f}M):")
    for scen, q4_ni in q4_fcst:
        print(f"  {scen:4s}: Q4 Fcst=${q4_ni:,.1f}M -> FY26 9+3=${ytd_9m_ni + q4_ni:,.1f}M")
