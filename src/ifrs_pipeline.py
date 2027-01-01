"""IFRS 9 forecast engine, additive variance bridge, and 6-tab live-formula Excel builder.

Scoped strictly to IFRS_9 entities (HSBC, STAN) so the 6 active US GAAP banks
(JPM, BAC, C, WFC, GS, MS) remain bit-for-bit untouched.

Key IFRS 9 rules (no silent approximations):
  - No NIE_COMP split in quarterly IR Data Packs -> total-NIE inflation path
    (`base_nie * other_exp_inflation`) and `Comp Ratio = "N/A — not disclosed quarterly"`.
  - Explicit pre-PTI bridge lines: `OTHER_IMPAIRMENT` (positive = expense) and
    `ASSOCIATES_JV` (signed: positive = profit, negative = loss), forecast at
    trailing-4Q run-rate so `NET_REV - NIE - PCL - OTHER_IMPAIRMENT + ASSOCIATES_JV == PTI`
    ties to $0.00M in both Python and LibreOffice Excel.
  - Because historical IR Data Packs carry their latest restated publication date,
    rolling-origin anchors filter strictly by `period_end <= last_pre_cutoff_quarter`
    (explicitly disclosed on 01_Exec_Summary and 03_Drivers_Assumptions).
"""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import openpyxl
import pandas as pd
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.build_excel import (
    BORDER_DATA,
    BORDER_TOTAL,
    FILL_INPUT_BOX,
    FILL_PASS,
    FILL_SUBHEADER,
    FILL_TOTAL,
    FMT_CCY,
    FMT_DEC,
    FMT_PCT,
    FONT_FORMULA,
    FONT_FORMULA_BOLD,
    FONT_INPUT,
    FONT_LINK,
    FONT_LINK_BOLD,
    FONT_SECTION,
    FONT_SUBTITLE,
    FONT_TITLE,
    OUTPUT_DIR,
    _auto_fit_columns,
    _style_header_row,
    recalculate_with_libreoffice,
)
from src.config import CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD
from src.db import DB_PATH, get_connection, init_db
from src.model_engine import (
    NEG_PCL_BEAR_RATE,
    SCENARIOS,
    STATUTORY_TAX_RATE,
    _load_macro_anchor,
)

IFRS_ENTITIES = ("HSBC", "STAN", "BCS", "NWG", "LYG")
IFRS_NAMES: dict[str, str] = {
    "HSBC": "HSBC Holdings plc",
    "STAN": "Standard Chartered PLC",
    "BCS": "Barclays plc",
    "NWG": "NatWest Group plc",
    "LYG": "Lloyds Banking Group plc",
}
IFRS_SHORT: dict[str, str] = {
    "HSBC": "HSBC Holdings",
    "STAN": "Standard Chartered",
    "BCS": "Barclays",
    "NWG": "NatWest Group",
    "LYG": "Lloyds Banking Group",
}
IFRS_MIN_NI_FLOOR: dict[str, int] = {
    "HSBC": 1000,
    "STAN": 100,
    "BCS": 100,
    "NWG": 100,
    "LYG": 100,
}

IFRS_FORECAST_METRICS = (
    "NII",
    "NIR",
    "NET_REV",
    "NIE",
    "PPNR",
    "PCL",
    "OTHER_IMPAIRMENT",
    "ASSOCIATES_JV",
    "PTI",
    "TAX",
    "NET_INC",
)


def _load_ifrs_actuals(
    entity_id: str, max_period_end: str, db_path: Path | str = DB_PATH
) -> pd.DataFrame:
    """Load consolidated IFRS_9 USD actuals with period_end <= max_period_end."""
    with get_connection(db_path) as con:
        df = con.execute(
            f"""
            SELECT period_end, fiscal_year, fiscal_quarter, metric_id, value_usd_m
            FROM raw_sec_line_items
            WHERE entity_id = ?
              AND accounting_std = 'IFRS_9'
              AND segment = 'CONSOLIDATED'
              AND period_end <= DATE '{max_period_end}'
            QUALIFY ROW_NUMBER() OVER (
                PARTITION BY entity_id, metric_id, segment, period_end
                ORDER BY filing_date DESC
            ) = 1
            ORDER BY period_end, metric_id;
            """,
            [entity_id],
        ).df()

    piv = (
        df.pivot(
            index=["period_end", "fiscal_year", "fiscal_quarter"],
            columns="metric_id",
            values="value_usd_m",
        )
        .reset_index()
        .sort_values("period_end")
        .reset_index(drop=True)
    )
    for col in ("OTHER_IMPAIRMENT", "ASSOCIATES_JV"):
        if col not in piv.columns:
            piv[col] = 0.0
        else:
            piv[col] = piv[col].fillna(0.0)
    piv["PPNR"] = piv["NET_REV"] - piv["NIE"]
    return piv


def _nir_weights(actuals: pd.DataFrame) -> dict[int, float]:
    q_means = actuals.groupby("fiscal_quarter")["NIR"].mean().to_dict()
    overall = sum(q_means.values()) / len(q_means)
    return {int(q): float(val / overall) for q, val in q_means.items()}


def run_ifrs_forecasts(db_path: Path | str = DB_PATH) -> tuple[int, int]:
    """Generate FY24, FY25, and FY26 9+3 forecasts + naive benchmarks for HSBC and STAN."""
    init_db(db_path)
    run_specs = [
        ("FY24_ROLLING_ORIGIN", "2023-12-31", "2023-09-30", [(date(2024, 3, 31), 1), (date(2024, 6, 30), 2), (date(2024, 9, 30), 3), (date(2024, 12, 31), 4)]),
        ("FY25_PSEUDO_OOS", "2024-12-31", "2024-09-30", [(date(2025, 3, 31), 1), (date(2025, 6, 30), 2), (date(2025, 9, 30), 3), (date(2025, 12, 31), 4)]),
        ("FY26_9P3_ROLLING", CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD, [(date(2026, 12, 31), 4)]),
    ]

    fcst_rows: list[dict[str, object]] = []
    bench_rows: list[dict[str, object]] = []

    for eid in IFRS_ENTITIES:
        for run_id, cutoff_date, max_period, targets in run_specs:
            actuals = _load_ifrs_actuals(eid, max_period, db_path)
            macro = _load_macro_anchor(cutoff_date, db_path)
            t4 = actuals.tail(4)

            base_nii = float(t4["NII"].mean())
            base_nir = float(t4["NIR"].mean())
            base_nie = float(t4["NIE"].mean())
            base_pcl = float(t4["PCL"].mean())
            base_oth_imp = float(t4["OTHER_IMPAIRMENT"].mean())
            base_assoc = float(t4["ASSOCIATES_JV"].mean())
            base_net_rev = base_nii + base_nir

            pti_sum = float(t4["PTI"].sum())
            raw_tax = float(t4["TAX"].sum() / pti_sum) if pti_sum > 0 else STATUTORY_TAX_RATE
            eff_tax = float(min(max(raw_tax, 0.18), 0.25))
            nir_w = _nir_weights(actuals)

            pos_hist_pcl = actuals.loc[actuals["PCL"] > 0, "PCL"]
            med_pcl = float(pos_hist_pcl.median()) if not pos_hist_pcl.empty else 0.0

            for scen in SCENARIOS.values():
                nii_factor = 1.0 + scen.nii_rate_sens_per_pp * scen.rate_shift_pp * (1.0 - scen.deposit_beta)
                pcl_mult = max(0.75, 1.0 + 0.35 * (macro["unrate_delta_pp"] + scen.unrate_shift_pp))

                for tgt_d, fq in targets:
                    nii = base_nii * nii_factor
                    nir = base_nir * nir_w[fq] * scen.nir_growth
                    net_rev = nii + nir
                    nie = base_nie * scen.other_exp_inflation
                    ppnr = net_rev - nie

                    if base_pcl > 0:
                        pcl = base_pcl * pcl_mult
                    elif med_pcl > 0:
                        pcl = med_pcl * pcl_mult
                    else:
                        pcl = NEG_PCL_BEAR_RATE * base_net_rev if scen.name == "BEAR" else 0.0

                    oth_imp = base_oth_imp
                    assoc = base_assoc
                    pti = ppnr - pcl - oth_imp + assoc
                    tax = pti * eff_tax
                    net_inc = pti - tax

                    vals = {
                        "NII": nii,
                        "NIR": nir,
                        "NET_REV": net_rev,
                        "NIE": nie,
                        "PPNR": ppnr,
                        "PCL": pcl,
                        "OTHER_IMPAIRMENT": oth_imp,
                        "ASSOCIATES_JV": assoc,
                        "PTI": pti,
                        "TAX": tax,
                        "NET_INC": net_inc,
                    }
                    for mid in IFRS_FORECAST_METRICS:
                        fcst_rows.append(
                            {
                                "run_id": run_id,
                                "entity_id": eid,
                                "cutoff_date": cutoff_date,
                                "scenario": scen.name,
                                "target_period": tgt_d.isoformat(),
                                "metric_id": mid,
                                "forecast_usd_m": round(vals[mid], 4),
                            }
                        )

            naive_vals = {m: float(t4[m].mean()) for m in IFRS_FORECAST_METRICS}
            for tgt_d, _fq in targets:
                for mid in IFRS_FORECAST_METRICS:
                    bench_rows.append(
                        {
                            "run_id": run_id,
                            "entity_id": eid,
                            "cutoff_date": cutoff_date,
                            "benchmark_name": "TRAILING_4Q_NAIVE",
                            "target_period": tgt_d.isoformat(),
                            "metric_id": mid,
                            "benchmark_usd_m": round(naive_vals[mid], 4),
                        }
                    )

    df_f = pd.DataFrame(fcst_rows)
    df_b = pd.DataFrame(bench_rows)
    with get_connection(db_path) as con:
        ph = ",".join("?" for _ in IFRS_ENTITIES)
        con.execute(f"DELETE FROM forecast_runs WHERE entity_id IN ({ph});", list(IFRS_ENTITIES))
        con.execute(f"DELETE FROM model_benchmarks WHERE entity_id IN ({ph});", list(IFRS_ENTITIES))
        con.register("ifrs_fcst_df", df_f)
        con.execute(
            """
            INSERT INTO forecast_runs (
                run_id, entity_id, cutoff_date, scenario, target_period, metric_id, forecast_usd_m
            )
            SELECT run_id, entity_id, CAST(cutoff_date AS DATE), scenario, CAST(target_period AS DATE), metric_id, forecast_usd_m
            FROM ifrs_fcst_df;
            """
        )
        con.register("ifrs_bench_df", df_b)
        con.execute(
            """
            INSERT INTO model_benchmarks (
                run_id, entity_id, benchmark_name, target_period, metric_id, benchmark_usd_m
            )
            SELECT run_id, entity_id, benchmark_name, CAST(target_period AS DATE), metric_id, benchmark_usd_m
            FROM ifrs_bench_df;
            """
        )

    return len(df_f), len(df_b)


def build_ifrs_bridges(db_path: Path | str = DB_PATH) -> int:
    """Compute FY25 additive NI variance bridge for HSBC and STAN with explicit IFRS lines."""
    rows: list[dict[str, object]] = []
    with get_connection(db_path) as con:
        for eid in IFRS_ENTITIES:
            act_df = _load_ifrs_actuals(eid, "2025-12-31", db_path)
            act_25 = act_df[act_df["fiscal_year"] == 2025].copy()
            act_25["period_end_str"] = act_25["period_end"].astype(str).str[:10]
            act_map = {r.period_end_str: r for r in act_25.itertuples(index=False)}

            fcst_df = con.execute(
                """
                SELECT target_period, metric_id, forecast_usd_m
                FROM forecast_runs
                WHERE run_id = 'FY25_PSEUDO_OOS' AND entity_id = ? AND scenario = 'BASE';
                """,
                [eid],
            ).df()
            fcst_piv = fcst_df.pivot(index="target_period", columns="metric_id", values="forecast_usd_m")

            for p_end, f_row in fcst_piv.iterrows():
                p_str = str(p_end)[:10]
                a = act_map[p_str]
                comps = {
                    "NII_VAR": (float(f_row["NII"]), float(a.NII), float(a.NII) - float(f_row["NII"])),
                    "NIR_VAR": (float(f_row["NIR"]), float(a.NIR), float(a.NIR) - float(f_row["NIR"])),
                    "NIE_VAR": (float(f_row["NIE"]), float(a.NIE), -(float(a.NIE) - float(f_row["NIE"]))),
                    "PCL_VAR": (float(f_row["PCL"]), float(a.PCL), -(float(a.PCL) - float(f_row["PCL"]))),
                    "OTHER_IMPAIRMENT_VAR": (
                        float(f_row["OTHER_IMPAIRMENT"]),
                        float(a.OTHER_IMPAIRMENT),
                        -(float(a.OTHER_IMPAIRMENT) - float(f_row["OTHER_IMPAIRMENT"])),
                    ),
                    "ASSOCIATES_JV_VAR": (
                        float(f_row["ASSOCIATES_JV"]),
                        float(a.ASSOCIATES_JV),
                        float(a.ASSOCIATES_JV) - float(f_row["ASSOCIATES_JV"]),
                    ),
                    "TAX_VAR": (float(f_row["TAX"]), float(a.TAX), -(float(a.TAX) - float(f_row["TAX"]))),
                }
                for comp, (fv, av, impact) in comps.items():
                    rows.append(
                        {
                            "run_id": "FY25_PSEUDO_OOS",
                            "entity_id": eid,
                            "scenario": "BASE",
                            "period_end": p_str,
                            "component": comp,
                            "forecast_usd_m": round(fv, 4),
                            "actual_usd_m": round(av, 4),
                            "net_inc_impact_m": round(impact, 4),
                        }
                    )

        ph = ",".join("?" for _ in IFRS_ENTITIES)
        con.execute(f"DELETE FROM variance_bridge WHERE entity_id IN ({ph});", list(IFRS_ENTITIES))
        df_vb = pd.DataFrame(rows)
        con.register("ifrs_vb_df", df_vb)
        con.execute(
            """
            INSERT INTO variance_bridge (
                run_id, entity_id, scenario, period_end, component,
                forecast_usd_m, actual_usd_m, net_inc_impact_m
            )
            SELECT
                run_id, entity_id, scenario, CAST(period_end AS DATE), component,
                forecast_usd_m, actual_usd_m, net_inc_impact_m
            FROM ifrs_vb_df;
            """
        )
    return len(rows)


def _load_ifrs_macro(cutoff_date: str, max_obs: str, db_path: Path | str = DB_PATH) -> pd.DataFrame:
    with get_connection(db_path) as con:
        return con.execute(
            f"""
            WITH latest_v AS (
                SELECT series_id, obs_date, value
                FROM raw_fred_macro
                WHERE release_date <= DATE '{cutoff_date}'
                  AND obs_date <= DATE '{max_obs}'
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY series_id, obs_date ORDER BY release_date DESC
                ) = 1
            )
            SELECT
                DATE_TRUNC('quarter', obs_date) AS qtr,
                AVG(CASE WHEN series_id = 'DFF' THEN value END) AS dff,
                AVG(CASE WHEN series_id = 'UNRATE' THEN value END) AS unrate
            FROM latest_v
            GROUP BY 1
            ORDER BY 1;
            """
        ).df()


def build_ifrs_workbook(entity_id: str, db_path: Path | str = DB_PATH) -> tuple[Path, bool]:
    """Build 6-tab live-formula LibreOffice-recalculated Excel workbook for HSBC or STAN."""
    hist = _load_ifrs_actuals(entity_id, CURRENT_MAX_PERIOD, db_path)
    macro_q24 = _load_ifrs_macro("2024-12-31", "2024-12-31", db_path)
    macro_q26 = _load_ifrs_macro(CURRENT_CUTOFF_DATE, CURRENT_MAX_PERIOD, db_path)

    pos_25 = hist[hist["period_end"].astype(str).str[:10] <= "2024-09-30"]
    pos_25_pcl = pos_25.loc[pos_25["PCL"] > 0, "PCL"]
    med_pcl_25 = float(pos_25_pcl.median()) if not pos_25_pcl.empty else 0.0
    pos_26_pcl = hist.loc[hist["PCL"] > 0, "PCL"]
    med_pcl_26 = float(pos_26_pcl.median()) if not pos_26_pcl.empty else 0.0

    wb = openpyxl.Workbook()
    default_ws = wb.active

    # --- 02_Historical_Actuals ---
    ws_h = wb.create_sheet("02_Historical_Actuals")
    ws_h.freeze_panes = "C5"
    ws_h["A1"] = f"{IFRS_NAMES[entity_id]} (IFRS 9 · USD) — Consolidated Historical Actuals ($M)"
    ws_h["A1"].font = FONT_TITLE
    ws_h["A2"] = "Blue = Reported IR Data Pack / ALFRED Input, Black = Formula. Expenses (NIE, PCL, OTHER_IMPAIRMENT, TAX) positive."
    ws_h["A2"].font = FONT_SUBTITLE
    ws_h["A4"] = "Metric ID"
    ws_h["B4"] = "Line Item"

    quarters = list(hist.itertuples(index=False))
    annual_groups = [
        ("FY22", [i for i, q in enumerate(quarters) if q.fiscal_year == 2022]),
        ("FY23", [i for i, q in enumerate(quarters) if q.fiscal_year == 2023]),
        ("FY24", [i for i, q in enumerate(quarters) if q.fiscal_year == 2024]),
        ("FY25", [i for i, q in enumerate(quarters) if q.fiscal_year == 2025]),
        ("9M FY26", [i for i, q in enumerate(quarters) if q.fiscal_year == 2026]),
    ]
    h_map: dict[str, str] = {}
    q_cols: list[str] = []
    c_i = 3
    for q in quarters:
        cl = get_column_letter(c_i)
        ws_h.cell(row=4, column=c_i, value=f"Q{q.fiscal_quarter} '{str(q.fiscal_year)[2:]}")
        h_map[str(q.period_end)[:10]] = cl
        q_cols.append(cl)
        c_i += 1
    for lbl, _ in annual_groups:
        cl = get_column_letter(c_i)
        ws_h.cell(row=4, column=c_i, value=lbl)
        h_map[lbl] = cl
        c_i += 1
    _style_header_row(ws_h, 4, 1, c_i - 1)

    h_specs = [
        ("NII", "Net Interest Income", "input", FMT_CCY),
        ("NIR", "Noninterest Revenue", "input", FMT_CCY),
        ("NET_REV", "Net Revenue (Derived)", "formula", FMT_CCY),
        ("NIE", "Operating Expenses (Total, positive)", "input", FMT_CCY),
        ("PPNR", "Pre-Provision Net Revenue (PPNR)", "formula", FMT_CCY),
        ("PCL", "Expected Credit Losses (IFRS 9, positive)", "input", FMT_CCY),
        ("OTHER_IMPAIRMENT", "Other Impairment (non-credit, positive)", "input", FMT_CCY),
        ("ASSOCIATES_JV", "Pre-PTI Bridge (Restruct. / Vol. & Other)" if entity_id == "LYG" else "Share of Profit in Associates & JVs (signed)", "input", FMT_CCY),
        ("PTI", "Pre-Tax Income (Derived)", "formula", FMT_CCY),
        ("TAX", "Income Tax Expense (positive)", "input", FMT_CCY),
        ("NET_INC", "Profit for the Period (Derived)", "formula", FMT_CCY),
        ("EFF_RATIO", "Efficiency Ratio (NIE / Net Rev)", "formula", FMT_PCT),
        ("REP_NET_REV", "Reported Net Revenue (IR Data Pack)", "input", FMT_CCY),
        ("REP_PTI", "Reported Pre-Tax Income (IR Data Pack)", "input", FMT_CCY),
        ("REP_NET_INC", "Reported Profit for the Period (IR Data Pack)", "input", FMT_CCY),
        ("MAC_DFF_V24", "ALFRED DFF (2024-12-31 Vintage, %)", "macro24_dff", FMT_DEC),
        ("MAC_UNRATE_V24", "ALFRED UNRATE (2024-12-31 Vintage, %)", "macro24_unrate", FMT_DEC),
        ("MAC_DFF", f"ALFRED DFF ({CURRENT_CUTOFF_DATE} Vintage, %)", "macro26_dff", FMT_DEC),
        ("MAC_UNRATE", f"ALFRED UNRATE ({CURRENT_CUTOFF_DATE} Vintage, %)", "macro26_unrate", FMT_DEC),
    ]
    h_row = {m: 5 + i for i, (m, *_r) in enumerate(h_specs)}
    m24_by = {str(r.qtr)[:7]: r for r in macro_q24.itertuples(index=False)}
    m26_by = {str(r.qtr)[:7]: r for r in macro_q26.itertuples(index=False)}

    for mid, label, kind, fmt in h_specs:
        r = h_row[mid]
        bold = mid in ("NET_REV", "PPNR", "PTI", "NET_INC")
        ws_h.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws_h.cell(row=r, column=2, value=label).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        for q_i, q in enumerate(quarters):
            c = 3 + q_i
            cl = get_column_letter(c)
            q_ym = f"{q.fiscal_year}-{(q.fiscal_quarter - 1) * 3 + 1:02d}"
            cell = ws_h.cell(row=r, column=c)
            if kind == "input":
                src = {"REP_NET_REV": "NET_REV", "REP_PTI": "PTI", "REP_NET_INC": "NET_INC"}.get(mid, mid)
                cell.value = float(getattr(q, src))
                cell.font = FONT_INPUT
            elif kind.startswith("macro24_"):
                mr = m24_by.get(q_ym)
                cell.value = float(getattr(mr, kind.split("_", 1)[1])) if mr is not None else 0.0
                cell.font = FONT_INPUT
            elif kind.startswith("macro26_"):
                mr = m26_by.get(q_ym)
                cell.value = float(getattr(mr, kind.split("_", 1)[1])) if mr is not None else 0.0
                cell.font = FONT_INPUT
            else:
                exprs = {
                    "NET_REV": f"={cl}{h_row['NII']}+{cl}{h_row['NIR']}",
                    "PPNR": f"={cl}{h_row['NET_REV']}-{cl}{h_row['NIE']}",
                    "PTI": f"={cl}{h_row['PPNR']}-{cl}{h_row['PCL']}-{cl}{h_row['OTHER_IMPAIRMENT']}+{cl}{h_row['ASSOCIATES_JV']}",
                    "NET_INC": f"={cl}{h_row['PTI']}-{cl}{h_row['TAX']}",
                    "EFF_RATIO": f"={cl}{h_row['NIE']}/{cl}{h_row['NET_REV']}",
                }
                cell.value = exprs[mid]
                cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
            cell.number_format = fmt
            cell.border = BORDER_TOTAL if bold else BORDER_DATA

        for a_i, (lbl, idxs) in enumerate(annual_groups):
            c = 3 + len(quarters) + a_i
            cl = get_column_letter(c)
            c1, c2 = q_cols[idxs[0]], q_cols[idxs[-1]]
            cell = ws_h.cell(row=r, column=c)
            if mid == "EFF_RATIO":
                cell.value = f"={cl}{h_row['NIE']}/{cl}{h_row['NET_REV']}"
            elif kind.startswith("macro"):
                cell.value = f"=AVERAGE({c1}{r}:{c2}{r})"
            else:
                cell.value = f"=SUM({c1}{r}:{c2}{r})"
            cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
            cell.number_format = fmt
            cell.fill = FILL_TOTAL
            cell.border = BORDER_TOTAL if bold else BORDER_DATA
    _auto_fit_columns(ws_h)

    # --- 03_Drivers_Assumptions ---
    ws_d = wb.create_sheet("03_Drivers_Assumptions")
    ws_d.freeze_panes = "A4"
    ws_d["A1"] = f"{IFRS_NAMES[entity_id]} (IFRS 9 · USD) — Drivers, Scenario Switch & Calibration Anchors"
    ws_d["A1"].font = FONT_TITLE
    ws_d["A2"] = "Total-NIE inflation path (no quarterly NIE_COMP disclosure in IR Data Packs). Explicit IFRS pre-PTI bridge."
    ws_d["A2"].font = FONT_SUBTITLE

    ws_d["B4"] = "Active Scenario Selector"
    ws_d["B4"].font = FONT_SECTION
    ws_d["C4"] = "BASE"
    ws_d["C4"].font = FONT_INPUT
    ws_d["C4"].fill = FILL_INPUT_BOX
    ws_d["C4"].alignment = Alignment(horizontal="center")
    ws_d["D4"] = "Valid options: BASE, BULL, BEAR"
    ws_d["D4"].font = FONT_SUBTITLE

    for idx, h in enumerate(["Parameter", "BASE", "BULL", "BEAR", "Active (Formula)", "Notes"], start=1):
        ws_d.cell(row=6, column=idx, value=h)
    _style_header_row(ws_d, 6, 1, 6)

    refs: dict[str, str] = {"ACTIVE_SCEN": "03_Drivers_Assumptions!$C$4"}
    p_rows = [
        ("Deposit Beta (Pass-Through)", "deposit_beta", FMT_DEC, "BEAR=0.25 sticky floor amplifies rate-cut drag"),
        ("NII Rate Sensitivity / 100 bps", "nii_rate_sens_per_pp", FMT_DEC, "NII sensitivity per 1.00 pp rate move"),
        ("Scenario Rate Shift (pp)", "rate_shift_pp", FMT_DEC, "Incremental Fed Funds shock"),
        ("NIR Growth Factor", "nir_growth", FMT_DEC, "Multiplier on seasonal NIR"),
        ("Operating Expense Inflation (Total NIE)", "other_exp_inflation", FMT_DEC, "Total-NIE path (no NIE_COMP split)"),
        ("Unemployment Shift (pp)", "unrate_shift_pp", FMT_DEC, "Scenario unemployment delta"),
    ]
    for i, (label, attr, fmt, note) in enumerate(p_rows):
        r = 7 + i
        ws_d.cell(row=r, column=1, value=label).font = FONT_FORMULA
        for col_i, sn in enumerate(("BASE", "BULL", "BEAR"), start=2):
            c = ws_d.cell(row=r, column=col_i, value=float(getattr(SCENARIOS[sn], attr)))
            c.font = FONT_INPUT
            c.number_format = fmt
            refs[f"{attr}_{sn}"] = f"03_Drivers_Assumptions!${get_column_letter(col_i)}${r}"
        ac = ws_d.cell(row=r, column=5, value=f"=INDEX(B{r}:D{r},1,MATCH($C$4,$B$6:$D$6,0))")
        ac.font = FONT_FORMULA_BOLD
        ac.number_format = fmt
        ac.fill = FILL_TOTAL
        ws_d.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[f"{attr}_ACTIVE"] = f"03_Drivers_Assumptions!$E${r}"

    consts = [
        ("PCL Unrate Multiplier", 0.35, FMT_DEC, "ECL sensitivity per 1.00 pp UNRATE shift", "PCL_MULT"),
        ("PCL Multiplier Floor", 0.75, FMT_DEC, "Minimum credit provision stress floor", "PCL_FLOOR"),
        ("Effective Tax Rate Floor", 0.18, FMT_PCT, "Minimum effective tax rate", "TAX_FLOOR"),
        ("Effective Tax Rate Cap", 0.25, FMT_PCT, "Maximum effective tax rate", "TAX_CAP"),
        ("Negative-PCL BEAR Stress Rate", 0.02, FMT_PCT, "BEAR ECL % of Net Rev when trailing ECL <= 0", "NEG_PCL_RATE"),
    ]
    for i, (label, val, fmt, note, key) in enumerate(consts):
        r = 14 + i
        ws_d.cell(row=r, column=1, value=label).font = FONT_FORMULA
        c = ws_d.cell(row=r, column=2, value=val)
        c.font = FONT_INPUT
        c.number_format = fmt
        ws_d.cell(row=r, column=6, value=note).font = FONT_SUBTITLE
        refs[key] = f"03_Drivers_Assumptions!$B${r}"

    ws_d["A21"] = "Live Calibration Anchors (period_end-filtered; restated IR Data Packs)"
    ws_d["A21"].font = FONT_SECTION
    for idx, h in enumerate(["Anchor / Metric", "FY25_PSEUDO_OOS", "FY26_9P3_ROLLING", "Notes"], start=1):
        ws_d.cell(row=22, column=idx, value=h)
    _style_header_row(ws_d, 22, 1, 4, fill=FILL_SUBHEADER)

    c25_t1, c25_t4 = h_map["2023-12-31"], h_map["2024-09-30"]
    c26_t1, c26_t4 = h_map["2025-12-31"], h_map["2026-09-30"]

    def _qa(m: str, cols: list[str]) -> str:
        return f"AVERAGE({','.join(f'02_Historical_Actuals!{c}{h_row[m]}' for c in cols)})"

    q1_25 = [h_map[p] for p in ("2022-03-31", "2023-03-31", "2024-03-31") if p in h_map]
    q2_25 = [h_map[p] for p in ("2022-06-30", "2023-06-30", "2024-06-30") if p in h_map]
    q3_25 = [h_map[p] for p in ("2022-09-30", "2023-09-30", "2024-09-30") if p in h_map]
    q4_25 = [h_map[p] for p in ("2022-12-31", "2023-12-31") if p in h_map]
    q1_26 = [h_map[p] for p in ("2022-03-31", "2023-03-31", "2024-03-31", "2025-03-31", "2026-03-31") if p in h_map]
    q2_26 = [h_map[p] for p in ("2022-06-30", "2023-06-30", "2024-06-30", "2025-06-30", "2026-06-30") if p in h_map]
    q3_26 = [h_map[p] for p in ("2022-09-30", "2023-09-30", "2024-09-30", "2025-09-30", "2026-09-30") if p in h_map]
    q4_26 = [h_map[p] for p in ("2022-12-31", "2023-12-31", "2024-12-31", "2025-12-31") if p in h_map]
    nir_m25 = f"AVERAGE({_qa('NIR', q1_25)},{_qa('NIR', q2_25)},{_qa('NIR', q3_25)},{_qa('NIR', q4_25)})"
    nir_m26 = f"AVERAGE({_qa('NIR', q1_26)},{_qa('NIR', q2_26)},{_qa('NIR', q3_26)},{_qa('NIR', q4_26)})"

    anchors = [
        ("Trailing 4Q NII ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['NII']}:{c25_t4}{h_row['NII']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['NII']}:{c26_t4}{h_row['NII']})", FMT_CCY, "BASE_NII"),
        ("Trailing 4Q NIR ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['NIR']}:{c25_t4}{h_row['NIR']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['NIR']}:{c26_t4}{h_row['NIR']})", FMT_CCY, "BASE_NIR"),
        ("Trailing 4Q Total NIE ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['NIE']}:{c25_t4}{h_row['NIE']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['NIE']}:{c26_t4}{h_row['NIE']})", FMT_CCY, "BASE_NIE"),
        ("Trailing 4Q ECL / PCL ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['PCL']}:{c25_t4}{h_row['PCL']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['PCL']}:{c26_t4}{h_row['PCL']})", FMT_CCY, "BASE_PCL"),
        ("Trailing 4Q Other Impairment ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['OTHER_IMPAIRMENT']}:{c25_t4}{h_row['OTHER_IMPAIRMENT']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['OTHER_IMPAIRMENT']}:{c26_t4}{h_row['OTHER_IMPAIRMENT']})", FMT_CCY, "BASE_OTH_IMP"),
        ("Trailing 4Q Pre-PTI Bridge ($M)" if entity_id == "LYG" else "Trailing 4Q Associates & JVs ($M)", f"=AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['ASSOCIATES_JV']}:{c25_t4}{h_row['ASSOCIATES_JV']})", f"=AVERAGE('02_Historical_Actuals'!{c26_t1}{h_row['ASSOCIATES_JV']}:{c26_t4}{h_row['ASSOCIATES_JV']})", FMT_CCY, "BASE_ASSOC"),
        ("Trailing 4Q Effective Tax Rate", f"=SUM('02_Historical_Actuals'!{c25_t1}{h_row['TAX']}:{c25_t4}{h_row['TAX']})/SUM('02_Historical_Actuals'!{c25_t1}{h_row['PTI']}:{c25_t4}{h_row['PTI']})", f"=SUM('02_Historical_Actuals'!{c26_t1}{h_row['TAX']}:{c26_t4}{h_row['TAX']})/SUM('02_Historical_Actuals'!{c26_t1}{h_row['PTI']}:{c26_t4}{h_row['PTI']})", FMT_PCT, "TAX_RAW"),
        ("ALFRED UNRATE Delta (pp)", f"='02_Historical_Actuals'!{h_map['2024-12-31']}{h_row['MAC_UNRATE_V24']}-AVERAGE('02_Historical_Actuals'!{h_map['2024-03-31']}{h_row['MAC_UNRATE_V24']}:{h_map['2024-12-31']}{h_row['MAC_UNRATE_V24']})", f"='02_Historical_Actuals'!{h_map['2026-09-30']}{h_row['MAC_UNRATE']}-AVERAGE('02_Historical_Actuals'!{h_map['2025-12-31']}{h_row['MAC_UNRATE']}:{h_map['2026-09-30']}{h_row['MAC_UNRATE']})", FMT_DEC, "UNRATE_DELTA"),
        ("NIR Seasonal Weight Q1", f"={_qa('NIR', q1_25)}/{nir_m25}", f"={_qa('NIR', q1_26)}/{nir_m26}", FMT_DEC, "NIR_W1"),
        ("NIR Seasonal Weight Q2", f"={_qa('NIR', q2_25)}/{nir_m25}", f"={_qa('NIR', q2_26)}/{nir_m26}", FMT_DEC, "NIR_W2"),
        ("NIR Seasonal Weight Q3", f"={_qa('NIR', q3_25)}/{nir_m25}", f"={_qa('NIR', q3_26)}/{nir_m26}", FMT_DEC, "NIR_W3"),
        ("NIR Seasonal Weight Q4", f"={_qa('NIR', q4_25)}/{nir_m25}", f"={_qa('NIR', q4_26)}/{nir_m26}", FMT_DEC, "NIR_W4"),
    ]
    for i, (label, e25, e26, fmt, key) in enumerate(anchors):
        r = 23 + i
        ws_d.cell(row=r, column=1, value=label).font = FONT_FORMULA
        for ci, ex in ((2, e25), (3, e26)):
            c = ws_d.cell(row=r, column=ci, value=ex)
            c.font = FONT_LINK
            c.number_format = fmt
        ws_d.cell(row=r, column=4, value="Live formula referencing 02_Historical_Actuals").font = FONT_SUBTITLE
        refs[f"{key}_25"] = f"03_Drivers_Assumptions!$B${r}"
        refs[f"{key}_26"] = f"03_Drivers_Assumptions!$C${r}"

    # Naive + MEDIAN_POS_PCL
    ws_d.cell(row=36, column=1, value="FY25 Naive Persistence Benchmark (4x Trailing 4Q NI)").font = FONT_FORMULA_BOLD
    cn = ws_d.cell(row=36, column=2, value=f"=4*AVERAGE('02_Historical_Actuals'!{c25_t1}{h_row['NET_INC']}:{c25_t4}{h_row['NET_INC']})")
    cn.font = FONT_LINK_BOLD
    cn.number_format = FMT_CCY
    refs["NAIVE_FY25_NI"] = "03_Drivers_Assumptions!$B$36"

    ws_d.cell(row=37, column=1, value="MEDIAN_POS_PCL (Positive Historical ECL Median, $M)").font = FONT_FORMULA
    for ci, mv in ((2, med_pcl_25), (3, med_pcl_26)):
        c = ws_d.cell(row=37, column=ci, value=mv)
        c.font = FONT_INPUT
        c.fill = FILL_INPUT_BOX
        c.number_format = FMT_CCY
    ws_d.cell(row=37, column=4, value="Fallback when Trailing 4Q ECL <= 0 (no _xlfn. functions)").font = FONT_SUBTITLE
    refs["MEDIAN_POS_PCL_25"] = "03_Drivers_Assumptions!$B$37"
    refs["MEDIAN_POS_PCL_26"] = "03_Drivers_Assumptions!$C$37"
    _auto_fit_columns(ws_d)

    # --- 04_Model_Forecast ---
    ws_f = wb.create_sheet("04_Model_Forecast")
    ws_f.freeze_panes = "C5"
    ws_f["A1"] = f"{IFRS_SHORT[entity_id]} (IFRS 9 · USD) — Bottom-Up FP&A Forecast (FY25 & FY26 9+3)"
    ws_f["A1"].font = FONT_TITLE
    ws_f["A2"] = "Total-NIE inflation path; explicit OTHER_IMPAIRMENT & ASSOCIATES_JV bridge before PTI."
    ws_f["A2"].font = FONT_SUBTITLE

    line_items = [
        ("NII", "Net Interest Income", FMT_CCY, False),
        ("NIR", "Noninterest Revenue", FMT_CCY, False),
        ("NET_REV", "Net Revenue", FMT_CCY, True),
        ("NIE", "Total Operating Expenses (NIE)", FMT_CCY, True),
        ("PPNR", "Pre-Provision Net Revenue (PPNR)", FMT_CCY, True),
        ("PCL", "Expected Credit Losses (IFRS 9)", FMT_CCY, False),
        ("OTHER_IMPAIRMENT", "Other Impairment (non-credit)", FMT_CCY, False),
        ("ASSOCIATES_JV", "Pre-PTI Bridge (Restruct. / Vol. & Other)" if entity_id == "LYG" else "Share of Profit in Associates & JVs", FMT_CCY, False),
        ("PTI", "Pre-Tax Income", FMT_CCY, True),
        ("TAX", "Income Tax Expense", FMT_CCY, False),
        ("NET_INC", "Profit for the Period", FMT_CCY, True),
        ("EFF_RATIO", "Efficiency Ratio", FMT_PCT, False),
    ]

    def _write_col(col: int, rmap: dict[str, int], rsuf: str, q_num: int, ssuf: str) -> None:
        cl = get_column_letter(col)
        beta = refs[f"deposit_beta_{ssuf}"]
        sens = refs[f"nii_rate_sens_per_pp_{ssuf}"]
        rshift = refs[f"rate_shift_pp_{ssuf}"]
        nir_g = refs[f"nir_growth_{ssuf}"]
        exp_i = refs[f"other_exp_inflation_{ssuf}"]
        ushift = refs[f"unrate_shift_pp_{ssuf}"]
        base_nii = refs[f"BASE_NII_{rsuf}"]
        base_nir = refs[f"BASE_NIR_{rsuf}"]
        base_nie = refs[f"BASE_NIE_{rsuf}"]
        base_pcl = refs[f"BASE_PCL_{rsuf}"]
        base_oth = refs[f"BASE_OTH_IMP_{rsuf}"]
        base_ass = refs[f"BASE_ASSOC_{rsuf}"]
        med_pcl = refs[f"MEDIAN_POS_PCL_{rsuf}"]
        tax_raw = refs[f"TAX_RAW_{rsuf}"]
        unr_d = refs[f"UNRATE_DELTA_{rsuf}"]
        nw = refs[f"NIR_W{q_num}_{rsuf}"]
        scen_ref = refs["ACTIVE_SCEN"] if ssuf == "ACTIVE" else f'"{ssuf}"'
        pm = f"MAX({refs['PCL_FLOOR']},1+{refs['PCL_MULT']}*({unr_d}+{ushift}))"

        fmap = {
            "NII": f"={base_nii}*(1+{sens}*({rshift})*(1-{beta}))",
            "NIR": f"={base_nir}*{nw}*{nir_g}",
            "NET_REV": f"={cl}{rmap['NII']}+{cl}{rmap['NIR']}",
            "NIE": f"={base_nie}*{exp_i}",
            "PPNR": f"={cl}{rmap['NET_REV']}-{cl}{rmap['NIE']}",
            "PCL": f"=IF({base_pcl}>0,{base_pcl}*{pm},IF({med_pcl}>0,{med_pcl}*{pm},IF({scen_ref}=\"BEAR\",{refs['NEG_PCL_RATE']}*({base_nii}+{base_nir}),0)))",
            "OTHER_IMPAIRMENT": f"={base_oth}",
            "ASSOCIATES_JV": f"={base_ass}",
            "PTI": f"={cl}{rmap['PPNR']}-{cl}{rmap['PCL']}-{cl}{rmap['OTHER_IMPAIRMENT']}+{cl}{rmap['ASSOCIATES_JV']}",
            "TAX": f"={cl}{rmap['PTI']}*MIN({refs['TAX_CAP']},MAX({refs['TAX_FLOOR']},{tax_raw}))",
            "NET_INC": f"={cl}{rmap['PTI']}-{cl}{rmap['TAX']}",
            "EFF_RATIO": f"={cl}{rmap['NIE']}/{cl}{rmap['NET_REV']}",
        }
        for mid, _lbl, fmt, bold in line_items:
            cell = ws_f.cell(row=rmap[mid], column=col, value=fmap[mid])
            cell.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
            cell.number_format = fmt
            cell.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else BORDER_DATA

    cols_b1 = [
        ("Q1 '25 Fcst", "FY25", 1, "25", "ACTIVE"),
        ("Q2 '25 Fcst", "FY25", 2, "25", "ACTIVE"),
        ("Q3 '25 Fcst", "FY25", 3, "25", "ACTIVE"),
        ("Q4 '25 Fcst", "FY25", 4, "25", "ACTIVE"),
        ("FY25 Total", "SUM", 3, 6, None),
        ("Q1 '26 Act", "HIST", "2026-03-31", None, None),
        ("Q2 '26 Act", "HIST", "2026-06-30", None, None),
        ("Q3 '26 Act", "HIST", "2026-09-30", None, None),
        ("Q4 '26 Fcst", "FY26", 4, "26", "ACTIVE"),
        ("FY26 9+3 Total", "SUM", 8, 11, None),
    ]
    ws_f["A4"] = "Metric ID"
    ws_f["B4"] = "Line Item (Active Scenario)"
    for idx, (hdr, *_r) in enumerate(cols_b1, start=3):
        ws_f.cell(row=4, column=idx, value=hdr)
    _style_header_row(ws_f, 4, 1, 2 + len(cols_b1))

    b1_rmap = {}
    for i, (mid, lbl, _f, bold) in enumerate(line_items):
        r = 5 + i
        b1_rmap[mid] = r
        ws_f.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws_f.cell(row=r, column=2, value=lbl).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

    f_map: dict[str, str] = {}
    for idx, (hdr, kind, a1, a2, scen) in enumerate(cols_b1, start=3):
        cl = get_column_letter(idx)
        f_map[hdr] = cl
        if kind in ("FY25", "FY26"):
            _write_col(idx, b1_rmap, a2, a1, scen)
        elif kind == "HIST":
            hc = h_map[a1]
            for mid, _l, fmt, bold in line_items:
                r = b1_rmap[mid]
                c = ws_f.cell(row=r, column=idx, value=f"='02_Historical_Actuals'!{hc}{h_row[mid]}")
                c.font = FONT_LINK_BOLD if bold else FONT_LINK
                c.number_format = fmt
                c.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else BORDER_DATA
        else:
            c1, c2 = get_column_letter(a1), get_column_letter(a2)
            for mid, _l, fmt, bold in line_items:
                r = b1_rmap[mid]
                c = ws_f.cell(row=r, column=idx, value=f"={cl}{b1_rmap['NIE']}/{cl}{b1_rmap['NET_REV']}" if mid == "EFF_RATIO" else f"=SUM({c1}{r}:{c2}{r})")
                c.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                c.number_format = fmt
                c.fill = FILL_TOTAL
                c.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else BORDER_DATA

    # Block 2: Fixed scenario matrix
    ws_f["A19"] = "Scenario Matrix (Fixed BASE / BULL / BEAR — Feeds Exec Summary & Variance Bridge)"
    ws_f["A19"].font = FONT_SECTION
    cols_b2 = [
        ("FY25 Q1 BASE", "FY25", 1, "25", "BASE"),
        ("FY25 Q2 BASE", "FY25", 2, "25", "BASE"),
        ("FY25 Q3 BASE", "FY25", 3, "25", "BASE"),
        ("FY25 Q4 BASE", "FY25", 4, "25", "BASE"),
        ("FY25 BASE Total", "SUM", 3, 6, None),
        ("FY26 Q4 BEAR", "FY26", 4, "26", "BEAR"),
        ("FY26 Q4 BASE", "FY26", 4, "26", "BASE"),
        ("FY26 Q4 BULL", "FY26", 4, "26", "BULL"),
        ("FY26 9+3 BEAR", "FULL", 8, None, None),
        ("FY26 9+3 BASE", "FULL", 9, None, None),
        ("FY26 9+3 BULL", "FULL", 10, None, None),
    ]
    ws_f["A20"] = "Metric ID"
    ws_f["B20"] = "Line Item (Scenario Matrix)"
    for idx, (hdr, *_r) in enumerate(cols_b2, start=3):
        ws_f.cell(row=20, column=idx, value=hdr)
    _style_header_row(ws_f, 20, 1, 2 + len(cols_b2), fill=FILL_SUBHEADER)

    b2_rmap = {}
    for i, (mid, lbl, _f, bold) in enumerate(line_items):
        r = 21 + i
        b2_rmap[mid] = r
        ws_f.cell(row=r, column=1, value=mid).font = FONT_FORMULA
        ws_f.cell(row=r, column=2, value=lbl).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA

    q1_26_cl, q3_26_cl = f_map["Q1 '26 Act"], f_map["Q3 '26 Act"]
    for idx, (hdr, kind, a1, a2, scen) in enumerate(cols_b2, start=3):
        cl = get_column_letter(idx)
        f_map[hdr] = cl
        if kind in ("FY25", "FY26"):
            _write_col(idx, b2_rmap, a2, a1, scen)
        elif kind == "SUM":
            c1, c2 = get_column_letter(a1), get_column_letter(a2)
            for mid, _l, fmt, bold in line_items:
                r = b2_rmap[mid]
                c = ws_f.cell(row=r, column=idx, value=f"={cl}{b2_rmap['NIE']}/{cl}{b2_rmap['NET_REV']}" if mid == "EFF_RATIO" else f"=SUM({c1}{r}:{c2}{r})")
                c.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                c.number_format = fmt
                c.fill = FILL_TOTAL
                c.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else BORDER_DATA
        else:
            qc = get_column_letter(a1)
            for mid, _l, fmt, bold in line_items:
                r = b2_rmap[mid]
                rb1 = b1_rmap[mid]
                c = ws_f.cell(row=r, column=idx, value=f"={cl}{b2_rmap['NIE']}/{cl}{b2_rmap['NET_REV']}" if mid == "EFF_RATIO" else f"=SUM({q1_26_cl}{rb1}:{q3_26_cl}{rb1})+{qc}{r}")
                c.font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
                c.number_format = fmt
                c.fill = FILL_TOTAL
                c.border = BORDER_TOTAL if mid in ("NET_REV", "PPNR", "PTI", "NET_INC") else BORDER_DATA
    _auto_fit_columns(ws_f)

    # --- 05_Variance_Bridge ---
    ws_b = wb.create_sheet("05_Variance_Bridge")
    ws_b.freeze_panes = "C5"
    ws_b["A1"] = f"{IFRS_SHORT[entity_id]} (IFRS 9 · USD) — FY25 BASE Variance Bridge ($M)"
    ws_b["A1"].font = FONT_TITLE
    ws_b["A2"] = "Decomposes (Actual - BASE Forecast) Profit for the Period with explicit OTHER_IMPAIRMENT & ASSOCIATES_JV lines."
    ws_b["A2"].font = FONT_SUBTITLE
    for idx, h in enumerate(["Code", "Section / Component", "Q1 '25", "Q2 '25", "Q3 '25", "Q4 '25", "FY25 Total"], start=1):
        ws_b.cell(row=4, column=idx, value=h)
    _style_header_row(ws_b, 4, 1, 7)

    fy25_p = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31"]
    fcst_cols = [f_map[f"FY25 Q{i} BASE"] for i in range(1, 5)]
    act_cols = [h_map[p] for p in fy25_p]
    b_metrics = ["NII", "NIR", "NIE", "PCL", "OTHER_IMPAIRMENT", "ASSOCIATES_JV", "TAX", "NET_INC"]
    br: dict[str, int] = {}

    def _pblock(sr: int, title: str, sheet: str, cols: list[str], rdict: dict[str, int], pfx: str) -> int:
        ws_b.cell(row=sr, column=2, value=title).font = FONT_SECTION
        r = sr + 1
        for mid in b_metrics:
            br[f"{pfx}_{mid}"] = r
            ws_b.cell(row=r, column=1, value=f"{pfx}_{mid}").font = FONT_FORMULA
            ws_b.cell(row=r, column=2, value=mid).font = FONT_FORMULA_BOLD if mid == "NET_INC" else FONT_FORMULA
            for i, sc in enumerate(cols):
                c = ws_b.cell(row=r, column=3 + i, value=f"='{sheet}'!{sc}{rdict[mid]}")
                c.font = FONT_LINK_BOLD if mid == "NET_INC" else FONT_LINK
                c.number_format = FMT_CCY
                c.border = BORDER_TOTAL if mid == "NET_INC" else BORDER_DATA
            tot = ws_b.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
            tot.font = FONT_FORMULA_BOLD if mid == "NET_INC" else FONT_FORMULA
            tot.number_format = FMT_CCY
            tot.fill = FILL_TOTAL
            tot.border = BORDER_TOTAL if mid == "NET_INC" else BORDER_DATA
            r += 1
        return r + 1

    r = _pblock(5, "A. FY25 Forecast (BASE)", "04_Model_Forecast", fcst_cols, b2_rmap, "FCST")
    r = _pblock(r, "B. FY25 Actuals (IR Data Pack)", "02_Historical_Actuals", act_cols, h_row, "ACT")

    ws_b.cell(row=r, column=2, value="C. Additive Net Income Variance Bridge (IFRS 9)").font = FONT_SECTION
    r += 1
    b_defs = [
        ("NII_VAR", "Net Interest Income Variance (+)", "NII", 1),
        ("NIR_VAR", "Noninterest Revenue Variance (+)", "NIR", 1),
        ("NIE_VAR", "Operating Expense Impact (-)", "NIE", -1),
        ("PCL_VAR", "ECL Credit Impairment Impact (-)", "PCL", -1),
        ("OTHER_IMPAIRMENT_VAR", "Other Impairment Impact (-)", "OTHER_IMPAIRMENT", -1),
        ("ASSOCIATES_JV_VAR", "Pre-PTI Bridge Impact (+)" if entity_id == "LYG" else "Associates & JVs Impact (+)", "ASSOCIATES_JV", 1),
        ("TAX_VAR", "Income Tax Impact (-)", "TAX", -1),
    ]
    first_br = r
    for code, lbl, mid, sgn in b_defs:
        br[code] = r
        ws_b.cell(row=r, column=1, value=code).font = FONT_FORMULA
        ws_b.cell(row=r, column=2, value=lbl).font = FONT_FORMULA
        ar, fr = br[f"ACT_{mid}"], br[f"FCST_{mid}"]
        for ci in range(3, 7):
            cl = get_column_letter(ci)
            c = ws_b.cell(row=r, column=ci, value=f"={cl}{ar}-{cl}{fr}" if sgn == 1 else f"=-({cl}{ar}-{cl}{fr})")
            c.font = FONT_FORMULA
            c.number_format = FMT_CCY
            c.border = BORDER_DATA
        tot = ws_b.cell(row=r, column=7, value=f"=SUM(C{r}:F{r})")
        tot.font = FONT_FORMULA
        tot.number_format = FMT_CCY
        tot.fill = FILL_TOTAL
        tot.border = BORDER_DATA
        r += 1
    last_br = r - 1

    for code, lbl, kind in [
        ("TOTAL_BRIDGE", "Total Explained Variance", "SUM"),
        ("NI_MISS", "Actual - Forecast Profit", "MISS"),
        ("BRIDGE_DIFF", "Reconciliation Check (Must = 0.0)", "DIFF"),
    ]:
        br[code] = r
        ws_b.cell(row=r, column=1, value=code).font = FONT_FORMULA_BOLD
        ws_b.cell(row=r, column=2, value=lbl).font = FONT_FORMULA_BOLD
        for ci in range(3, 8):
            cl = get_column_letter(ci)
            c = ws_b.cell(row=r, column=ci)
            c.value = (
                f"=SUM({cl}{first_br}:{cl}{last_br})"
                if kind == "SUM"
                else f"={cl}{br['ACT_NET_INC']}-{cl}{br['FCST_NET_INC']}"
                if kind == "MISS"
                else f"={cl}{br['TOTAL_BRIDGE']}-{cl}{br['NI_MISS']}"
            )
            c.font = FONT_FORMULA_BOLD
            c.number_format = FMT_CCY
            c.fill = FILL_TOTAL
            c.border = BORDER_TOTAL
        r += 1
    _auto_fit_columns(ws_b)

    # --- 01_Exec_Summary ---
    ws_e = wb.create_sheet("01_Exec_Summary", index=0)
    ws_e.views.sheetView[0].showGridLines = False
    ws_e["A1"] = f"{IFRS_NAMES[entity_id]} (IFRS 9 · USD) — Point-in-Time FP&A Executive Summary ($M)"
    ws_e["A1"].font = FONT_TITLE
    ws_e["A2"] = "Official IR Data Packs · FY25 Backtest & FY26 9+3 Rolling Forecast · Not apples-to-apples with US GAAP CECL"
    ws_e["A2"].font = FONT_SUBTITLE

    ws_e["A4"] = "1. FY25 BASE Forecast vs. Actuals & Naive Benchmark"
    ws_e["A4"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "FY25 Fcst", "FY25 Actual", "Var ($M)", "Var (%)"], start=1):
        ws_e.cell(row=5, column=i, value=h)
    _style_header_row(ws_e, 5, 1, 5)

    t1 = [
        ("Net Interest Income (NII)", "NII", FMT_CCY),
        ("Noninterest Revenue (NIR)", "NIR", FMT_CCY),
        ("Net Revenue", "NET_REV", FMT_CCY),
        ("Operating Expenses (NIE)", "NIE", FMT_CCY),
        ("PPNR", "PPNR", FMT_CCY),
        ("Expected Credit Losses (IFRS 9)", "PCL", FMT_CCY),
        ("Other Impairment", "OTHER_IMPAIRMENT", FMT_CCY),
        ("Pre-PTI Bridge (Restruct. / Vol.)" if entity_id == "LYG" else "Associates & JVs", "ASSOCIATES_JV", FMT_CCY),
        ("Pre-Tax Income (PTI)", "PTI", FMT_CCY),
        ("Income Tax Expense", "TAX", FMT_CCY),
        ("Profit for the Period", "NET_INC", FMT_CCY),
        ("Efficiency Ratio", "EFF_RATIO", FMT_PCT),
    ]
    fc_col, ac_col = f_map["FY25 BASE Total"], h_map["FY25"]
    for idx, (lbl, mid, fmt) in enumerate(t1):
        r = 6 + idx
        bold = mid in ("NET_REV", "PPNR", "PTI", "NET_INC")
        ws_e.cell(row=r, column=1, value=lbl).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        cf = ws_e.cell(row=r, column=2, value=f"='04_Model_Forecast'!{fc_col}{b2_rmap[mid]}")
        ca = ws_e.cell(row=r, column=3, value=f"='02_Historical_Actuals'!{ac_col}{h_row[mid]}")
        cd = ws_e.cell(row=r, column=4, value=f"=C{r}-B{r}")
        cp = ws_e.cell(row=r, column=5, value=f"=IF(B{r}=0,0,D{r}/B{r})")
        for c, fl in ((cf, True), (ca, True), (cd, False), (cp, False)):
            c.font = (FONT_LINK_BOLD if bold else FONT_LINK) if fl else (FONT_FORMULA_BOLD if bold else FONT_FORMULA)
            c.number_format = FMT_PCT if c == cp else fmt
            c.border = BORDER_TOTAL if bold else BORDER_DATA

    ws_e.cell(row=18, column=1, value="Comp Ratio (NIE_COMP / NET_REV)").font = FONT_FORMULA
    ws_e.cell(row=18, column=2, value="N/A — not disclosed quarterly").font = FONT_SUBTITLE
    ws_e.cell(row=19, column=1, value="Naive Trailing-4Q NI Benchmark").font = FONT_FORMULA
    cnv = ws_e.cell(row=19, column=2, value=f"={refs['NAIVE_FY25_NI']}")
    cnv.font = FONT_LINK
    cnv.number_format = FMT_CCY
    cna = ws_e.cell(row=19, column=3, value="=C16")
    cna.font = FONT_FORMULA
    cna.number_format = FMT_CCY
    cnd = ws_e.cell(row=19, column=4, value="=C19-B19")
    cnd.font = FONT_FORMULA
    cnd.number_format = FMT_CCY
    cnp = ws_e.cell(row=19, column=5, value="=D19/B19")
    cnp.font = FONT_FORMULA
    cnp.number_format = FMT_PCT

    ws_e["A21"] = "2. FY26 9+3 Rolling Forecast Range (9M Actual + Q4 Forecast)"
    ws_e["A21"].font = FONT_SECTION
    for i, h in enumerate(["Metric", "9M FY26 Act", "FY26 BEAR", "FY26 BASE", "FY26 BULL"], start=1):
        ws_e.cell(row=22, column=i, value=h)
    _style_header_row(ws_e, 22, 1, 5)
    for idx, (lbl, mid, fmt) in enumerate([
        ("Net Revenue", "NET_REV", FMT_CCY),
        ("Operating Expenses (NIE)", "NIE", FMT_CCY),
        ("PPNR", "PPNR", FMT_CCY),
        ("Expected Credit Losses (IFRS 9)", "PCL", FMT_CCY),
        ("Profit for the Period", "NET_INC", FMT_CCY),
        ("Efficiency Ratio", "EFF_RATIO", FMT_PCT),
    ]):
        r = 23 + idx
        bold = mid in ("PPNR", "NET_INC")
        ws_e.cell(row=r, column=1, value=lbl).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        for ci, ex in (
            (2, f"='02_Historical_Actuals'!{h_map['9M FY26']}{h_row[mid]}"),
            (3, f"='04_Model_Forecast'!{f_map['FY26 9+3 BEAR']}{b2_rmap[mid]}"),
            (4, f"='04_Model_Forecast'!{f_map['FY26 9+3 BASE']}{b2_rmap[mid]}"),
            (5, f"='04_Model_Forecast'!{f_map['FY26 9+3 BULL']}{b2_rmap[mid]}"),
        ):
            c = ws_e.cell(row=r, column=ci, value=ex)
            c.font = FONT_LINK_BOLD if bold else FONT_LINK
            c.number_format = fmt
            c.border = BORDER_TOTAL if bold else BORDER_DATA

    ws_e["A31"] = "3. FY25 Net Income Variance Bridge (IFRS 9)"
    ws_e["A31"].font = FONT_SECTION
    ws_e.cell(row=32, column=1, value="Bridge Component")
    ws_e.cell(row=32, column=2, value="Net Income Impact ($M)")
    _style_header_row(ws_e, 32, 1, 2, fill=FILL_SUBHEADER)
    for idx, (code, lbl) in enumerate([
        ("NII_VAR", "NII Variance"),
        ("NIR_VAR", "NIR Variance"),
        ("NIE_VAR", "Operating Expense Impact"),
        ("PCL_VAR", "ECL Impairment Impact"),
        ("OTHER_IMPAIRMENT_VAR", "Other Impairment Impact"),
        ("ASSOCIATES_JV_VAR", "Pre-PTI Bridge Impact" if entity_id == "LYG" else "Associates & JVs Impact"),
        ("TAX_VAR", "Income Tax Impact"),
        ("TOTAL_BRIDGE", "Total Variance"),
    ]):
        r = 33 + idx
        bold = code == "TOTAL_BRIDGE"
        ws_e.cell(row=r, column=1, value=lbl).font = FONT_FORMULA_BOLD if bold else FONT_FORMULA
        c = ws_e.cell(row=r, column=2, value=f"='05_Variance_Bridge'!G{br[code]}")
        c.font = FONT_LINK_BOLD if bold else FONT_LINK
        c.number_format = FMT_CCY
        c.border = BORDER_TOTAL if bold else BORDER_DATA

    chart = BarChart()
    chart.type = "col"
    chart.title = f"{entity_id} FY25 Net Income Variance Bridge ($M)"
    chart.y_axis.title = "$ Millions"
    chart.legend = None
    chart.add_data(Reference(ws_e, min_col=2, min_row=32, max_row=39), titles_from_data=True)
    chart.set_categories(Reference(ws_e, min_col=1, min_row=33, max_row=39))
    chart.width = 16
    chart.height = 11
    ws_e.add_chart(chart, "G4")

    ws_e["A42"] = "Basis of Presentation (IFRS 9 · USD)"
    ws_e["A42"].font = FONT_SECTION
    ws_e["A43"] = "• Accounting Regime: IFRS 9 (12-month Stage 1 / lifetime Stage 2-3 ECL) — NOT directly comparable to US GAAP CECL."
    ws_e["A43"].font = FONT_SUBTITLE
    ws_e["A44"] = "• Comp Ratio: N/A — quarterly NIE_COMP is not broken out in the official IR Data Packs; model applies total-NIE inflation path."
    ws_e["A44"].font = FONT_SUBTITLE
    ws_e["A45"] = "• Historical anchors filter strictly by period_end on restated IR Data Packs."
    ws_e["A45"].font = FONT_SUBTITLE
    _auto_fit_columns(ws_e)

    # --- 06_Checks ---
    ws_c = wb.create_sheet("06_Checks")
    ws_c.freeze_panes = "A5"
    ws_c["A1"] = f"{IFRS_SHORT[entity_id]} (IFRS 9) — Automated Audit & Plausibility Checks"
    ws_c["A1"].font = FONT_TITLE
    ws_c["A2"] = "Requires explicit PASS on every check (ISERROR triggers FAIL)."
    ws_c["A2"].font = FONT_SUBTITLE
    for idx, h in enumerate(["Check Category", "Scope", "Metric / Residual", "Status"], start=1):
        ws_c.cell(row=4, column=idx, value=h)
    _style_header_row(ws_c, 4, 1, 4)

    fhc, lhc = get_column_letter(3), get_column_letter(3 + len(hist) - 1)
    min_ni = IFRS_MIN_NI_FLOOR[entity_id]
    min_lbl = f"${min_ni // 1000}B" if min_ni >= 1000 else f"${min_ni}M"
    checks = [
        ("Historical Revenue Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{fhc}{h_row['NET_REV']}:{lhc}{h_row['NET_REV']}-'02_Historical_Actuals'!{fhc}{h_row['REP_NET_REV']}:{lhc}{h_row['REP_NET_REV']}))", "<1.5"),
        ("Historical Bridged PTI Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{fhc}{h_row['PTI']}:{lhc}{h_row['PTI']}-'02_Historical_Actuals'!{fhc}{h_row['REP_PTI']}:{lhc}{h_row['REP_PTI']}))", "<1.5"),
        ("Historical Profit Tie", "FY22 Q1 - FY26 Q3", f"=SUMPRODUCT(ABS('02_Historical_Actuals'!{fhc}{h_row['NET_INC']}:{lhc}{h_row['NET_INC']}-'02_Historical_Actuals'!{fhc}{h_row['REP_NET_INC']}:{lhc}{h_row['REP_NET_INC']}))", "<1.5"),
        ("Forecast Revenue Tie", "04_Model_Forecast Block 1", f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{b1_rmap['NII']}:L{b1_rmap['NII']}+'04_Model_Forecast'!C{b1_rmap['NIR']}:L{b1_rmap['NIR']}-'04_Model_Forecast'!C{b1_rmap['NET_REV']}:L{b1_rmap['NET_REV']}))", "<1.5"),
        ("Forecast Profit Tie", "04_Model_Forecast Block 1", f"=SUMPRODUCT(ABS('04_Model_Forecast'!C{b1_rmap['PTI']}:L{b1_rmap['PTI']}-'04_Model_Forecast'!C{b1_rmap['TAX']}:L{b1_rmap['TAX']}-'04_Model_Forecast'!C{b1_rmap['NET_INC']}:L{b1_rmap['NET_INC']}))", "<1.5"),
        ("Variance Bridge Reconciliation", "05_Variance_Bridge (Q1-Q4 & FY25)", f"=SUMPRODUCT(ABS('05_Variance_Bridge'!C{br['BRIDGE_DIFF']}:G{br['BRIDGE_DIFF']}))", "<1.5"),
        (f"Forecast Plausibility: Min NI > {min_lbl}", "04_Model_Forecast Block 1", f"=MIN('04_Model_Forecast'!C{b1_rmap['NET_INC']}:L{b1_rmap['NET_INC']})", f">{min_ni}"),
        ("Valid Active Scenario Selected", "03_Drivers_Assumptions!$C$4", "=IF(OR('03_Drivers_Assumptions'!$C$4=\"BASE\",'03_Drivers_Assumptions'!$C$4=\"BULL\",'03_Drivers_Assumptions'!$C$4=\"BEAR\"),1,0)", "=1"),
        ("Driver Bounds: Deposit Beta [0, 1]", "03_Drivers_Assumptions!B7:D7", "=IF(AND(MIN('03_Drivers_Assumptions'!B7:D7)>=0,MAX('03_Drivers_Assumptions'!B7:D7)<=1),1,0)", "=1"),
        ("Driver Bounds: Tax [0,1], Neg-ECL [0,0.10]", "03_Drivers_Assumptions!B16:B18", "=IF(AND('03_Drivers_Assumptions'!B16>=0,'03_Drivers_Assumptions'!B17<=1,'03_Drivers_Assumptions'!B16<='03_Drivers_Assumptions'!B17,'03_Drivers_Assumptions'!B18>=0,'03_Drivers_Assumptions'!B18<=0.10),1,0)", "=1"),
        ("Driver Bounds: NII Sens, Rate, Growth, Unrate", "03_Drivers_Assumptions!B8:D12", "=IF(AND(MIN('03_Drivers_Assumptions'!B8:D8)>=0,MAX('03_Drivers_Assumptions'!B8:D8)<=0.15,MIN('03_Drivers_Assumptions'!B9:D9)>=-3,MAX('03_Drivers_Assumptions'!B9:D9)<=3,MIN('03_Drivers_Assumptions'!B10:D11)>=0.7,MAX('03_Drivers_Assumptions'!B10:D11)<=1.3,MIN('03_Drivers_Assumptions'!B12:D12)>=-1.5,MAX('03_Drivers_Assumptions'!B12:D12)<=5),1,0)", "=1"),
        (f"Block 2 Plausibility (Min NI > {min_lbl})", "04_Model_Forecast!C31:M31", f"=MIN('04_Model_Forecast'!C{b2_rmap['NET_INC']}:M{b2_rmap['NET_INC']})", f">{min_ni}"),
    ]
    for i, (cat, scope, expr, cond) in enumerate(checks):
        r = 5 + i
        ws_c.cell(row=r, column=1, value=cat).font = FONT_FORMULA
        ws_c.cell(row=r, column=2, value=scope).font = FONT_FORMULA
        cr = ws_c.cell(row=r, column=3, value=expr)
        cr.font = FONT_LINK
        cr.number_format = FMT_CCY
        cs = ws_c.cell(row=r, column=4, value=f'=IF(ISERROR(C{r}),"FAIL",IF(C{r}{cond},"PASS","FAIL"))')
        cs.font = FONT_FORMULA_BOLD
        cs.fill = FILL_PASS
        cs.alignment = Alignment(horizontal="center")

    tot_r = 5 + len(checks) + 1
    ws_c.cell(row=tot_r, column=1, value="OVERALL MODEL AUDIT STATUS").font = FONT_FORMULA_BOLD
    ws_c.cell(row=tot_r, column=2, value=f"Requires ALL {len(checks)} Checks == PASS").font = FONT_FORMULA_BOLD
    ca = ws_c.cell(row=tot_r, column=4, value=f'=IF(COUNTIF(D5:D{5 + len(checks) - 1},"PASS")={len(checks)},"PASS","FAIL")')
    ca.font = FONT_FORMULA_BOLD
    ca.fill = FILL_PASS
    ca.alignment = Alignment(horizontal="center")
    _auto_fit_columns(ws_c)

    wb.remove(default_ws)
    out_file = OUTPUT_DIR / f"{entity_id}_FY25_FY26_FPA_Model.xlsx"
    out_file.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_file)
    recalc_ok = recalculate_with_libreoffice(out_file)
    return out_file, recalc_ok


def build_ifrs_workbooks(db_path: Path | str = DB_PATH) -> dict[str, tuple[Path, bool]]:
    return {eid: build_ifrs_workbook(eid, db_path) for eid in IFRS_ENTITIES}


if __name__ == "__main__":
    nf, nb = run_ifrs_forecasts()
    print(f"[IFRS] Upserted {nf} forecast rows and {nb} benchmark rows.")
    nv = build_ifrs_bridges()
    print(f"[IFRS] Upserted {nv} variance_bridge rows.")
    for eid, (path, ok) in build_ifrs_workbooks().items():
        print(f"[{eid}] Built {path} ({path.stat().st_size:,} bytes) recalc={'OK' if ok else 'FAIL'}")
