"""Point-in-time Core driver-based FP&A forecast engine with naive benchmarks (JPM, GS, MS)."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD
from src.db import DB_PATH, get_connection, init_db

# Excluded: BAC (Q1'23 custom `bac:` PCL tag, $134M gap) and C (no 2026 companyfacts, composite PCL gap)
ENTITIES = ("JPM", "BAC", "C", "WFC", "GS", "MS")
STATUTORY_TAX_RATE = 0.21
NEG_PCL_BEAR_RATE = 0.02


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


# Model framing (H2): BASE sets nii_rate_sens_per_pp = 0.0, functioning as a seasonal /
# expense run-rate baseline rather than a rate-calibrated NII model. BULL/BEAR apply
# illustrative scenario overlays where lower deposit_beta in rate cuts amplifies NII drag.
SCENARIOS: dict[str, ScenarioConfig] = {
    "BASE": ScenarioConfig(
        name="BASE",
        deposit_beta=0.45,
        nii_rate_sens_per_pp=0.000,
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
        deposit_beta=0.25,
        nii_rate_sens_per_pp=0.035,
        rate_shift_pp=-1.50,
        nir_growth=0.85,
        wage_inflation=1.01,
        other_exp_inflation=1.02,
        unrate_shift_pp=2.50,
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


def _load_pit_core_actuals(
    cutoff_date: str, db_path: Path | str = DB_PATH, entity_id: str = "JPM"
) -> pd.DataFrame:
    """Load PiT consolidated actuals strictly <= cutoff_date, stripped of significant items."""
    with get_connection(db_path) as con:
        sec_df = con.execute(
            f"""
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ?
              AND segment = 'CONSOLIDATED'
              AND filing_date <= DATE '{cutoff_date}'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1
            ORDER BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

        sig_df = con.execute(
            f"""
            SELECT period_end, metric_id, SUM(amount_usd_m) AS sig_m
            FROM significant_items
            WHERE entity_id = ? AND filing_date <= DATE '{cutoff_date}'
            GROUP BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

    piv = sec_df.pivot(
        index=["period_end", "fiscal_year", "fiscal_quarter"],
        columns="metric_id",
        values="value_usd_m",
    ).reset_index()

    if piv[list(piv.columns)].isna().any().any():
        bad = piv[piv.isna().any(axis=1)][["period_end"]].to_dict("records")
        raise ValueError(f"[{entity_id}] Incomplete quarter(s) <= {cutoff_date}: {bad}")

    rep_pti = piv["PTI"].copy()
    rep_tax = piv["TAX"].copy()

    if not sig_df.empty:
        sig_piv = sig_df.pivot(
            index="period_end", columns="metric_id", values="sig_m"
        ).fillna(0.0)
        for col in sig_piv.columns:
            if col in piv.columns:
                adj = piv["period_end"].map(sig_piv[col]).fillna(0.0)
                piv[col] = piv[col] - adj

    # Recompute Core GAAP subtotals; adjust tax only on the incremental pre-tax one-off
    piv["NET_REV"] = piv["NII"] + piv["NIR"]
    piv["NIE_OTHER"] = piv["NIE"] - piv["NIE_COMP"]
    piv["PPNR"] = piv["NET_REV"] - piv["NIE"]
    piv["PTI"] = piv["PPNR"] - piv["PCL"]
    piv["TAX"] = rep_tax - (rep_pti - piv["PTI"]) * STATUTORY_TAX_RATE
    piv["NET_INC"] = piv["PTI"] - piv["TAX"]
    return piv.sort_values("period_end").reset_index(drop=True)


def _last_complete_quarter_end(cutoff_date: str) -> str:
    """Return the latest complete calendar quarter-end <= cutoff_date."""
    d = date.fromisoformat(cutoff_date)
    q_ends = (date(d.year, 3, 31), date(d.year, 6, 30), date(d.year, 9, 30), date(d.year, 12, 31))
    completed = [q for q in q_ends if q <= d]
    if completed:
        return completed[-1].isoformat()
    return date(d.year - 1, 12, 31).isoformat()


def _load_macro_anchor(cutoff_date: str, db_path: Path | str = DB_PATH) -> dict[str, float]:
    """Compute PiT macro anchors (DFF delta, UNRATE delta) over complete quarters <= cutoff."""
    last_q_end = _last_complete_quarter_end(cutoff_date)
    with get_connection(db_path) as con:
        q_macro = con.execute(
            f"""
            WITH latest_vintage AS (
                SELECT series_id, obs_date, value
                FROM raw_fred_macro
                WHERE release_date <= DATE '{cutoff_date}'
                  AND obs_date <= DATE '{last_q_end}'
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY series_id, obs_date
                    ORDER BY release_date DESC
                ) = 1
            )
            SELECT
                DATE_TRUNC('quarter', obs_date) AS qtr,
                AVG(CASE WHEN series_id = 'DFF' THEN value END) AS dff,
                AVG(CASE WHEN series_id = 'UNRATE' THEN value END) AS unrate
            FROM latest_vintage
            GROUP BY 1
            ORDER BY 1;
            """
        ).df()

    dff_s = q_macro["dff"].dropna()
    unrate_s = q_macro["unrate"].dropna()
    if dff_s.empty or unrate_s.empty:
        raise ValueError(
            f"No ALFRED macro observations available for DFF/UNRATE <= {cutoff_date} "
            f"(last complete quarter {last_q_end})."
        )

    latest_dff = float(dff_s.iloc[-1])
    trailing_4q_dff = float(dff_s.iloc[-4:].mean())
    latest_unrate = float(unrate_s.iloc[-1])
    trailing_4q_unrate = float(unrate_s.iloc[-4:].mean())

    return {
        "dff_delta_pp": latest_dff - trailing_4q_dff,
        "unrate_delta_pp": latest_unrate - trailing_4q_unrate,
    }


def _nir_seasonal_weights(actuals: pd.DataFrame) -> dict[int, float]:
    """Derive normalized quarterly Core NIR seasonal weights from PiT history."""
    q_means = actuals.groupby("fiscal_quarter")["NIR"].mean().to_dict()
    overall_mean = sum(q_means.values()) / len(q_means)
    return {int(q): float(val / overall_mean) for q, val in q_means.items()}


def _forecast_quarters(
    run_id: str,
    entity_id: str,
    cutoff_date: str,
    target_quarters: list[tuple[date, int]],
    db_path: Path | str = DB_PATH,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Run Core driver engine + Trailing-4Q Naive Benchmark for an entity."""
    actuals = _load_pit_core_actuals(cutoff_date, db_path, entity_id=entity_id)
    macro = _load_macro_anchor(cutoff_date, db_path)
    trailing_4q = actuals.tail(4)
    if len(trailing_4q) != 4 or trailing_4q.isna().any().any():
        raise ValueError(f"[{entity_id}] Invalid trailing_4q window for {run_id} @ {cutoff_date}")
    day_gaps = pd.to_datetime(actuals["period_end"]).diff().dt.days.dropna()
    if not ((day_gaps >= 85) & (day_gaps <= 95)).all():
        raise ValueError(f"[{entity_id}] Non-contiguous quarters detected <= {cutoff_date}")

    # Ensure the latest expected pre-cutoff quarter is present (cannot silently roll back)
    expected_latest = {
        "2023-12-31": date(2023, 9, 30),
        "2024-12-31": date(2024, 9, 30),
        CURRENT_CUTOFF_DATE: date.fromisoformat(CURRENT_MAX_PERIOD),
    }.get(cutoff_date)
    if expected_latest is not None:
        actual_latest = pd.to_datetime(actuals["period_end"]).iloc[-1].date()
        if actual_latest != expected_latest:
            raise ValueError(
                f"[{entity_id}] Missing latest quarter {expected_latest} <= {cutoff_date} (got {actual_latest})"
            )

    base_nii = float(trailing_4q["NII"].mean())
    base_nir = float(trailing_4q["NIR"].mean())
    base_nie_comp = float(trailing_4q["NIE_COMP"].mean())
    base_nie_other = float(trailing_4q["NIE_OTHER"].mean())
    base_pcl = float(trailing_4q["PCL"].mean())
    base_net_rev = base_nii + base_nir
    comp_ratio = float(trailing_4q["NIE_COMP"].sum() / trailing_4q["NET_REV"].sum())
    pti_sum = float(trailing_4q["PTI"].sum())
    raw_tax_rate = float(trailing_4q["TAX"].sum() / pti_sum) if pti_sum > 0 else STATUTORY_TAX_RATE
    eff_tax_rate = float(min(max(raw_tax_rate, 0.18), 0.25))
    nir_weights = _nir_seasonal_weights(actuals)

    fcst_rows: list[dict[str, object]] = []
    for scenario in SCENARIOS.values():
        nii_factor = 1.0 + (
            scenario.nii_rate_sens_per_pp
            * scenario.rate_shift_pp
            * (1.0 - scenario.deposit_beta)
        )
        pcl_mult = max(
            0.75, 1.0 + 0.35 * (macro["unrate_delta_pp"] + scenario.unrate_shift_pp)
        )

        for target_period, fq in target_quarters:
            nii = base_nii * nii_factor
            nir = base_nir * nir_weights[fq] * scenario.nir_growth
            net_rev = nii + nir

            nie_comp = 0.5 * (net_rev * comp_ratio) + 0.5 * (
                base_nie_comp * scenario.wage_inflation
            )
            nie_other = base_nie_other * scenario.other_exp_inflation
            nie = nie_comp + nie_other

            ppnr = net_rev - nie
            # Never project a negative PCL (reserve release) as recurring or recessionary gain (H3).
            # If trailing 4Q mean is <= 0, fall back to positive historical median PCL before 0.0.
            if base_pcl > 0:
                pcl = base_pcl * pcl_mult
            else:
                pos_hist_pcl = actuals.loc[actuals["PCL"] > 0, "PCL"]
                norm_pcl = float(pos_hist_pcl.median()) if not pos_hist_pcl.empty else 0.0
                if norm_pcl > 0:
                    pcl = norm_pcl * pcl_mult
                else:
                    pcl = NEG_PCL_BEAR_RATE * base_net_rev if scenario.name == "BEAR" else 0.0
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
                fcst_rows.append(
                    {
                        "run_id": run_id,
                        "entity_id": entity_id,
                        "cutoff_date": cutoff_date,
                        "scenario": scenario.name,
                        "target_period": target_period.isoformat(),
                        "metric_id": metric_id,
                        "forecast_usd_m": round(metrics[metric_id], 4),
                    }
                )

    bench_rows: list[dict[str, object]] = []
    naive_vals = {m: float(trailing_4q[m].mean()) for m in FORECAST_METRICS}
    for target_period, fq in target_quarters:
        sply_q = trailing_4q[trailing_4q["fiscal_quarter"] == fq]
        for metric_id in FORECAST_METRICS:
            bench_rows.append(
                {
                    "run_id": run_id,
                    "entity_id": entity_id,
                    "benchmark_name": "TRAILING_4Q_NAIVE",
                    "target_period": target_period.isoformat(),
                    "metric_id": metric_id,
                    "benchmark_usd_m": round(naive_vals[metric_id], 4),
                }
            )
            if len(target_quarters) == 1 and not sply_q.empty:
                bench_rows.append(
                    {
                        "run_id": run_id,
                        "entity_id": entity_id,
                        "benchmark_name": "SPLY_CORE",
                        "target_period": target_period.isoformat(),
                        "metric_id": metric_id,
                        "benchmark_usd_m": round(float(sply_q[metric_id].iloc[0]), 4),
                    }
                )

    return fcst_rows, bench_rows


def run_all_forecasts(
    entities: tuple[str, ...] = ENTITIES, db_path: Path | str = DB_PATH
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Execute rolling-origin, FY25 pseudo-OOS, and FY26 9+3 forecasts."""
    init_db(db_path)

    run_specs = [
        (
            "FY24_ROLLING_ORIGIN",
            "2023-12-31",
            [(date(2024, 3, 31), 1), (date(2024, 6, 30), 2), (date(2024, 9, 30), 3), (date(2024, 12, 31), 4)],
        ),
        (
            "FY25_PSEUDO_OOS",
            "2024-12-31",
            [(date(2025, 3, 31), 1), (date(2025, 6, 30), 2), (date(2025, 9, 30), 3), (date(2025, 12, 31), 4)],
        ),
        (
            "FY26_9P3_ROLLING",
            CURRENT_CUTOFF_DATE,
            [(date(2026, 12, 31), 4)],
        ),
    ]

    all_fcst: list[dict[str, object]] = []
    all_bench: list[dict[str, object]] = []
    for entity_id in entities:
        for run_id, cutoff, targets in run_specs:
            f_rows, b_rows = _forecast_quarters(
                run_id=run_id,
                entity_id=entity_id,
                cutoff_date=cutoff,
                target_quarters=targets,
                db_path=db_path,
            )
            all_fcst.extend(f_rows)
            all_bench.extend(b_rows)

    df_fcst = pd.DataFrame(all_fcst)
    df_bench = pd.DataFrame(all_bench)

    placeholders = ",".join("?" for _ in entities)
    with get_connection(db_path) as con:
        con.execute(f"DELETE FROM forecast_runs WHERE entity_id IN ({placeholders});", list(entities))
        con.register("fcst_df", df_fcst)
        con.execute(
            """
            INSERT INTO forecast_runs (
                run_id, entity_id, cutoff_date, scenario,
                target_period, metric_id, forecast_usd_m
            )
            SELECT
                run_id, entity_id, CAST(cutoff_date AS DATE), scenario,
                CAST(target_period AS DATE), metric_id, CAST(forecast_usd_m AS DOUBLE)
            FROM fcst_df
            ON CONFLICT (run_id, entity_id, scenario, target_period, metric_id)
            DO UPDATE SET
                cutoff_date    = excluded.cutoff_date,
                forecast_usd_m = excluded.forecast_usd_m;
            """
        )

        con.execute(f"DELETE FROM model_benchmarks WHERE entity_id IN ({placeholders});", list(entities))
        con.register("bench_df", df_bench)
        con.execute(
            """
            INSERT INTO model_benchmarks (
                run_id, entity_id, benchmark_name,
                target_period, metric_id, benchmark_usd_m
            )
            SELECT
                run_id, entity_id, benchmark_name,
                CAST(target_period AS DATE), metric_id, CAST(benchmark_usd_m AS DOUBLE)
            FROM bench_df
            ON CONFLICT (run_id, entity_id, benchmark_name, target_period, metric_id)
            DO UPDATE SET benchmark_usd_m = excluded.benchmark_usd_m;
            """
        )

    return df_fcst, df_bench


if __name__ == "__main__":
    df_fcst, df_bench = run_all_forecasts()
    print(f"Upserted {len(df_fcst)} forecast rows and {len(df_bench)} naive benchmark rows into {DB_PATH}")
    with get_connection() as con:
        for entity_id in ENTITIES:
            rows = con.execute(
                """
                SELECT scenario, SUM(forecast_usd_m)
                FROM forecast_runs
                WHERE run_id = 'FY25_PSEUDO_OOS'
                  AND entity_id = ?
                  AND metric_id = 'NET_INC'
                GROUP BY scenario
                ORDER BY CASE scenario WHEN 'BEAR' THEN 1 WHEN 'BASE' THEN 2 ELSE 3 END;
                """,
                [entity_id],
            ).fetchall()
            naive_ni = con.execute(
                """
                SELECT SUM(benchmark_usd_m)
                FROM model_benchmarks
                WHERE run_id = 'FY25_PSEUDO_OOS'
                  AND entity_id = ?
                  AND benchmark_name = 'TRAILING_4Q_NAIVE'
                  AND metric_id = 'NET_INC';
                """,
                [entity_id],
            ).fetchone()[0]
            print(f"\n[{entity_id}] FY25 Core Forecast vs. Naive ($M): Naive=${naive_ni:,.1f}M")
            for scen, ni in rows:
                print(f"  {scen:4s}: ${ni:,.1f}M")
