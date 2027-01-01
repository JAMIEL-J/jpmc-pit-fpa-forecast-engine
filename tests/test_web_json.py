"""Verify exported web JSON files for schema, NaN-freedom, and DuckDB parity."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import EXPECTED_QUARTERS

ROOT = Path(__file__).resolve().parent.parent
WEB_DATA_DIR = ROOT / "web" / "public" / "data"
DB_PATH = ROOT / "output" / "jpmc_fpa.duckdb"
REQUIRED_ENTITIES = {"JPM", "BAC", "C", "WFC", "GS", "MS"}
REQUIRED_FILES = (
    "peers_summary.json",
    "backtest_leaderboard.json",
    "variance_bridges.json",
    "significant_items.json",
    "bank_compare.json",
)


def _reject_nan(constant: str) -> None:
    raise ValueError(f"Invalid JSON numeric constant: {constant}")


def _load_strict(path: Path) -> dict:
    assert path.exists(), f"Missing exported JSON: {path}"
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=_reject_nan)


def test_all_json_files_valid_and_nan_free() -> None:
    """All 4 JSON files must exist, parse strictly without NaN/Inf, and have excluded_peers as a list."""
    for fname in REQUIRED_FILES:
        data = _load_strict(WEB_DATA_DIR / fname)
        assert "generated_at_utc" in data
        assert isinstance(data["excluded_peers"], list)
        assert data["excluded_peers"] == []


def test_json_matches_duckdb_totals_within_1m() -> None:
    """peers_summary and backtest_leaderboard must match DuckDB within $1.0M."""
    peers_data = _load_strict(WEB_DATA_DIR / "peers_summary.json")
    bt_data = _load_strict(WEB_DATA_DIR / "backtest_leaderboard.json")
    vb_data = _load_strict(WEB_DATA_DIR / "variance_bridges.json")
    sig_data = _load_strict(WEB_DATA_DIR / "significant_items.json")
    cmp_data = _load_strict(WEB_DATA_DIR / "bank_compare.json")

    assert {p["entity_id"] for p in peers_data["peers"]} >= REQUIRED_ENTITIES
    assert {r["entity_id"] for r in bt_data["records"]} >= REQUIRED_ENTITIES
    assert {r["entity_id"] for r in vb_data["annual"]} >= REQUIRED_ENTITIES
    assert {i["entity_id"] for i in sig_data["items"]} >= REQUIRED_ENTITIES
    assert {b["entity_id"] for b in cmp_data["banks"]} >= REQUIRED_ENTITIES | {"HSBC", "STAN", "BCS", "NWG", "LYG"}
    for b in cmp_data["banks"]:
        assert len(b["quarterly"]) == EXPECTED_QUARTERS, f"{b['entity_id']} expected {EXPECTED_QUARTERS} quarters in bank_compare.json"

    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        db_rev = dict(
            con.execute(
                """
                SELECT entity_id, SUM(value_usd_m)
                FROM v_pit_latest
                WHERE segment = 'CONSOLIDATED' AND fiscal_year = 2025 AND metric_id = 'NET_REV'
                GROUP BY entity_id;
                """
            ).fetchall()
        )
        db_ni25 = dict(
            con.execute(
                """
                SELECT entity_id, SUM(value_usd_m)
                FROM v_pit_latest
                WHERE segment = 'CONSOLIDATED' AND fiscal_year = 2025 AND metric_id = 'NET_INC'
                GROUP BY entity_id;
                """
            ).fetchall()
        )
        db_fcst25 = dict(
            con.execute(
                """
                SELECT entity_id, SUM(forecast_usd_m)
                FROM forecast_runs
                WHERE run_id = 'FY25_PSEUDO_OOS' AND scenario = 'BASE' AND metric_id = 'NET_INC'
                GROUP BY entity_id;
                """
            ).fetchall()
        )
        db_bridge = {
            (eid, comp): float(val)
            for eid, comp, val in con.execute(
                """
                SELECT entity_id, component, SUM(net_inc_impact_m)
                FROM variance_bridge
                WHERE run_id = 'FY25_PSEUDO_OOS' AND scenario = 'BASE'
                GROUP BY entity_id, component;
                """
            ).fetchall()
        }

    for p in peers_data["peers"]:
        eid = p["entity_id"]
        if eid in db_rev:
            assert abs(p["fy25_net_rev_m"] - db_rev[eid]) <= 1.0

    for rec in bt_data["records"]:
        if rec["fiscal_year"] == 2025:
            eid = rec["entity_id"]
            assert abs(rec["reported_actual_ni_m"] - db_ni25[eid]) <= 1.0
            assert abs(rec["base_core_fcst_ni_m"] - db_fcst25[eid]) <= 1.0

    for ann in vb_data["annual"]:
        eid = ann["entity_id"]
        expected_tot = 0.0
        for comp, val in ann.items():
            if not comp.endswith("_VAR"):
                continue
            assert abs(val - db_bridge[(eid, comp)]) <= 0.1, f"{eid} {comp} drift"
            expected_tot += db_bridge[(eid, comp)]
        assert abs(ann["total_bridge_m"] - expected_tot) <= 0.1, f"{eid} total_bridge_m drift"


def test_readme_matches_duckdb_numbers() -> None:
    """README.md summary figures must match all 12 FY25 BEAR/BASE/BULL/Naive cells."""
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    with duckdb.connect(str(DB_PATH), read_only=True) as con:
        scen_rows = con.execute(
            """
            SELECT entity_id, scenario, SUM(forecast_usd_m)
            FROM forecast_runs
            WHERE run_id = 'FY25_PSEUDO_OOS' AND metric_id = 'NET_INC'
            GROUP BY entity_id, scenario;
            """
        ).fetchall()
        naive_rows = con.execute(
            """
            SELECT entity_id, SUM(benchmark_usd_m)
            FROM model_benchmarks
            WHERE run_id = 'FY25_PSEUDO_OOS'
              AND benchmark_name = 'TRAILING_4Q_NAIVE'
              AND metric_id = 'NET_INC'
            GROUP BY entity_id;
            """
        ).fetchall()
    for eid, scen, val in scen_rows:
        expected_str = f"{val:,.1f}"
        assert expected_str in readme_text, (
            f"README.md missing or stale {eid} FY25 {scen} NI: {expected_str}"
        )
    for eid, val in naive_rows:
        expected_str = f"{val:,.1f}"
        assert expected_str in readme_text, (
            f"README.md missing or stale {eid} FY25 Naive NI: {expected_str}"
        )
