"""Single source of truth for active release cutoff & dynamic ingestion ceilings.

Frozen historical backtest cutoffs (e.g., `2024-12-31` for `FY25_PSEUDO_OOS`)
live separately in `src/db.py` and NEVER move automatically.
"""

from __future__ import annotations

from datetime import date

# Active released model snapshot (bumped only on explicit quarterly releases)
CURRENT_CUTOFF_DATE = "2026-11-06"
CURRENT_MAX_PERIOD = "2026-09-30"
EXPECTED_QUARTERS = 19

US_GAAP_ENTITIES = ("JPM", "BAC", "C", "WFC", "GS", "MS")
IFRS_USD_ENTITIES = ("HSBC", "STAN")
IFRS_GBP_ENTITIES = ("BCS", "NWG", "LYG")
ALL_ENTITIES = US_GAAP_ENTITIES + IFRS_USD_ENTITIES + IFRS_GBP_ENTITIES

# Raw ingestion ceiling is decoupled from release cutoff so future quarters
# (e.g., 2026-12-31) are ingested automatically without waiting for a release bump.
INGEST_MAX_PERIOD = date.today().isoformat()


def next_quarter_end(period_end: str) -> str:
    """Return the calendar quarter-end immediately after `YYYY-MM-DD`."""
    y, m = int(period_end[:4]), int(period_end[5:7])
    if m == 3:
        return f"{y}-06-30"
    if m == 6:
        return f"{y}-09-30"
    if m == 9:
        return f"{y}-12-31"
    return f"{y + 1}-03-31"
