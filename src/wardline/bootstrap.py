"""Build the local synthetic pack and DuckDB warehouse when they are missing."""

from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR, SEED
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb

REQUIRED_RAW_FILES = (
    "salesforce_accounts.csv",
    "salesforce_opportunities.csv",
    "salesforce_billing.csv",
    "hubspot_companies.csv",
    "hubspot_contacts.csv",
    "hubspot_deals.csv",
    "crm_sync_conflicts.csv",
    "inbound_signups.csv",
    "apollo_export_maya.csv",
    "apollo_export_owen.csv",
    "apollo_export_sofia.csv",
    "stripe_customers.csv",
    "stripe_subscriptions.csv",
    "stripe_invoices.csv",
    "snowflake_usage_daily.csv",
    "zendesk_tickets.csv",
    "marcus_implementation_tracker.xlsx",
    "marcus_implementation_tracker.csv",
    "partner_risk_weekly_2026-12-21.csv",
    "_canonical_companies.csv",
)

REQUIRED_PROCESSED_FILES = (
    "verified_security_buyers.csv",
    "instantly_outbound_buyers.csv",
    "hubspot_outbound_buyers.csv",
    "build1_rejection_suppression_log.csv",
    "build1_row_decisions.csv",
    "build1_funnel_summary.json",
    "build1_enrichment_log.csv",
    "build2_routed_signals.csv",
    "build2_slack_alerts.json",
    "build2_suppression_log.csv",
    "build2_followup_tasks.csv",
    "build3_revenue_reconciliation.csv",
    "build3_sync_patch_plan.json",
    "build4_customer_health.csv",
)

REQUIRED_PROCESSED_TABLES = (
    "verified_security_buyers",
    "row_decisions",
    "rejection_suppression_log",
    "build2_routed_signals",
    "build2_followup_tasks",
    "build3_sync_patch_plan",
    "build4_customer_health",
)


def _missing(directory: Path, names: tuple[str, ...]) -> bool:
    return any(not (directory / name).exists() for name in names)


def processed_tables_ready(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'processed'"
            ).fetchall()
        }
    finally:
        con.close()
    return all(name in tables for name in REQUIRED_PROCESSED_TABLES)


def load_processed_into_duckdb(processed_dir: Path, raw_dir: Path, db_path: Path) -> Path:
    from pipelines.build1.warehouse import load_build1_into_duckdb
    from pipelines.build2.warehouse import load_build2_into_duckdb
    from pipelines.build3.warehouse import load_build3_into_duckdb
    from pipelines.build4.warehouse import load_build4_into_duckdb

    load_build1_into_duckdb(processed_dir, raw_dir, db_path)
    load_build2_into_duckdb(processed_dir, db_path)
    load_build3_into_duckdb(processed_dir, db_path)
    load_build4_into_duckdb(processed_dir, db_path)
    return db_path


def ensure_local_data(
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    seed: int = SEED,
) -> Path:
    """Create the seed pack, warehouse, and pipeline outputs if a clone is missing them."""
    raw_dir.mkdir(parents=True, exist_ok=True)
    processed_dir.mkdir(parents=True, exist_ok=True)
    reference_dir.mkdir(parents=True, exist_ok=True)

    if _missing(raw_dir, REQUIRED_RAW_FILES):
        generate_pack(raw_dir, seed=seed)

    if not db_path.exists():
        load_raw_into_duckdb(raw_dir, db_path)

    if _missing(processed_dir, REQUIRED_PROCESSED_FILES):
        from pipelines.build1.run import run_build1
        from pipelines.build2.run import run_build2
        from pipelines.build3.run import run_build3
        from pipelines.build4.run import run_build4

        run_build1(
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
            load_warehouse=True,
        )
        run_build2(
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
            load_warehouse=True,
        )
        run_build3(
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
            load_warehouse=True,
        )
        run_build4(
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
            load_warehouse=True,
        )

    if not processed_tables_ready(db_path):
        load_processed_into_duckdb(processed_dir, raw_dir, db_path)

    return db_path
