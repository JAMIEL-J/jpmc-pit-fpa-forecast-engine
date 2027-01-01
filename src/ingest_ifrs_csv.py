"""Ingest validated long-format IFRS 9 quarterly CSVs (HSBC, STAN, etc.) into DuckDB."""

from __future__ import annotations

import csv
import io
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

IFRS_DIR = Path(__file__).resolve().parent.parent / "data" / "ifrs"
TOLERANCE_USD_M = 1.5

REQUIRED_COLUMNS = (
    "entity_id",
    "accounting_regime",
    "currency",
    "period_end",
    "fiscal_year",
    "fiscal_quarter",
    "filing_date",
    "metric_id",
    "value_m",
    "source_url",
    "ecl_stage_note",
)

CORE_METRICS = {"NII", "NIR", "NET_REV", "NIE", "PCL", "PTI", "TAX", "NET_INC"}
BS_METRICS = {
    "TOTAL_ASSETS",
    "TOTAL_LIABILITIES",
    "TOTAL_LOANS",
    "TOTAL_DEPOSITS",
    "TOTAL_EQUITY",
    "CET1_RATIO",
}
BS_TOLERANCE_USD_M = 5.0

METRIC_DISPLAY_NAMES: dict[str, str] = {
    "NII": "Net Interest Income",
    "NIR": "Noninterest Revenue",
    "NET_REV": "Net Revenue",
    "NIE": "Operating Expenses",
    "PCL": "Expected Credit Losses (IFRS 9)",
    "OTHER_IMPAIRMENT": "Other Impairment (Non-Credit)",
    "ASSOCIATES_JV": "Share of Profit in Associates & JVs",
    "PTI": "Pre-Tax Income",
    "TAX": "Income Tax Expense",
    "NET_INC": "Profit for the Period",
}


def _read_long_csv(csv_path: Path) -> list[dict[str, str]]:
    """Read non-comment lines from a long-format IFRS CSV and validate required columns."""
    raw_lines = [
        line
        for line in csv_path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    if not raw_lines:
        return []

    reader = csv.DictReader(io.StringIO("\n".join(raw_lines)))
    fieldnames = reader.fieldnames or []
    missing = [col for col in REQUIRED_COLUMNS if col not in fieldnames]
    if missing:
        raise ValueError(f"{csv_path.name}: missing required columns {missing}")

    return list(reader)


def _validate_ifrs_period_ties(
    entity_id: str, period_end: str, metrics: dict[str, float], source_name: str
) -> None:
    """Enforce IFRS 9 P&L arithmetic ties within $1.5M, including explicit bridge lines."""
    ctx = f"{source_name} [{entity_id} {period_end}]"
    missing = CORE_METRICS - set(metrics)
    if missing:
        raise ValueError(f"{ctx}: missing required metrics {sorted(missing)}")

    nii = metrics["NII"]
    nir = metrics["NIR"]
    net_rev = metrics["NET_REV"]
    nie = metrics["NIE"]
    pcl = metrics["PCL"]
    other_imp = metrics.get("OTHER_IMPAIRMENT", 0.0)
    assoc = metrics.get("ASSOCIATES_JV", 0.0)
    pti = metrics["PTI"]
    tax = metrics["TAX"]
    net_inc = metrics["NET_INC"]

    if abs((nii + nir) - net_rev) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: NII + NIR != NET_REV ({nii} + {nir} vs {net_rev})")
    bridged_pti = net_rev - nie - pcl - other_imp + assoc
    if abs(bridged_pti - pti) > TOLERANCE_USD_M:
        raise ValueError(
            f"{ctx}: NET_REV - NIE - PCL - OTHER_IMPAIRMENT + ASSOCIATES_JV != PTI "
            f"({bridged_pti} vs {pti})"
        )
    if abs((pti - tax) - net_inc) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: PTI - TAX != NET_INC ({pti} - {tax} vs {net_inc})")


def ingest_ifrs_directory(
    ifrs_dir: Path | str = IFRS_DIR, db_path: Path | str = DB_PATH
) -> tuple[int, dict[str, tuple[int, str, str]]]:
    """Validate and upsert all populated long-format IFRS CSV files into DuckDB."""
    init_db(db_path)
    dir_path = Path(ifrs_dir)
    csv_files = sorted(dir_path.glob("*.csv"))

    with get_connection(db_path) as con:
        fx_rows = con.execute(
            "SELECT period_end, fx_avg_usd_per_gbp, fx_eop_usd_per_gbp FROM raw_fx_rates WHERE pair = 'DEXUSUK';"
        ).fetchall()
    fx_map: dict[str, tuple[float, float]] = {
        str(p): (float(avg), float(eop)) for p, avg, eop in fx_rows
    }

    out_rows: list[dict[str, object]] = []
    bs_rows: list[dict[str, object]] = []
    entity_summary: dict[str, tuple[int, str, str]] = {}

    for csv_path in csv_files:
        rows = _read_long_csv(csv_path)
        if not rows:
            print(f"Skipping template-only/empty IFRS file: {csv_path.name}")
            continue

        # Group by (entity_id, period_end, filing_date) to validate every quarter strictly in native currency
        grouped: dict[tuple[str, str, str], dict[str, float]] = {}
        bs_grouped: dict[tuple[str, str, str], dict[str, float | None]] = {}
        for row in rows:
            eid = row["entity_id"].strip()
            ccy = row["currency"].strip() or "USD"
            p_end = date.fromisoformat(row["period_end"].strip()).isoformat()
            f_date = date.fromisoformat(row["filing_date"].strip()).isoformat()
            mid = row["metric_id"].strip()
            raw_val = row["value_m"].strip()

            if ccy == "GBP":
                if p_end not in fx_map:
                    raise ValueError(f"{csv_path.name} [{eid} {p_end}]: missing DEXUSUK FX rate in raw_fx_rates")
                fx_avg, fx_eop = fx_map[p_end]
            else:
                fx_avg = fx_eop = 1.0

            if mid in BS_METRICS:
                native_opt = float(raw_val) if raw_val != "" else None
                bs_grouped.setdefault((eid, p_end, f_date), {})[mid] = native_opt
                usd_opt = (
                    None
                    if native_opt is None
                    else (native_opt if mid == "CET1_RATIO" else round(native_opt * fx_eop, 2))
                )
                bs_rows.append(
                    {
                        "entity_id": eid,
                        "accounting_std": row["accounting_regime"].strip() or "IFRS_9",
                        "reporting_ccy": ccy,
                        "statement_type": "CAPITAL" if mid == "CET1_RATIO" else "BALANCE_SHEET",
                        "metric_id": mid,
                        "period_end": p_end,
                        "fiscal_year": int(row["fiscal_year"]),
                        "fiscal_quarter": int(row["fiscal_quarter"]),
                        "value": usd_opt,
                        "filing_date": f_date,
                        "source_tag": row["ecl_stage_note"].strip(),
                        "source_url": row["source_url"].strip(),
                    }
                )
                continue

            native_val = float(raw_val)
            grouped.setdefault((eid, p_end, f_date), {})[mid] = native_val
            usd_val = round(native_val * fx_avg, 2)

            out_rows.append(
                {
                    "entity_id": eid,
                    "accounting_std": row["accounting_regime"].strip() or "IFRS_9",
                    "reporting_ccy": ccy,
                    "metric_id": mid,
                    "line_item_name": METRIC_DISPLAY_NAMES.get(mid, mid),
                    "segment": "CONSOLIDATED",
                    "period_end": p_end,
                    "fiscal_year": int(row["fiscal_year"]),
                    "fiscal_quarter": int(row["fiscal_quarter"]),
                    "value_usd_m": usd_val,
                    "filing_type": "IR_DATA_PACK",
                    "filing_date": f_date,
                    "source_url": row["source_url"].strip(),
                }
            )

        for (eid, p_end, _f_date), m_map in sorted(grouped.items()):
            _validate_ifrs_period_ties(eid, p_end, m_map, csv_path.name)

        for (eid, p_end, _f_date), bm in sorted(bs_grouped.items()):
            a, l, e = bm.get("TOTAL_ASSETS"), bm.get("TOTAL_LIABILITIES"), bm.get("TOTAL_EQUITY")
            if a is not None and l is not None and e is not None:
                diff = abs(a - (l + e))
                if diff > BS_TOLERANCE_USD_M:
                    raise ValueError(
                        f"{csv_path.name} [{eid} {p_end}]: A != L + E "
                        f"({a} vs {l} + {e}, diff={diff:.2f}M)"
                    )

    if not out_rows:
        return 0, {}

    df = pd.DataFrame(out_rows)
    with get_connection(db_path) as con:
        con.register("ifrs_long_df", df)
        con.execute(
            """
            INSERT INTO raw_sec_line_items (
                entity_id, accounting_std, reporting_ccy, metric_id,
                line_item_name, segment, period_end, fiscal_year,
                fiscal_quarter, value_usd_m, filing_type, filing_date, source_url
            )
            SELECT
                entity_id, accounting_std, reporting_ccy, metric_id,
                line_item_name, segment, CAST(period_end AS DATE),
                CAST(fiscal_year AS INTEGER), CAST(fiscal_quarter AS INTEGER),
                CAST(value_usd_m AS DOUBLE), filing_type, CAST(filing_date AS DATE),
                source_url
            FROM ifrs_long_df
            ON CONFLICT (entity_id, metric_id, segment, period_end, filing_date)
            DO UPDATE SET
                accounting_std = excluded.accounting_std,
                reporting_ccy  = excluded.reporting_ccy,
                line_item_name = excluded.line_item_name,
                value_usd_m    = excluded.value_usd_m,
                filing_type    = excluded.filing_type,
                source_url     = excluded.source_url;
            """
        )

        if bs_rows:
            bs_entities = sorted({r["entity_id"] for r in bs_rows})
            bs_ph = ", ".join("?" for _ in bs_entities)
            con.execute(f"DELETE FROM raw_balance_sheet_items WHERE entity_id IN ({bs_ph});", bs_entities)
            con.executemany(
                """
                INSERT INTO raw_balance_sheet_items (
                    entity_id, accounting_std, reporting_ccy, statement_type,
                    metric_id, period_end, fiscal_year, fiscal_quarter,
                    value, filing_date, source_tag, source_url
                ) VALUES (?, ?, ?, ?, ?, CAST(? AS DATE), ?, ?, ?, CAST(? AS DATE), ?, ?)
                ON CONFLICT (entity_id, metric_id, period_end, filing_date)
                DO UPDATE SET
                    value      = excluded.value,
                    source_tag = excluded.source_tag,
                    source_url = excluded.source_url;
                """,
                [
                    (
                        r["entity_id"], r["accounting_std"], r["reporting_ccy"], r["statement_type"],
                        r["metric_id"], r["period_end"], r["fiscal_year"], r["fiscal_quarter"],
                        r["value"], r["filing_date"], r["source_tag"], r["source_url"],
                    )
                    for r in bs_rows
                ],
            )

        for eid in sorted(df["entity_id"].unique()):
            n_q, min_p, max_p = con.execute(
                """
                SELECT COUNT(DISTINCT period_end), MIN(period_end), MAX(period_end)
                FROM raw_sec_line_items
                WHERE entity_id = ? AND accounting_std = 'IFRS_9';
                """,
                [eid],
            ).fetchone()
            entity_summary[eid] = (int(n_q), str(min_p), str(max_p))

    return len(out_rows), entity_summary


if __name__ == "__main__":
    n_rows, summary = ingest_ifrs_directory()
    print(f"IFRS long-format ingestion complete: {n_rows} rows upserted.")
    for eid, (n_q, min_p, max_p) in summary.items():
        print(f"  [{eid}] {n_q} quarters ({min_p} .. {max_p})")
