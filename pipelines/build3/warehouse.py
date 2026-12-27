"""Load Build 3 outputs into DuckDB without touching raw or earlier builds."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH

BUILD3_TABLES = {
    "build3_crm_reconciliation": "build3_crm_reconciliation.csv",
    "build3_revenue_reconciliation": "build3_revenue_reconciliation.csv",
    "build3_funnel_audit": "build3_funnel_audit.csv",
}


def load_build3_into_duckdb(processed_dir: Path, db_path: Path = DUCKDB_PATH) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB warehouse not found at {db_path}")
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS processed")
        for table, filename in BUILD3_TABLES.items():
            csv_path = processed_dir / filename
            con.execute(
                f"CREATE OR REPLACE TABLE processed.{table} AS SELECT * FROM read_csv_auto(?, header=true)",
                [str(csv_path)],
            )
        plan_path = processed_dir / "build3_sync_patch_plan.json"
        con.execute(
            """
            CREATE OR REPLACE TABLE processed.build3_sync_patch_plan AS
            SELECT * FROM read_json_auto(?)
            """,
            [str(plan_path)],
        )
    finally:
        con.close()
    return db_path
