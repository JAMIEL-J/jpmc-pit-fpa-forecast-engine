"""DuckDB schema initialization and point-in-time view definitions."""

from pathlib import Path
import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "output" / "jpmc_fpa.duckdb"

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.config import CURRENT_CUTOFF_DATE

PIT_CUTOFFS = (
    ("v_pit_2024_12_31", "2024-12-31"),
    ("v_pit_2026_11_06", CURRENT_CUTOFF_DATE),
    ("v_pit_latest", CURRENT_CUTOFF_DATE),
)


def get_connection(db_path: Path | str = DB_PATH) -> duckdb.DuckDBPyConnection:
    """Return a DuckDB connection, ensuring the parent directory exists."""
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(path))


def _create_tables(con: duckdb.DuckDBPyConnection) -> None:
    """Create the multi-bank-ready raw and forecast tables."""
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_sec_line_items (
            entity_id       VARCHAR NOT NULL DEFAULT 'JPM',
            accounting_std  VARCHAR NOT NULL DEFAULT 'US_GAAP',
            reporting_ccy   VARCHAR NOT NULL DEFAULT 'USD',
            metric_id       VARCHAR NOT NULL,
            line_item_name  VARCHAR NOT NULL,
            segment         VARCHAR NOT NULL DEFAULT 'CONSOLIDATED',
            period_end      DATE NOT NULL,
            fiscal_year     INTEGER NOT NULL,
            fiscal_quarter  INTEGER NOT NULL,
            value_usd_m     DOUBLE NOT NULL,
            filing_type     VARCHAR NOT NULL,
            filing_date     DATE NOT NULL,
            source_url      VARCHAR NOT NULL,
            PRIMARY KEY (entity_id, metric_id, segment, period_end, filing_date)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_fred_macro (
            series_id       VARCHAR NOT NULL,
            obs_date        DATE NOT NULL,
            release_date    DATE NOT NULL,
            value           DOUBLE NOT NULL,
            PRIMARY KEY (series_id, obs_date, release_date)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS forecast_runs (
            run_id          VARCHAR NOT NULL,
            entity_id       VARCHAR NOT NULL DEFAULT 'JPM',
            cutoff_date     DATE NOT NULL,
            scenario        VARCHAR NOT NULL,
            target_period   DATE NOT NULL,
            metric_id       VARCHAR NOT NULL,
            forecast_usd_m  DOUBLE NOT NULL,
            PRIMARY KEY (run_id, entity_id, scenario, target_period, metric_id)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS significant_items (
            entity_id       VARCHAR NOT NULL,
            period_end      DATE NOT NULL,
            metric_id       VARCHAR NOT NULL,
            item_name       VARCHAR NOT NULL,
            amount_usd_m    DOUBLE NOT NULL,
            filing_date     DATE NOT NULL,
            source_url      VARCHAR NOT NULL,
            PRIMARY KEY (entity_id, period_end, metric_id, item_name)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS model_benchmarks (
            run_id          VARCHAR NOT NULL,
            entity_id       VARCHAR NOT NULL,
            benchmark_name  VARCHAR NOT NULL,
            target_period   DATE NOT NULL,
            metric_id       VARCHAR NOT NULL,
            benchmark_usd_m DOUBLE NOT NULL,
            PRIMARY KEY (run_id, entity_id, benchmark_name, target_period, metric_id)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS ifrs_ecl_stages (
            entity_id       VARCHAR NOT NULL,
            period_end      DATE NOT NULL,
            filing_date     DATE NOT NULL,
            stage1_usd_m    DOUBLE NOT NULL,
            stage2_usd_m    DOUBLE NOT NULL,
            stage3_usd_m    DOUBLE NOT NULL,
            total_ecl_usd_m DOUBLE NOT NULL,
            source_url      VARCHAR NOT NULL,
            PRIMARY KEY (entity_id, period_end, filing_date)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_balance_sheet_items (
            entity_id       VARCHAR NOT NULL,
            accounting_std  VARCHAR NOT NULL,
            reporting_ccy   VARCHAR NOT NULL DEFAULT 'USD',
            statement_type  VARCHAR NOT NULL,
            metric_id       VARCHAR NOT NULL,
            period_end      DATE NOT NULL,
            fiscal_year     INTEGER NOT NULL,
            fiscal_quarter  INTEGER NOT NULL,
            value           DOUBLE,
            filing_date     DATE NOT NULL,
            source_tag      VARCHAR NOT NULL,
            source_url      VARCHAR NOT NULL,
            PRIMARY KEY (entity_id, metric_id, period_end, filing_date)
        );
        """
    )

    con.execute(
        """
        CREATE TABLE IF NOT EXISTS raw_fx_rates (
            pair                VARCHAR NOT NULL,
            period_end          DATE NOT NULL,
            fx_avg_usd_per_gbp  DOUBLE NOT NULL,
            fx_eop_usd_per_gbp  DOUBLE NOT NULL,
            obs_count           INTEGER NOT NULL,
            PRIMARY KEY (pair, period_end)
        );
        """
    )


def _create_pit_view(
    con: duckdb.DuckDBPyConnection, view_name: str, cutoff_date: str
) -> None:
    """Create or replace a point-in-time view for the latest filing <= cutoff_date."""
    con.execute(
        f"""
        CREATE OR REPLACE VIEW {view_name} AS
        SELECT
            entity_id,
            accounting_std,
            reporting_ccy,
            metric_id,
            line_item_name,
            segment,
            period_end,
            fiscal_year,
            fiscal_quarter,
            value_usd_m,
            filing_type,
            filing_date,
            source_url
        FROM raw_sec_line_items
        WHERE filing_date <= DATE '{cutoff_date}'
        QUALIFY ROW_NUMBER() OVER (
            PARTITION BY entity_id, metric_id, segment, period_end
            ORDER BY filing_date DESC
        ) = 1;
        """
    )


def init_db(db_path: Path | str = DB_PATH) -> Path:
    """Initialize tables and point-in-time views in the DuckDB database."""
    path = Path(db_path)
    with get_connection(path) as con:
        _create_tables(con)
        con.execute("DROP VIEW IF EXISTS v_pit_2026_10_31;")
        for view_name, cutoff_date in PIT_CUTOFFS:
            _create_pit_view(con, view_name, cutoff_date)
        for bs_view in ("v_bs_pit_2026_11_06", "v_bs_pit_latest"):
            con.execute(
                f"""
                CREATE OR REPLACE VIEW {bs_view} AS
                SELECT
                    entity_id,
                    accounting_std,
                    reporting_ccy,
                    statement_type,
                    metric_id,
                    period_end,
                    fiscal_year,
                    fiscal_quarter,
                    value,
                    filing_date,
                    source_tag,
                    source_url
                FROM raw_balance_sheet_items
                WHERE filing_date <= DATE '{CURRENT_CUTOFF_DATE}'
                QUALIFY ROW_NUMBER() OVER (
                    PARTITION BY entity_id, metric_id, period_end
                    ORDER BY filing_date DESC
                ) = 1;
                """
            )
    return path


def list_objects(db_path: Path | str = DB_PATH) -> tuple[list[str], list[str]]:
    """Return sorted lists of user tables and views in the database."""
    with get_connection(db_path) as con:
        tables = [
            row[0]
            for row in con.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'main' AND table_type = 'BASE TABLE'
                ORDER BY table_name;
                """
            ).fetchall()
        ]
        views = [
            row[0]
            for row in con.execute(
                """
                SELECT table_name
                FROM information_schema.tables
                WHERE table_schema = 'main' AND table_type = 'VIEW'
                ORDER BY table_name;
                """
            ).fetchall()
        ]
    return tables, views


if __name__ == "__main__":
    db_file = init_db()
    tables, views = list_objects(db_file)
    print(f"Initialized DuckDB database at: {db_file}")
    print(f"Tables ({len(tables)}): {', '.join(tables)}")
    print(f"Views  ({len(views)}): {', '.join(views)}")
