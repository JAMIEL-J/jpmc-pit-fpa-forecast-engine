"""Ingest real-time ALFRED vintage macro series (DFF, UNRATE) into DuckDB."""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

import pandas as pd
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE
from src.db import DB_PATH, get_connection, init_db

# Only ingest series actively consumed by the driver engine (zero dead macro data)
FRED_SERIES = ("DFF", "UNRATE")
_BASE_VINTAGES = (
    "2023-03-31", "2023-06-30", "2023-09-30", "2023-12-31",
    "2024-03-31", "2024-06-30", "2024-09-30", "2024-12-31",
    "2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31",
    "2026-03-31", "2026-06-30", "2026-09-30", "2026-11-06",
)
ALFRED_VINTAGES = tuple(sorted(set(_BASE_VINTAGES) | {CURRENT_CUTOFF_DATE}))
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


FRED_DAILY_FX_URL = (
    "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DEXUSUK&cosd=2022-01-01"
)


def ingest_dexusuk_fx(db_path: Path | str = DB_PATH, timeout: int = 60) -> list[tuple[str, float, float, int]]:
    """Fetch daily FRED DEXUSUK (USD per 1 GBP) and upsert quarterly avg/EOP into raw_fx_rates."""
    init_db(db_path)
    resp = requests.get(FRED_DAILY_FX_URL, timeout=timeout)
    resp.raise_for_status()

    daily: list[tuple[str, float]] = []
    for row in csv.DictReader(io.StringIO(resp.text)):
        d = (row.get("observation_date") or row.get("DATE") or "").strip()
        v = (row.get("DEXUSUK") or "").strip()
        if not d or not v or v == ".":
            continue
        daily.append((d, float(v)))

    quarters: dict[str, list[tuple[str, float]]] = {}
    for d, v in daily:
        yr, mo = int(d[:4]), int(d[5:7])
        q = (mo - 1) // 3 + 1
        md = {1: "03-31", 2: "06-30", 3: "09-30", 4: "12-31"}[q]
        q_end = f"{yr}-{md}"
        quarters.setdefault(q_end, []).append((d, v))

    out_rows: list[tuple[str, str, float, float, int]] = []
    for q_end in sorted(quarters):
        obs = sorted(quarters[q_end], key=lambda x: x[0])
        vals = [v for _, v in obs]
        fx_avg = round(sum(vals) / len(vals), 6)
        fx_eop = round(obs[-1][1], 6)
        out_rows.append(("DEXUSUK", q_end, fx_avg, fx_eop, len(vals)))

    with get_connection(db_path) as con:
        con.executemany(
            """
            INSERT INTO raw_fx_rates (pair, period_end, fx_avg_usd_per_gbp, fx_eop_usd_per_gbp, obs_count)
            VALUES (?, CAST(? AS DATE), ?, ?, ?)
            ON CONFLICT (pair, period_end)
            DO UPDATE SET
                fx_avg_usd_per_gbp = excluded.fx_avg_usd_per_gbp,
                fx_eop_usd_per_gbp = excluded.fx_eop_usd_per_gbp,
                obs_count          = excluded.obs_count;
            """,
            out_rows,
        )
    return [(q, avg, eop, n) for _pair, q, avg, eop, n in out_rows]


if __name__ == "__main__":
    stats = ingest_fred()
    total = sum(v[0] for v in stats.values())
    print(f"Upserted ALFRED vintage macro data into {DB_PATH} ({total} total rows across {len(ALFRED_VINTAGES)} vintages):")
    for sid, (cnt, min_d, max_d) in stats.items():
        print(f"  {sid:10s}: {cnt:5d} rows ({min_d} to {max_d})")
    fx_stats = ingest_dexusuk_fx()
    print(f"Upserted FRED DEXUSUK FX rates ({len(fx_stats)} quarters):")
    for q, avg, eop, n in fx_stats[-5:]:
        print(f"  {q}: avg={avg:.4f} eop={eop:.4f} (n={n})")
