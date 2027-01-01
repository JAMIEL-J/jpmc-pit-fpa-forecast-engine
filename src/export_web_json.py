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


BANK_META: dict[str, dict[str, str]] = {
    "JPM": {"name": "JPMorgan Chase & Co.", "business_model": "Universal"},
    "BAC": {"name": "Bank of America Corp.", "business_model": "Universal"},
    "C": {"name": "Citigroup Inc.", "business_model": "Universal"},
    "WFC": {"name": "Wells Fargo & Co.", "business_model": "Universal"},
    "GS": {"name": "Goldman Sachs Group", "business_model": "IB & Wealth"},
    "MS": {"name": "Morgan Stanley", "business_model": "IB & Wealth"},
    "HSBC": {"name": "HSBC Holdings plc", "business_model": "Universal"},
    "STAN": {"name": "Standard Chartered PLC", "business_model": "Universal"},
    "BCS": {"name": "Barclays plc", "business_model": "Universal"},
    "NWG": {"name": "NatWest Group plc", "business_model": "Universal"},
    "LYG": {"name": "Lloyds Banking Group plc", "business_model": "Universal"},
}

ENTITY_ORDER = ("JPM", "BAC", "C", "WFC", "GS", "MS", "HSBC", "STAN", "BCS", "NWG", "LYG")


def _safe_div(num: float | None, den: float | None, allow_nonpos_den: bool = False) -> float | None:
    if num is None or den is None:
        return None
    if den == 0 or (not allow_nonpos_den and den <= 0):
        return None
    return round(float(num) / float(den), 4)


def _compute_ratios(m: dict[str, float | None]) -> dict[str, float | None]:
    rev = m.get("NET_REV")
    return {
        "nii_mix_pct": _safe_div(m.get("NII"), rev),
        "nir_mix_pct": _safe_div(m.get("NIR"), rev),
        "efficiency_ratio": _safe_div(m.get("NIE"), rev),
        "credit_cost_pct": _safe_div(m.get("PCL"), rev),
        "effective_tax_rate": _safe_div(m.get("TAX"), m.get("PTI")),
        "comp_ratio": _safe_div(m.get("NIE_COMP"), rev),
    }


def _build_bank_compare(con: object, generated_at: str) -> tuple[dict[str, object], int]:
    """Build web/public/data/bank_compare.json across all 8 G-SIB entities."""
    import math

    q_rows = con.execute(
        """
        SELECT entity_id, accounting_std, reporting_ccy, period_end, metric_id, value_usd_m
        FROM v_pit_2026_11_06
        WHERE segment = 'CONSOLIDATED'
          AND period_end >= DATE '2022-03-31'
        ORDER BY entity_id, period_end, metric_id;
        """
    ).fetchall()

    by_ent_p: dict[str, dict[str, dict[str, float]]] = {}
    ent_std: dict[str, str] = {}
    ent_ccy: dict[str, str] = {}
    for eid, std, ccy, p_end, mid, val in q_rows:
        ent_std[eid] = str(std)
        ent_ccy[eid] = str(ccy)
        by_ent_p.setdefault(eid, {}).setdefault(str(p_end), {})[mid] = float(val)

    scen_rows = con.execute(
        """
        SELECT entity_id, scenario, SUM(forecast_usd_m)
        FROM forecast_runs
        WHERE run_id = 'FY25_PSEUDO_OOS' AND metric_id = 'NET_INC'
        GROUP BY entity_id, scenario;
        """
    ).fetchall()
    scen_map: dict[str, dict[str, float]] = {}
    for eid, scen, val in scen_rows:
        scen_map.setdefault(eid, {})[scen] = float(val)

    naive25_map = dict(
        con.execute(
            """
            SELECT entity_id, SUM(benchmark_usd_m)
            FROM model_benchmarks
            WHERE run_id = 'FY25_PSEUDO_OOS'
              AND benchmark_name = 'TRAILING_4Q_NAIVE'
              AND metric_id = 'NET_INC'
            GROUP BY entity_id;
            """
        ).fetchall()
    )

    bt_rows = con.execute(
        """
        WITH fcst AS (
            SELECT entity_id, run_id, SUM(forecast_usd_m) AS fcst_ni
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
        SELECT f.entity_id, f.run_id, f.fcst_ni, b.naive_ni, a.act_ni
        FROM fcst f
        JOIN bench b USING (entity_id, run_id)
        JOIN act a ON a.entity_id = f.entity_id
            AND a.fiscal_year = (CASE f.run_id WHEN 'FY24_ROLLING_ORIGIN' THEN 2024 ELSE 2025 END);
        """
    ).fetchall()
    bt_by_ent: dict[str, list[tuple[float, float, float]]] = {}
    for eid, _run_id, fcst_ni, naive_ni, act_ni in bt_rows:
        bt_by_ent.setdefault(eid, []).append((float(fcst_ni), float(naive_ni), float(act_ni)))

    banks: list[dict[str, object]] = []
    for eid in ENTITY_ORDER:
        if eid not in by_ent_p:
            continue
        periods = sorted(by_ent_p[eid])
        quarterly: list[dict[str, object]] = []
        base_rev = by_ent_p[eid][periods[0]].get("NET_REV")
        base_ni = by_ent_p[eid][periods[0]].get("NET_INC")

        for p_end in periods:
            raw = by_ent_p[eid][p_end]
            nii = raw.get("NII", 0.0)
            nir = raw.get("NIR", 0.0)
            net_rev = raw.get("NET_REV", 0.0)
            nie = raw.get("NIE", 0.0)
            nie_comp = raw.get("NIE_COMP")
            ppnr = net_rev - nie
            pcl = raw.get("PCL", 0.0)
            oth_imp = raw.get("OTHER_IMPAIRMENT", 0.0)
            assoc = raw.get("ASSOCIATES_JV", 0.0)
            pti = raw.get("PTI", 0.0)
            tax = raw.get("TAX", 0.0)
            net_inc = raw.get("NET_INC", 0.0)

            vals: dict[str, float | None] = {
                "NII": round(nii, 1),
                "NIR": round(nir, 1),
                "NET_REV": round(net_rev, 1),
                "NIE": round(nie, 1),
                "NIE_COMP": round(nie_comp, 1) if nie_comp is not None else None,
                "PPNR": round(ppnr, 1),
                "PCL": round(pcl, 1),
                "OTHER_IMPAIRMENT": round(oth_imp, 1),
                "ASSOCIATES_JV": round(assoc, 1),
                "PTI": round(pti, 1),
                "TAX": round(tax, 1),
                "NET_INC": round(net_inc, 1),
            }
            ratios = _compute_ratios(vals)
            net_rev_idx = round((net_rev / base_rev) * 100.0, 2) if (base_rev and base_rev > 0) else None
            net_inc_idx = round((net_inc / base_ni) * 100.0, 2) if (base_ni and base_ni > 0) else None
            quarterly.append(
                {
                    "period_end": p_end,
                    **vals,
                    **ratios,
                    "net_rev_idx": net_rev_idx,
                    "net_inc_idx": net_inc_idx,
                }
            )

        ltm_slice = quarterly[-4:]
        has_comp = all(q["NIE_COMP"] is not None for q in ltm_slice)
        ltm_vals: dict[str, float | None] = {}
        for k in ("NII", "NIR", "NET_REV", "NIE", "PPNR", "PCL", "OTHER_IMPAIRMENT", "ASSOCIATES_JV", "PTI", "TAX", "NET_INC"):
            ltm_vals[k] = round(sum(float(q[k] or 0.0) for q in ltm_slice), 1)
        ltm_vals["NIE_COMP"] = round(sum(float(q["NIE_COMP"] or 0.0) for q in ltm_slice), 1) if has_comp else None
        ltm_snap = {"period_end": f"LTM ({ltm_slice[-1]['period_end']})", **ltm_vals, **_compute_ratios(ltm_vals)}

        sc = scen_map.get(eid, {})
        bear = sc.get("BEAR")
        base = sc.get("BASE")
        bull = sc.get("BULL")
        naive25 = float(naive25_map[eid]) if eid in naive25_map else None
        act25 = round(sum(float(by_ent_p[eid][p].get("NET_INC", 0.0)) for p in periods if p.startswith("2025-")), 1)
        bear_down = round((bear - base) / base, 4) if (bear is not None and base and base > 0) else None
        bull_up = round((bull - base) / base, 4) if (bull is not None and base and base > 0) else None

        bt_pairs = bt_by_ent.get(eid, [])
        if bt_pairs:
            b_errs = [f - a for f, _n, a in bt_pairs]
            n_errs = [n - a for _f, n, a in bt_pairs]
            b_apes = [abs(f - a) / abs(a) for f, _n, a in bt_pairs if a != 0]
            n_apes = [abs(n - a) / abs(a) for _f, n, a in bt_pairs if a != 0]
            backtest_summary = {
                "mae_m": round(sum(abs(e) for e in b_errs) / len(b_errs), 1),
                "rmse_m": round(math.sqrt(sum(e * e for e in b_errs) / len(b_errs)), 1),
                "mape_pct": round(sum(b_apes) / len(b_apes), 4) if b_apes else None,
                "naive_mae_m": round(sum(abs(e) for e in n_errs) / len(n_errs), 1),
                "naive_rmse_m": round(math.sqrt(sum(e * e for e in n_errs) / len(n_errs)), 1),
                "naive_mape_pct": round(sum(n_apes) / len(n_apes), 4) if n_apes else None,
                "runs": len(bt_pairs),
            }
        else:
            backtest_summary = {
                "mae_m": None,
                "rmse_m": None,
                "mape_pct": None,
                "naive_mae_m": None,
                "naive_rmse_m": None,
                "naive_mape_pct": None,
                "runs": 0,
            }

        meta = BANK_META[eid]
        banks.append(
            {
                "entity_id": eid,
                "name": meta["name"],
                "accounting_std": ent_std[eid],
                "reporting_ccy": ent_ccy[eid],
                "business_model": meta["business_model"],
                "latest_period_end": periods[-1],
                "latest_qtr": quarterly[-1],
                "ltm": ltm_snap,
                "fy25_actual_ni_m": act25,
                "scenarios_fy25": {
                    "BEAR": round(bear, 1) if bear is not None else None,
                    "BASE": round(base, 1) if base is not None else None,
                    "BULL": round(bull, 1) if bull is not None else None,
                    "NAIVE": round(naive25, 1) if naive25 is not None else None,
                    "ACTUAL": act25,
                    "bear_downside_pct": bear_down,
                    "bull_upside_pct": bull_up,
                },
                "backtest": backtest_summary,
                "quarterly": quarterly,
            }
        )

    payload = {
        "generated_at_utc": generated_at,
        "excluded_peers": EXCLUDED_PEERS,
        "methodology_notes": {
            "formulas": {
                "PPNR": "NET_REV - NIE",
                "nii_mix_pct": "NII / NET_REV",
                "nir_mix_pct": "NIR / NET_REV",
                "efficiency_ratio": "NIE / NET_REV",
                "credit_cost_pct": "PCL / NET_REV",
                "effective_tax_rate": "TAX / PTI (null when PTI <= 0)",
                "comp_ratio": "NIE_COMP / NET_REV (null for IFRS 9 banks; not disclosed quarterly)",
                "bear_downside_pct": "(BEAR - BASE) / BASE (FY25 NET_INC)",
                "bull_upside_pct": "(BULL - BASE) / BASE (FY25 NET_INC)",
                "indexed_trend": "Series indexed to 2022-03-31 = 100.0 (null if base <= 0)",
            },
            "regime_caveat": (
                "US GAAP banks apply CECL (ASC 326), recognizing lifetime expected credit losses upfront at origination. "
                "IFRS 9 banks (HSBC, STAN, BCS, NWG, LYG) recognize 12-month ECL in Stage 1 and lifetime ECL only in Stages 2/3, and "
                "include ASSOCIATES_JV / OTHER_IMPAIRMENT before PTI. For LYG (6-K IMS), ASSOCIATES_JV stores Restructuring + Volatility & other items. "
                "Compare PPNR for pre-provision operating parity."
            ),
            "balance_sheet_coverage_note": (
                "All 11 banks (JPM, BAC, C, WFC, GS, MS, HSBC, STAN, BCS, NWG, LYG): 19/19 quarters (2022-03-31..2026-09-30) "
                "for A, L, E, Loans, Deposits ($0.00M/£0.00M A=L+E) and CET1_RATIO (Standardized for US GAAP; zero QoQ jumps > 1.5pp)."
            ),
            "business_model_caveat": (
                "IB & Wealth peers (GS, MS) carry smaller traditional loan books than Universal banks "
                "(JPM, BAC, C, WFC, HSBC, STAN, BCS, NWG, LYG), so lower PCL / NET_REV reflects business mix rather than superior underwriting. "
                "BCS (Barclays) is classified Universal but carries a material Corporate & Investment Bank mix. "
                "GBP-reporting peers (BCS, NWG, LYG) are translated to USD via FRED DEXUSUK (quarterly avg for flows, EOP for stocks)."
            ),
            "not_ingested_ratios": [
                "CET1",
                "RWA",
                "LCR",
                "NIM",
                "PCL / Total Loans",
                "Loans / Deposits",
            ],
        },
        "banks": banks,
    }
    return payload, len(banks)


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

        bank_compare_payload, bank_compare_count = _build_bank_compare(con, generated_at)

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
        "bank_compare.json": (
            bank_compare_payload,
            bank_compare_count,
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
