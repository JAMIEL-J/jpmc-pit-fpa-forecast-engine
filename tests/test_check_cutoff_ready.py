"""Unit tests for read-only next-quarter readiness checker (`src/check_cutoff_ready.py`)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.check_cutoff_ready import REQUIRED_BS, REQUIRED_IS, check_readiness
from src.config import ALL_ENTITIES
from src.db import get_connection, init_db


def _seed_quarter(db_path: Path, entities: tuple[str, ...], period_end: str, null_cet1_for: str | None = None) -> None:
    init_db(db_path)
    with get_connection(db_path) as con:
        for eid in entities:
            for mid in REQUIRED_IS:
                con.execute(
                    """
                    INSERT INTO raw_sec_line_items (
                        entity_id, accounting_std, reporting_ccy, metric_id,
                        line_item_name, segment, period_end, fiscal_year,
                        fiscal_quarter, value_usd_m, filing_type, filing_date, source_url
                    ) VALUES (?, 'US_GAAP', 'USD', ?, ?, 'CONSOLIDATED', CAST(? AS DATE), 2026, 4, 100.0, '10-K', DATE '2027-02-20', 'https://example.org');
                    """,
                    [eid, mid, mid, period_end],
                )
            for mid in REQUIRED_BS:
                val = None if (eid == null_cet1_for and mid == "CET1_RATIO") else (0.14 if mid == "CET1_RATIO" else 1000.0)
                con.execute(
                    """
                    INSERT INTO raw_balance_sheet_items (
                        entity_id, accounting_std, reporting_ccy, statement_type,
                        metric_id, period_end, fiscal_year, fiscal_quarter,
                        value, filing_date, source_tag, source_url
                    ) VALUES (?, 'US_GAAP', 'USD', ?, ?, CAST(? AS DATE), 2026, 4, ?, DATE '2027-02-20', 'test', 'https://example.org');
                    """,
                    [eid, "CAPITAL" if mid == "CET1_RATIO" else "BALANCE_SHEET", mid, period_end, val],
                )


def test_readiness_false_when_10_of_11(tmp_path: Path) -> None:
    db = tmp_path / "test.duckdb"
    _seed_quarter(db, ALL_ENTITIES[:-1], "2026-12-31")
    tgt, ready, missing = check_readiness(db, target_period="2026-12-31")
    assert tgt == "2026-12-31"
    assert len(ready) == 10
    assert missing == [ALL_ENTITIES[-1]]


def test_readiness_true_when_11_of_11(tmp_path: Path) -> None:
    db = tmp_path / "test.duckdb"
    _seed_quarter(db, ALL_ENTITIES, "2026-12-31")
    tgt, ready, missing = check_readiness(db, target_period="2026-12-31")
    assert tgt == "2026-12-31"
    assert len(ready) == 11
    assert missing == []


def test_readiness_ignores_null_cet1(tmp_path: Path) -> None:
    db = tmp_path / "test.duckdb"
    _seed_quarter(db, ALL_ENTITIES, "2026-12-31", null_cet1_for="JPM")
    _tgt, ready, missing = check_readiness(db, target_period="2026-12-31")
    assert len(ready) == 10
    assert missing == ["JPM"]
