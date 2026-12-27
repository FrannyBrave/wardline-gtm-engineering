"""Load Build 4 source tables from DuckDB with CSV fallbacks."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR


def _read_table(db_path: Path, sql: str, csv_fallback: Path) -> pd.DataFrame:
    if db_path.exists():
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            return con.execute(sql).df()
        except duckdb.Error:
            return pd.read_csv(csv_fallback)
        finally:
            con.close()
    return pd.read_csv(csv_fallback)


def load_sources(
    db_path: Path = DUCKDB_PATH,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
) -> dict[str, pd.DataFrame]:
    sources = {
        "salesforce_accounts": _read_table(db_path, "SELECT * FROM raw.salesforce_accounts", raw_dir / "salesforce_accounts.csv"),
        "zendesk_tickets": _read_table(db_path, "SELECT * FROM raw.zendesk_tickets", raw_dir / "zendesk_tickets.csv"),
        "snowflake_usage_daily": _read_table(
            db_path, "SELECT * FROM raw.snowflake_usage_daily", raw_dir / "snowflake_usage_daily.csv"
        ),
        "revenue": _read_table(
            db_path,
            "SELECT * FROM processed.build3_revenue_reconciliation",
            processed_dir / "build3_revenue_reconciliation.csv",
        ),
    }
    alias_path = reference_dir / "domain_aliases.csv"
    sources["domain_aliases"] = pd.read_csv(alias_path) if alias_path.exists() else pd.DataFrame()
    return sources
