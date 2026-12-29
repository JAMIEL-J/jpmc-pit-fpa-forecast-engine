"""Ingest validated IFRS 9 quarterly CSVs (HSBC, STAN) into DuckDB."""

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
    "accounting_std",
    "reporting_ccy",
    "period_end",
    "fiscal_year",
    "fiscal_quarter",
    "filing_date",
    "source_url",
    "data_source",
    "NII",
    "NIR",
    "NET_REV",
    "NIE",
    "NIE_COMP",
    "ECL_STAGE1",
    "ECL_STAGE2",
    "ECL_STAGE3",
    "ECL_TOTAL",
    "PTI",
    "TAX",
    "NET_INC",
    "fx_translation_note",
)

P_AND_L_METRIC_MAP: dict[str, tuple[str, str]] = {
    "NII": ("NII", "Net Interest Income"),
    "NIR": ("NIR", "Noninterest Revenue"),
    "NET_REV": ("NET_REV", "Net Revenue"),
    "NIE": ("NIE", "Noninterest Expense"),
    "NIE_COMP": ("NIE_COMP", "Compensation & Benefits"),
    "ECL_TOTAL": ("PCL", "Expected Credit Losses (IFRS 9 Total)"),
    "PTI": ("PTI", "Pre-Tax Income"),
    "TAX": ("TAX", "Income Tax Expense"),
    "NET_INC": ("NET_INC", "Net Income"),
}


def _read_clean_csv_lines(csv_path: Path) -> list[dict[str, str]]:
    """Read non-comment lines from an IFRS CSV and validate required columns."""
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


def _validate_ifrs_ties(row: dict[str, str], source_name: str) -> None:
    """Enforce IFRS P&L and ECL stage arithmetic ties within $1.5M."""
    nii = float(row["NII"])
    nir = float(row["NIR"])
    net_rev = float(row["NET_REV"])
    nie = float(row["NIE"])
    s1 = float(row["ECL_STAGE1"])
    s2 = float(row["ECL_STAGE2"])
    s3 = float(row["ECL_STAGE3"])
    ecl_tot = float(row["ECL_TOTAL"])
    pti = float(row["PTI"])
    tax = float(row["TAX"])
    net_inc = float(row["NET_INC"])
    ctx = f"{source_name} [{row['entity_id']} {row['period_end']}]"

    if abs((nii + nir) - net_rev) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: NII + NIR != NET_REV ({nii} + {nir} vs {net_rev})")
    if abs((s1 + s2 + s3) - ecl_tot) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: ECL_STAGE1+2+3 != ECL_TOTAL ({s1}+{s2}+{s3} vs {ecl_tot})")
    if abs((net_rev - nie - ecl_tot) - pti) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: NET_REV - NIE - ECL_TOTAL != PTI ({net_rev}-{nie}-{ecl_tot} vs {pti})")
    if abs((pti - tax) - net_inc) > TOLERANCE_USD_M:
        raise ValueError(f"{ctx}: PTI - TAX != NET_INC ({pti}-{tax} vs {net_inc})")


def ingest_ifrs_directory(
    ifrs_dir: Path | str = IFRS_DIR, db_path: Path | str = DB_PATH
) -> tuple[int, int]:
    """Validate and upsert all IFRS CSV files in ifrs_dir into DuckDB."""
    init_db(db_path)
    dir_path = Path(ifrs_dir)
    csv_files = sorted(dir_path.glob("*.csv"))

    sec_rows: list[dict[str, object]] = []
    stage_rows: list[dict[str, object]] = []

    for csv_path in csv_files:
        rows = _read_clean_csv_lines(csv_path)
        if not rows:
            print(f"Skipping template-only/empty IFRS file: {csv_path.name}")
            continue

        for row in rows:
            _validate_ifrs_ties(row, csv_path.name)
            eid = row["entity_id"].strip()
            std = row["accounting_std"].strip() or "IFRS"
            ccy = row["reporting_ccy"].strip() or "USD"
            period_end = row["period_end"].strip()
            fy = int(row["fiscal_year"])
            fq = int(row["fiscal_quarter"])
            filing_date = row["filing_date"].strip()
            source_url = row["source_url"].strip()
            data_source = row["data_source"].strip()

            for csv_col, (metric_id, display_name) in P_AND_L_METRIC_MAP.items():
                sec_rows.append(
                    {
                        "entity_id": eid,
                        "accounting_std": std,
                        "reporting_ccy": ccy,
                        "metric_id": metric_id,
                        "line_item_name": display_name,
                        "segment": "CONSOLIDATED",
                        "period_end": date.fromisoformat(period_end).isoformat(),
                        "fiscal_year": fy,
                        "fiscal_quarter": fq,
                        "value_usd_m": float(row[csv_col]),
                        "filing_type": data_source,
                        "filing_date": date.fromisoformat(filing_date).isoformat(),
                        "source_url": source_url,
                    }
                )

            stage_rows.append(
                {
                    "entity_id": eid,
                    "period_end": period_end,
                    "filing_date": filing_date,
                    "stage1_usd_m": float(row["ECL_STAGE1"]),
                    "stage2_usd_m": float(row["ECL_STAGE2"]),
                    "stage3_usd_m": float(row["ECL_STAGE3"]),
                    "total_ecl_usd_m": float(row["ECL_TOTAL"]),
                    "source_url": source_url,
                }
            )

    if not sec_rows:
        return 0, 0

    df_sec = pd.DataFrame(sec_rows)
    df_stages = pd.DataFrame(stage_rows)
    with get_connection(db_path) as con:
        con.register("ifrs_sec_df", df_sec)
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
            FROM ifrs_sec_df
            ON CONFLICT (entity_id, metric_id, segment, period_end, filing_date)
            DO UPDATE SET
                accounting_std = excluded.accounting_std,
                value_usd_m    = excluded.value_usd_m,
                filing_type    = excluded.filing_type,
                source_url     = excluded.source_url;
            """
        )

        con.register("ifrs_stage_df", df_stages)
        con.execute(
            """
            INSERT INTO ifrs_ecl_stages (
                entity_id, period_end, filing_date,
                stage1_usd_m, stage2_usd_m, stage3_usd_m, total_ecl_usd_m, source_url
            )
            SELECT
                entity_id, CAST(period_end AS DATE), CAST(filing_date AS DATE),
                CAST(stage1_usd_m AS DOUBLE), CAST(stage2_usd_m AS DOUBLE),
                CAST(stage3_usd_m AS DOUBLE), CAST(total_ecl_usd_m AS DOUBLE), source_url
            FROM ifrs_stage_df
            ON CONFLICT (entity_id, period_end, filing_date)
            DO UPDATE SET
                stage1_usd_m    = excluded.stage1_usd_m,
                stage2_usd_m    = excluded.stage2_usd_m,
                stage3_usd_m    = excluded.stage3_usd_m,
                total_ecl_usd_m = excluded.total_ecl_usd_m,
                source_url      = excluded.source_url;
            """
        )

    return len(sec_rows), len(stage_rows)


if __name__ == "__main__":
    n_sec, n_stages = ingest_ifrs_directory()
    print(f"IFRS CSV ingestion complete: {n_sec} P&L rows, {n_stages} ECL stage rows upserted.")
