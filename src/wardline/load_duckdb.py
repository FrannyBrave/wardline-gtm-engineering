"""Load the raw Milestone 0 pack into a local DuckDB warehouse."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH

CSV_TABLES = {
    "salesforce_accounts": "salesforce_accounts.csv",
    "salesforce_opportunities": "salesforce_opportunities.csv",
    "salesforce_billing": "salesforce_billing.csv",
    "hubspot_companies": "hubspot_companies.csv",
    "hubspot_contacts": "hubspot_contacts.csv",
    "hubspot_deals": "hubspot_deals.csv",
    "crm_sync_conflicts": "crm_sync_conflicts.csv",
    "inbound_signups": "inbound_signups.csv",
    "stripe_customers": "stripe_customers.csv",
    "stripe_subscriptions": "stripe_subscriptions.csv",
    "stripe_invoices": "stripe_invoices.csv",
    "snowflake_usage_daily": "snowflake_usage_daily.csv",
    "zendesk_tickets": "zendesk_tickets.csv",
    "canonical_companies": "_canonical_companies.csv",
}


def _load_raw_tables(con: duckdb.DuckDBPyConnection, raw_dir: Path) -> None:
    con.execute("CREATE SCHEMA IF NOT EXISTS raw")
    for table, filename in CSV_TABLES.items():
        csv_path = raw_dir / filename
        con.execute(
            f"CREATE OR REPLACE TABLE raw.{table} AS SELECT * FROM read_csv_auto(?, header=true, ignore_errors=true)",
            [str(csv_path)],
        )

    apollo_files = sorted(raw_dir.glob("apollo_export_*.csv"))
    if apollo_files:
        selects = " UNION ALL BY NAME ".join(
            [f"SELECT * FROM read_csv_auto('{path.as_posix()}', header=true)" for path in apollo_files]
        )
        con.execute(f"CREATE OR REPLACE TABLE raw.apollo_exports AS {selects}")

    partner_files = sorted(raw_dir.glob("partner_risk_*.csv"))
    partner_path = raw_dir / "partner_risk_weekly_2026-12-21.csv"
    if partner_files:
        partner_path = partner_files[0] if not partner_path.exists() else partner_path

    # Messy files stay queryable as raw text lines so later pipelines can parse them.
    for table, filename in {
        "marcus_implementation_tracker_csv": "marcus_implementation_tracker.csv",
        "partner_risk_weekly": partner_path.name,
    }.items():
        path = raw_dir / filename
        con.execute(
            f"""
            CREATE OR REPLACE TABLE raw.{table} AS
            SELECT row_number() OVER () AS line_number, line
            FROM read_csv(?, header=false, columns={{'line': 'VARCHAR'}}, sep='\\x1e', quote='', escape='')
            """,
            [str(path)],
        )


def load_raw_into_duckdb(raw_dir: Path, db_path: Path = DUCKDB_PATH) -> Path:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    con = duckdb.connect(str(db_path))
    try:
        _load_raw_tables(con, raw_dir)
    finally:
        con.close()
    return db_path


def reload_raw_into_duckdb(raw_dir: Path, db_path: Path = DUCKDB_PATH) -> Path:
    """Refresh raw tables after a daily feed. Does not delete the warehouse file."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if not db_path.exists():
        return load_raw_into_duckdb(raw_dir, db_path)
    con = duckdb.connect(str(db_path))
    try:
        _load_raw_tables(con, raw_dir)
    finally:
        con.close()
    return db_path
