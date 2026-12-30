"""Ingest real-time ALFRED vintage macro series (DFF, UNRATE) into DuckDB."""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

# Only ingest series actively consumed by the driver engine (zero dead macro data)
FRED_SERIES = ("DFF", "UNRATE")
ALFRED_VINTAGES = (
    "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31",
    "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31",
    "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31",
    "2026-03-31", "2026-06-30", "2026-09-30", "2026-11-06",
)
ALFRED_CSV_URL = (
    "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
    "?id={series_id}&cosd=2022-01-01&coed={vintage_date}&vintage_date={vintage_date}"
)


def fetch_alfred_vintage(
    series_id: str, vintage_date: str, timeout: int = 60
) -> pd.DataFrame:
    """Fetch a point-in-time ALFRED vintage CSV snapshot as of vintage_date."""
    url = ALFRED_CSV_URL.format(series_id=series_id, vintage_date=vintage_date)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()

    col_name = f"{series_id}_{vintage_date.replace('-', '')}"
    rows: list[dict[str, object]] = []
    reader = csv.DictReader(io.StringIO(resp.text))
    for row in reader:
        obs_date = (row.get("observation_date") or "").strip()
        raw_val = (row.get(col_name) or row.get(series_id) or "").strip()
        if not obs_date or not raw_val or raw_val == ".":
            continue
        rows.append(
            {
                "series_id": series_id,
                "obs_date": obs_date,
                "release_date": vintage_date,
                "value": float(raw_val),
            }
        )

    return pd.DataFrame(rows)


def ingest_fred(db_path: Path | str = DB_PATH) -> dict[str, tuple[int, str, str]]:
    """Fetch ALFRED vintages for DFF and UNRATE and upsert into raw_fred_macro."""
    init_db(db_path)
    frames = [
        fetch_alfred_vintage(sid, v_date)
        for v_date in ALFRED_VINTAGES
        for sid in FRED_SERIES
    ]
    combined = pd.concat(frames, ignore_index=True)

    with get_connection(db_path) as con:
        con.execute("DELETE FROM raw_fred_macro;")
        con.register("fred_df", combined)
        con.execute(
            """
            INSERT INTO raw_fred_macro (series_id, obs_date, release_date, value)
            SELECT
                series_id,
                CAST(obs_date AS DATE),
                CAST(release_date AS DATE),
                CAST(value AS DOUBLE)
            FROM fred_df
            ON CONFLICT (series_id, obs_date, release_date)
            DO UPDATE SET value = excluded.value;
            """
        )
        summary_rows = con.execute(
            """
            SELECT series_id, COUNT(*), MIN(obs_date), MAX(obs_date)
            FROM raw_fred_macro
            GROUP BY series_id
            ORDER BY series_id;
            """
        ).fetchall()

    return {
        sid: (cnt, str(min_d), str(max_d))
        for sid, cnt, min_d, max_d in summary_rows
    }


if __name__ == "__main__":
    stats = ingest_fred()
    total = sum(v[0] for v in stats.values())
    print(f"Upserted ALFRED vintage macro data into {DB_PATH} ({total} total rows across {len(ALFRED_VINTAGES)} vintages):")
    for sid, (cnt, min_d, max_d) in stats.items():
        print(f"  {sid:10s}: {cnt:5d} rows ({min_d} to {max_d})")
