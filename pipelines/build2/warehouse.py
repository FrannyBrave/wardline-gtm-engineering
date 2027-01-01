"""Load Build 2 outputs into DuckDB without touching raw or Build 1 tables."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH

BUILD2_TABLES = {
    "build2_routed_signals": "build2_routed_signals.csv",
    "build2_suppression_log": "build2_suppression_log.csv",
    "build2_followup_tasks": "build2_followup_tasks.csv",
}


def load_build2_into_duckdb(processed_dir: Path, db_path: Path = DUCKDB_PATH) -> Path:
    if not db_path.exists():
        raise FileNotFoundError(f"DuckDB warehouse not found at {db_path}")
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS processed")
        for table, filename in BUILD2_TABLES.items():
            csv_path = processed_dir / filename
            if not csv_path.exists():
                continue
            con.execute(
                f"CREATE OR REPLACE TABLE processed.{table} AS SELECT * FROM read_csv_auto(?, header=true)",
                [str(csv_path)],
            )
        alerts_path = processed_dir / "build2_slack_alerts.json"
        con.execute(
            """
            CREATE OR REPLACE TABLE processed.build2_slack_alerts AS
            SELECT * FROM read_json_auto(?)
            """,
            [str(alerts_path)],
        )
    finally:
        con.close()
    return db_path
