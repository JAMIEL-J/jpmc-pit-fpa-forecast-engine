"""Balance sheet & capital identity, positivity, and CET1 range sanity tests for all 11 banks."""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import ALL_ENTITIES, EXPECTED_QUARTERS

DB_PATH = Path(__file__).resolve().parent.parent / "output" / "jpmc_fpa.duckdb"
BS_TOL_M = 5.0


@pytest.mark.parametrize("entity_id", ALL_ENTITIES)
def test_balance_sheet_identity_and_assets_positive(entity_id: str) -> None:
    """Every bank-quarter with A, L, E must satisfy |A - (L + E)| <= $5M and TOTAL_ASSETS > 0."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        rows = con.execute(
            """
            SELECT period_end, metric_id, statement_type, value
            FROM v_bs_pit_latest
            WHERE entity_id = ?;
            """,
            [entity_id],
        ).fetchall()

    assert rows, f"[{entity_id}] No rows in v_bs_pit_latest"
    by_p: dict[str, dict[str, float | None]] = {}
    for p_end, mid, stype, val in rows:
        expected_st = "CAPITAL" if mid == "CET1_RATIO" else "BALANCE_SHEET"
        assert stype == expected_st, f"[{entity_id}] {p_end} {mid} wrong statement_type={stype}"
        by_p.setdefault(str(p_end), {})[mid] = None if val is None else float(val)

    required_bs = ("TOTAL_ASSETS", "TOTAL_LIABILITIES", "TOTAL_EQUITY", "TOTAL_LOANS", "TOTAL_DEPOSITS", "CET1_RATIO")
    assert len(by_p) == EXPECTED_QUARTERS, f"[{entity_id}] expected {EXPECTED_QUARTERS} quarters, got {len(by_p)}"
    for mid in required_bs:
        non_null = sum(1 for m in by_p.values() if m.get(mid) is not None)
        assert non_null == EXPECTED_QUARTERS, f"[{entity_id}] {mid} expected {EXPECTED_QUARTERS} non-null quarters, got {non_null}"

    for p_end, m in sorted(by_p.items()):
        a = m.get("TOTAL_ASSETS")
        l = m.get("TOTAL_LIABILITIES")
        e = m.get("TOTAL_EQUITY")
        assert a is not None and a > 0, f"[{entity_id}] {p_end} non-positive TOTAL_ASSETS={a}"
        assert l is not None and e is not None
        diff = abs(a - (l + e))
        assert diff <= BS_TOL_M, (
            f"[{entity_id}] {p_end} A={a:,.2f} vs L+E={l + e:,.2f} (diff=${diff:.2f}M)"
        )
        cet1 = m.get("CET1_RATIO")
        if cet1 is not None:
            assert 0.05 <= cet1 <= 0.30, (
                f"[{entity_id}] {p_end} CET1_RATIO out of [0.05, 0.30]: {cet1}"
            )


def test_balance_sheet_qoq_jumps_within_25pct() -> None:
    """Guard against divisional/segment tables overwriting Group BS totals (e.g., LYG C12)."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        bad = con.execute(
            """
            WITH bs AS (
                SELECT entity_id, metric_id, period_end, value,
                       LAG(value) OVER (PARTITION BY entity_id, metric_id ORDER BY period_end) AS prev_v
                FROM v_bs_pit_latest
                WHERE metric_id IN ('TOTAL_ASSETS', 'TOTAL_LIABILITIES', 'TOTAL_EQUITY', 'TOTAL_LOANS', 'TOTAL_DEPOSITS')
            )
            SELECT entity_id, metric_id, period_end, prev_v, value,
                   (value - prev_v) / prev_v AS pct_chg
            FROM bs
            WHERE prev_v IS NOT NULL AND prev_v > 0
              AND ABS((value - prev_v) / prev_v) > 0.25
            ORDER BY entity_id, metric_id, period_end;
            """
        ).fetchall()
    assert not bad, f"Unexpected >25% QoQ balance-sheet jump (possible segment table collision): {bad}"


def test_r_htm_rows_not_comparative_lookahead() -> None:
    """Every R_HTM:% balance-sheet row must come from that quarter's own filing (lag <= 90 days)."""
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        bad = con.execute(
            """
            SELECT entity_id, metric_id, period_end, filing_date,
                   DATEDIFF('day', period_end, filing_date) AS lag_days, value, source_tag
            FROM raw_balance_sheet_items
            WHERE source_tag LIKE 'R_HTM:%'
              AND DATEDIFF('day', period_end, filing_date) > 90
            ORDER BY entity_id, period_end, metric_id;
            """
        ).fetchall()
    assert not bad, f"Comparative look-ahead detected in R_HTM rows: {bad}"
