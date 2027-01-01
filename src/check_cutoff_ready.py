"""Read-only readiness checker for the next quarterly release cutoff.

Inspects raw DuckDB tables (`raw_sec_line_items`, `raw_balance_sheet_items`,
`raw_fx_rates`) for `next_quarter_end(CURRENT_MAX_PERIOD)` and reports which
of the 11 banks already have complete P&L, Balance Sheet, and CET1 rows.

Never mutates DuckDB, Excel workbooks, or `src/config.py`. Always exits 0.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import ALL_ENTITIES, CURRENT_MAX_PERIOD, next_quarter_end
from src.db import DB_PATH, get_connection

REQUIRED_IS = {"NII", "NIR", "NET_REV", "NIE", "PCL", "PTI", "TAX", "NET_INC"}
REQUIRED_BS = {"TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY", "TOTAL_LOANS", "TOTAL_DEPOSITS", "CET1_RATIO"}


def check_readiness(db_path: Path | str = DB_PATH, target_period: str | None = None) -> tuple[str, list[str], list[str]]:
    """Return (target_period, ready_entities, missing_entities)."""
    tgt = target_period or next_quarter_end(CURRENT_MAX_PERIOD)
    ready: list[str] = []
    missing: list[str] = []

    with get_connection(db_path) as con:
        for eid in ALL_ENTITIES:
            is_mids = {
                r[0]
                for r in con.execute(
                    """
                    SELECT DISTINCT metric_id
                    FROM raw_sec_line_items
                    WHERE entity_id = ? AND segment = 'CONSOLIDATED' AND period_end = CAST(? AS DATE);
                    """,
                    [eid, tgt],
                ).fetchall()
            }
            bs_mids = {
                r[0]
                for r in con.execute(
                    """
                    SELECT DISTINCT metric_id
                    FROM raw_balance_sheet_items
                    WHERE entity_id = ? AND period_end = CAST(? AS DATE) AND value IS NOT NULL;
                    """,
                    [eid, tgt],
                ).fetchall()
            }
            if REQUIRED_IS.issubset(is_mids) and REQUIRED_BS.issubset(bs_mids):
                ready.append(eid)
            else:
                missing.append(eid)

    return tgt, ready, missing


def main() -> int:
    tgt, ready, missing = check_readiness()
    all_ready = len(ready) == len(ALL_ENTITIES)
    if all_ready:
        summary = f"Q-roll ready for {tgt}: {len(ready)}/{len(ALL_ENTITIES)} banks complete — run quarterly release."
    else:
        summary = f"{tgt} status: {len(ready)}/{len(ALL_ENTITIES)} banks complete (missing: {', '.join(missing)})."
    print(summary)

    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"NEXT_Q_PERIOD={tgt}\n")
            f.write(f"NEXT_Q_READY={'true' if all_ready else 'false'}\n")
            f.write(f"NEXT_Q_SUMMARY={summary}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
