"""Load Build 1 outputs into DuckDB without dropping the raw schema."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH
from wardline.load_duckdb import load_raw_into_duckdb

PROCESSED_TABLES = {
    "verified_security_buyers": "verified_security_buyers.csv",
    "instantly_outbound_buyers": "instantly_outbound_buyers.csv",
    "hubspot_outbound_buyers": "hubspot_outbound_buyers.csv",
    "rejection_suppression_log": "build1_rejection_suppression_log.csv",
    "row_decisions": "build1_row_decisions.csv",
}


def load_build1_into_duckdb(
    processed_dir: Path,
    raw_dir: Path,
    db_path: Path = DUCKDB_PATH,
) -> Path:
    if not db_path.exists():
        load_raw_into_duckdb(raw_dir, db_path)
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS processed")
        for table, filename in PROCESSED_TABLES.items():
            csv_path = processed_dir / filename
            con.execute(
                f"CREATE OR REPLACE TABLE processed.{table} AS SELECT * FROM read_csv_auto(?, header=true)",
                [str(csv_path)],
            )
    finally:
        con.close()
    return db_path
