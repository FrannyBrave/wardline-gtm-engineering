"""Load Build 4 outputs into DuckDB without touching earlier builds."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH

BUILD4_TABLES = {
    "build4_onboarding_normalized": "build4_onboarding_normalized.csv",
    "build4_customer_health": "build4_customer_health.csv",
}


def load_build4_into_duckdb(processed_dir: Path, db_path: Path = DUCKDB_PATH) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB warehouse not found at {db_path}")
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS processed")
        for table, filename in BUILD4_TABLES.items():
            csv_path = processed_dir / filename
            con.execute(
                f"CREATE OR REPLACE TABLE processed.{table} AS SELECT * FROM read_csv_auto(?, header=true)",
                [str(csv_path)],
            )
        alerts_path = processed_dir / "build4_churn_alerts.json"
        con.execute(
            """
            CREATE OR REPLACE TABLE processed.build4_churn_alerts AS
            SELECT * FROM read_json_auto(?)
            """,
            [str(alerts_path)],
        )
    finally:
        con.close()
    return db_path
