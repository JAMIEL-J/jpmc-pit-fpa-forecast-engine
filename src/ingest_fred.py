"""Ingest public FRED macro series into DuckDB (raw_fred_macro)."""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.db import DB_PATH, get_connection, init_db

FRED_SERIES = ("DFF", "DGS10", "UNRATE", "CPIAUCSL")
FRED_CSV_URL = (
    "https://fred.stlouisfed.org/graph/fredgraph.csv"
    "?id={series_id}&cosd=2022-01-01&coed=2026-12-31"
)


def fetch_fred_series(series_id: str, timeout: int = 30) -> pd.DataFrame:
    """Fetch a single FRED series via the public no-key CSV endpoint."""
    url = FRED_CSV_URL.format(series_id=series_id)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()

    rows: list[dict[str, object]] = []
    reader = csv.DictReader(io.StringIO(resp.text))
    for row in reader:
        obs_date = (row.get("observation_date") or "").strip()
        raw_val = (row.get(series_id) or "").strip()
        if not obs_date or not raw_val or raw_val == ".":
            continue
        val = float(raw_val)
        # v1 approximation: public CSV lacks ALFRED vintage release dates,
        # so release_date is set equal to obs_date.
        rows.append(
            {
                "series_id": series_id,
                "obs_date": obs_date,
                "release_date": obs_date,
                "value": val,
            }
        )

    return pd.DataFrame(rows)


def ingest_fred(db_path: Path | str = DB_PATH) -> dict[str, tuple[int, str, str]]:
    """Fetch all configured FRED series and upsert them into raw_fred_macro."""
    init_db(db_path)
    frames = [fetch_fred_series(sid) for sid in FRED_SERIES]
    combined = pd.concat(frames, ignore_index=True)

    with get_connection(db_path) as con:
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
    print(f"Upserted FRED macro data into {DB_PATH} ({total} total rows):")
    for sid, (cnt, min_d, max_d) in stats.items():
        print(f"  {sid:10s}: {cnt:5d} rows ({min_d} to {max_d})")
