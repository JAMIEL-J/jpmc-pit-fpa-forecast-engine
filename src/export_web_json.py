"""Export DuckDB FP&A tables into flat, NaN-free JSON files for the web dashboard."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection
from src.regime_map import comparison_warning, get_regime_spec

WEB_DATA_DIR = Path(__file__).resolve().parent.parent / "web" / "public" / "data"

EXCLUDED_PEERS: list[dict[str, str]] = []

UNSCREENED_PERIODS: dict[str, list[str]] = {
    "JPM": ["manual_review_completed_not_exhaustive"],
    "BAC": ["2022", "2023 Q1-Q3", "2024 Q2-Q4", "2025", "2026"],
    "C": ["2022", "2023 Q1-Q3", "2024 Q2-Q4", "2025", "2026"],
    "WFC": ["2022", "2023 Q1-Q3", "2024 Q2-Q4", "2025", "2026"],
    "GS": ["2022", "2024 Q2-Q4", "2025 Q1-Q3", "2026"],
    "MS": ["2022", "2023 Q1-Q3", "2024 Q2-Q4", "2025", "2026"],
}


def _write_json(path: Path, payload: dict) -> int:
    """Serialize payload with strict allow_nan=False and return byte size."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, allow_nan=False)
    path.write_text(text + "\n", encoding="utf-8")
    return path.stat().st_size


def export_all(
    db_path: Path | str = DB_PATH, out_dir: Path | str = WEB_DATA_DIR
) -> dict[str, tuple[int, int]]:
    """Query DuckDB and write all 4 dashboard JSON files."""
    out_path = Path(out_dir)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with get_connection(db_path) as con:
        entity_meta = con.execute(
            """
            SELECT
                entity_id,
                ANY_VALUE(accounting_std) AS accounting_std,
                MAX(period_end) AS latest_period_end,
                MAX(filing_date) AS latest_filing_date
            FROM raw_sec_line_items
            WHERE segment = 'CONSOLIDATED'
            GROUP BY entity_id
            ORDER BY CASE entity_id WHEN 'JPM' THEN 1 WHEN 'BAC' THEN 2 WHEN 'C' THEN 3 WHEN 'WFC' THEN 4 WHEN 'GS' THEN 5 WHEN 'MS' THEN 6 ELSE 7 END, entity_id;
            """
        ).fetchall()

        fy25_ratios = {
            row[0]: row[1:]
            for row in con.execute(
                """
                SELECT
                    entity_id,
                    SUM(CASE WHEN metric_id = 'NET_REV' THEN value_usd_m END) AS net_rev,
                    SUM(CASE WHEN metric_id = 'NIE' THEN value_usd_m END) AS nie,
                    SUM(CASE WHEN metric_id = 'NIE_COMP' THEN value_usd_m END) AS nie_comp,
                    SUM(CASE WHEN metric_id = 'PCL' THEN value_usd_m END) AS pcl
                FROM v_pit_2026_11_06
                WHERE segment = 'CONSOLIDATED' AND fiscal_year = 2025
                GROUP BY entity_id;
                """
            ).fetchall()
        }

        peers: list[dict[str, object]] = []
        stds_seen: set[str] = set()
        for eid, std, latest_p, latest_f in entity_meta:
            spec = get_regime_spec(std)
            stds_seen.add(spec.accounting_std)
            rev, nie, comp, pcl = fy25_ratios.get(eid, (None, None, None, None))
            peers.append(
                {
                    "entity_id": eid,
                    "accounting_std": spec.accounting_std,
                    "credit_standard": spec.credit_framework,
                    "ingestion_mode": "SEC_EDGAR_AUTO" if spec.accounting_std == "US_GAAP" else "IR_DATA_PACK",
                    "latest_period_end": str(latest_p),
                    "latest_filing_date": str(latest_f),
                    "fy25_net_rev_m": round(float(rev), 1) if rev is not None else None,
                    "efficiency_ratio": round(float(nie / rev), 4) if (rev and nie is not None) else None,
                    "comp_ratio": round(float(comp / rev), 4) if (rev and comp is not None) else None,
                    "credit_cost_ratio": round(float(pcl / rev), 4) if (rev and pcl is not None) else None,
                    "unscreened_periods": UNSCREENED_PERIODS.get(eid, ["ALL"]),
                }
            )

        cross_warn = (
            comparison_warning("US_GAAP", "IFRS")
            if {"US_GAAP", "IFRS"}.issubset(stds_seen)
            else None
        )

        bt_rows = con.execute(
            """
            WITH fcst AS (
                SELECT entity_id, run_id, MAX(cutoff_date) AS cutoff_date, SUM(forecast_usd_m) AS fcst_ni
                FROM forecast_runs
                WHERE run_id IN ('FY24_ROLLING_ORIGIN', 'FY25_PSEUDO_OOS')
                  AND scenario = 'BASE'
                  AND metric_id = 'NET_INC'
                GROUP BY entity_id, run_id
            ),
            bench AS (
                SELECT entity_id, run_id, SUM(benchmark_usd_m) AS naive_ni
                FROM model_benchmarks
                WHERE benchmark_name = 'TRAILING_4Q_NAIVE' AND metric_id = 'NET_INC'
                GROUP BY entity_id, run_id
            ),
            act AS (
                SELECT entity_id, fiscal_year, SUM(value_usd_m) AS act_ni
                FROM v_pit_2026_11_06
                WHERE segment = 'CONSOLIDATED' AND metric_id = 'NET_INC' AND fiscal_year IN (2024, 2025)
                GROUP BY entity_id, fiscal_year
            )
            SELECT
                f.entity_id,
                f.run_id,
                CASE f.run_id WHEN 'FY24_ROLLING_ORIGIN' THEN 2024 ELSE 2025 END AS fy,
                f.cutoff_date,
                f.fcst_ni,
                b.naive_ni,
                a.act_ni
            FROM fcst f
            JOIN bench b USING (entity_id, run_id)
            JOIN act a ON a.entity_id = f.entity_id
                AND a.fiscal_year = (CASE f.run_id WHEN 'FY24_ROLLING_ORIGIN' THEN 2024 ELSE 2025 END)
            ORDER BY fy, CASE f.entity_id WHEN 'JPM' THEN 1 WHEN 'BAC' THEN 2 WHEN 'C' THEN 3 WHEN 'WFC' THEN 4 WHEN 'GS' THEN 5 WHEN 'MS' THEN 6 ELSE 7 END, f.entity_id;
            """
        ).fetchall()

        leaderboard = []
        for eid, run_id, fy, cutoff, fcst_ni, naive_ni, act_ni in bt_rows:
            base_err = (fcst_ni - act_ni) / act_ni * 100.0
            naive_err = (naive_ni - act_ni) / act_ni * 100.0
            rec = {
                "entity_id": eid,
                "run_id": run_id,
                "fiscal_year": int(fy),
                "cutoff_date": str(cutoff),
                "base_core_fcst_ni_m": round(float(fcst_ni), 1),
                "naive_persistence_ni_m": round(float(naive_ni), 1),
                "reported_actual_ni_m": round(float(act_ni), 1),
                "base_err_pct": round(float(base_err), 2),
                "naive_err_pct": round(float(naive_err), 2),
                "beat_naive": bool(abs(base_err) < abs(naive_err)),
            }
            if eid in ("HSBC", "STAN"):
                rec["pit_basis_note"] = (
                    "Restated IR Data Pack basis (not strict filing_date PiT): historical pre-cutoff "
                    "quarters include restated comparatives published after cutoff_date."
                )
            leaderboard.append(rec)

        # Accumulate unrounded floats first, then round once at serialization (fixes H1 drift)
        vb_rows = con.execute(
            """
            SELECT entity_id, run_id, scenario, period_end, component, net_inc_impact_m
            FROM variance_bridge
            ORDER BY CASE entity_id WHEN 'JPM' THEN 1 WHEN 'BAC' THEN 2 WHEN 'C' THEN 3 WHEN 'WFC' THEN 4 WHEN 'GS' THEN 5 WHEN 'MS' THEN 6 ELSE 7 END, entity_id, period_end, component;
            """
        ).fetchall()

        q_raw: dict[tuple[str, str, str, str], dict[str, object]] = {}
        ann_raw: dict[tuple[str, str, str], dict[str, object]] = {}
        for eid, run_id, scen, p_end, comp, impact in vb_rows:
            p_str = str(p_end)
            q_key = (eid, run_id, scen, p_str)
            if q_key not in q_raw:
                q_raw[q_key] = {
                    "entity_id": eid,
                    "run_id": run_id,
                    "scenario": scen,
                    "period_end": p_str,
                    "total_bridge_m": 0.0,
                }
            q_raw[q_key][comp] = float(impact)
            q_raw[q_key]["total_bridge_m"] = float(q_raw[q_key]["total_bridge_m"]) + float(impact)

            a_key = (eid, run_id, scen)
            if a_key not in ann_raw:
                ann_raw[a_key] = {
                    "entity_id": eid,
                    "run_id": run_id,
                    "scenario": scen,
                    "period_end": "FY25",
                    "total_bridge_m": 0.0,
                }
            ann_raw[a_key][comp] = float(ann_raw[a_key].get(comp, 0.0)) + float(impact)
            ann_raw[a_key]["total_bridge_m"] = float(ann_raw[a_key]["total_bridge_m"]) + float(impact)

        def _round_bridge(rec: dict[str, object]) -> dict[str, object]:
            out = {
                k: (round(v, 1) if isinstance(v, float) else v)
                for k, v in rec.items()
            }
            if rec.get("entity_id") == "BAC" and rec.get("run_id") == "FY25_PSEUDO_OOS":
                out["basis_note"] = (
                    "Jan 2026 Form 8-K PAM/ITC accounting change reclassifies ~$0.9B-$1.0B/qtr "
                    "between NIR and TAX in restated FY25 actuals vs. pre-change FY24 baseline (immaterial NI impact)."
                )
            return out

        sig_rows = con.execute(
            """
            SELECT entity_id, period_end, metric_id, item_name, amount_usd_m, filing_date, source_url
            FROM significant_items
            ORDER BY CASE entity_id WHEN 'JPM' THEN 1 WHEN 'BAC' THEN 2 WHEN 'C' THEN 3 WHEN 'WFC' THEN 4 WHEN 'GS' THEN 5 WHEN 'MS' THEN 6 ELSE 7 END, entity_id, period_end, metric_id;
            """
        ).fetchall()
        sig_items = [
            {
                "entity_id": eid,
                "period_end": str(p_end),
                "metric_id": mid,
                "description": desc,
                "amount_usd_m": round(float(amt), 1),
                "filing_date": str(f_date),
                "source_url": url,
            }
            for eid, p_end, mid, desc, amt, f_date, url in sig_rows
        ]

    annual_list = [_round_bridge(r) for r in ann_raw.values()]
    quarterly_list = [_round_bridge(r) for r in q_raw.values()]

    outputs = {
        "peers_summary.json": (
            {
                "generated_at_utc": generated_at,
                "comparison_warning": cross_warn,
                "excluded_peers": EXCLUDED_PEERS,
                "peers": peers,
            },
            len(peers),
        ),
        "backtest_leaderboard.json": (
            {
                "generated_at_utc": generated_at,
                "excluded_peers": EXCLUDED_PEERS,
                "records": leaderboard,
            },
            len(leaderboard),
        ),
        "variance_bridges.json": (
            {
                "generated_at_utc": generated_at,
                "excluded_peers": EXCLUDED_PEERS,
                "annual": annual_list,
                "quarterly": quarterly_list,
            },
            len(quarterly_list),
        ),
        "significant_items.json": (
            {
                "generated_at_utc": generated_at,
                "excluded_peers": EXCLUDED_PEERS,
                "items": sig_items,
            },
            len(sig_items),
        ),
    }

    summary: dict[str, tuple[int, int]] = {}
    for fname, (payload, count) in outputs.items():
        size_b = _write_json(out_path / fname, payload)
        summary[fname] = (size_b, count)
    return summary


if __name__ == "__main__":
    stats = export_all()
    print(f"Exported web JSON files to {WEB_DATA_DIR}:")
    for fname, (size_b, count) in stats.items():
        print(f"  {fname:28s}: {size_b:6d} bytes ({count} records)")
