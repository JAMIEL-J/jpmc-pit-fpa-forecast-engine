"""Unit tests for IFRS 9 CSV ingestion, ECL stage ties, and regime warnings."""

from __future__ import annotations

import csv
import sys
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.ingest_ifrs_csv import REQUIRED_COLUMNS, ingest_ifrs_directory
from src.regime_map import comparison_warning


def _write_ifrs_csv(path: Path, row: dict[str, object]) -> None:
    """Write a single-row IFRS CSV with all required columns."""
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(REQUIRED_COLUMNS))
        writer.writeheader()
        writer.writerow(row)


def test_ifrs_rejects_ecl_stage_mismatch(tmp_path: Path) -> None:
    """ingest_ifrs_csv must reject rows where STAGE1+2+3 != ECL_TOTAL (> $1.5M)."""
    csv_dir = tmp_path / "ifrs"
    csv_dir.mkdir()
    db_path = tmp_path / "test.duckdb"

    bad_row = {
        "entity_id": "HSBC",
        "accounting_std": "IFRS",
        "reporting_ccy": "USD",
        "period_end": "2025-12-31",
        "fiscal_year": 2025,
        "fiscal_quarter": 4,
        "filing_date": "2026-02-19",
        "source_url": "https://example.com/hsbc-20f",
        "data_source": "IR_DATA_PACK",
        "NII": 8000.0,
        "NIR": 7000.0,
        "NET_REV": 15000.0,
        "NIE": 8000.0,
        "NIE_COMP": 4500.0,
        "ECL_STAGE1": 100.0,
        "ECL_STAGE2": 200.0,
        "ECL_STAGE3": 300.0,
        "ECL_TOTAL": 900.0,  # 600 != 900
        "PTI": 6100.0,
        "TAX": 1200.0,
        "NET_INC": 4900.0,
        "fx_translation_note": "Reported USD",
    }
    _write_ifrs_csv(csv_dir / "hsbc_quarterly.csv", bad_row)

    with pytest.raises(ValueError, match="ECL_STAGE1\\+2\\+3 != ECL_TOTAL"):
        ingest_ifrs_directory(ifrs_dir=csv_dir, db_path=db_path)


def test_ifrs_accepts_valid_tied_rows(tmp_path: Path) -> None:
    """ingest_ifrs_csv must populate raw_sec_line_items (IFRS) and ifrs_ecl_stages."""
    csv_dir = tmp_path / "ifrs"
    csv_dir.mkdir()
    db_path = tmp_path / "test.duckdb"

    valid_row = {
        "entity_id": "STAN",
        "accounting_std": "IFRS",
        "reporting_ccy": "USD",
        "period_end": "2025-12-31",
        "fiscal_year": 2025,
        "fiscal_quarter": 4,
        "filing_date": "2026-02-21",
        "source_url": "https://example.com/stan-ir",
        "data_source": "IR_DATA_PACK",
        "NII": 2500.0,
        "NIR": 2000.0,
        "NET_REV": 4500.0,
        "NIE": 3000.0,
        "NIE_COMP": 1800.0,
        "ECL_STAGE1": 50.0,
        "ECL_STAGE2": 100.0,
        "ECL_STAGE3": 150.0,
        "ECL_TOTAL": 300.0,
        "PTI": 1200.0,
        "TAX": 300.0,
        "NET_INC": 900.0,
        "fx_translation_note": "Reported USD",
    }
    _write_ifrs_csv(csv_dir / "stan_quarterly.csv", valid_row)

    n_sec, n_stages = ingest_ifrs_directory(ifrs_dir=csv_dir, db_path=db_path)
    assert n_sec == 9
    assert n_stages == 1

    with duckdb.connect(str(db_path), read_only=True) as con:
        stds = con.execute(
            "SELECT DISTINCT accounting_std FROM raw_sec_line_items WHERE entity_id = 'STAN';"
        ).fetchall()
        pcl_val = con.execute(
            "SELECT value_usd_m FROM raw_sec_line_items WHERE entity_id = 'STAN' AND metric_id = 'PCL';"
        ).fetchone()[0]
        stage_row = con.execute(
            "SELECT stage1_usd_m, stage2_usd_m, stage3_usd_m, total_ecl_usd_m FROM ifrs_ecl_stages WHERE entity_id = 'STAN';"
        ).fetchone()

    assert stds == [("IFRS",)]
    assert pcl_val == 300.0
    assert stage_row == (50.0, 100.0, 150.0, 300.0)


def test_regime_comparison_warning() -> None:
    """comparison_warning must explicitly flag CECL vs. IFRS 9."""
    msg = comparison_warning("US_GAAP", "IFRS", fx_translation_note="Constant currency")
    assert msg is not None
    assert "CECL" in msg
    assert "IFRS 9" in msg
    assert "Constant currency" in msg
    assert comparison_warning("US_GAAP", "US_GAAP") is None
