"""Load Build 3 source tables from DuckDB with CSV fallbacks."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from wardline.config import DUCKDB_PATH, RAW_DIR, REFERENCE_DIR


def _read_table(db_path: Path, sql: str, csv_fallback: Path) -> pd.DataFrame:
    if db_path.exists():
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            return con.execute(sql).df()
        finally:
            con.close()
    return pd.read_csv(csv_fallback)


def load_sources(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR, reference_dir: Path = REFERENCE_DIR) -> dict[str, pd.DataFrame]:
    sources = {
        "salesforce_accounts": _read_table(db_path, "SELECT * FROM raw.salesforce_accounts", raw_dir / "salesforce_accounts.csv"),
        "salesforce_opportunities": _read_table(
            db_path, "SELECT * FROM raw.salesforce_opportunities", raw_dir / "salesforce_opportunities.csv"
        ),
        "salesforce_billing": _read_table(db_path, "SELECT * FROM raw.salesforce_billing", raw_dir / "salesforce_billing.csv"),
        "hubspot_companies": _read_table(db_path, "SELECT * FROM raw.hubspot_companies", raw_dir / "hubspot_companies.csv"),
        "hubspot_contacts": _read_table(db_path, "SELECT * FROM raw.hubspot_contacts", raw_dir / "hubspot_contacts.csv"),
        "hubspot_deals": _read_table(db_path, "SELECT * FROM raw.hubspot_deals", raw_dir / "hubspot_deals.csv"),
        "crm_sync_conflicts": _read_table(db_path, "SELECT * FROM raw.crm_sync_conflicts", raw_dir / "crm_sync_conflicts.csv"),
        "stripe_customers": _read_table(db_path, "SELECT * FROM raw.stripe_customers", raw_dir / "stripe_customers.csv"),
        "stripe_subscriptions": _read_table(
            db_path, "SELECT * FROM raw.stripe_subscriptions", raw_dir / "stripe_subscriptions.csv"
        ),
        "stripe_invoices": _read_table(db_path, "SELECT * FROM raw.stripe_invoices", raw_dir / "stripe_invoices.csv"),
    }
    alias_path = reference_dir / "domain_aliases.csv"
    sources["domain_aliases"] = pd.read_csv(alias_path) if alias_path.exists() else pd.DataFrame()
    return sources
