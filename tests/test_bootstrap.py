from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb

from wardline.bootstrap import ensure_local_data
from wardline.config import DUCKDB_PATH
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_ensure_local_data_builds_missing_warehouse(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"

    ensure_local_data(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
    )

    assert (raw_dir / "salesforce_accounts.csv").exists()
    assert (raw_dir / "marcus_implementation_tracker.xlsx").exists()
    assert (processed_dir / "verified_security_buyers.csv").exists()
    assert (processed_dir / "build3_revenue_reconciliation.csv").exists()
    assert db_path.exists()

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        accounts = con.execute("SELECT COUNT(*) FROM raw.salesforce_accounts").fetchone()[0]
    finally:
        con.close()
    assert accounts == 276


def test_ensure_local_data_loads_warehouse_when_raw_pack_exists(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"
    generate_pack(raw_dir, seed=42)

    ensure_local_data(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
    )

    assert db_path.exists()
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        accounts = con.execute("SELECT COUNT(*) FROM raw.salesforce_accounts").fetchone()[0]
    finally:
        con.close()
    assert accounts == 276


def test_ensure_local_data_keeps_existing_warehouse(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"
    generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)
    processed_dir.mkdir()
    repo_processed = Path(__file__).resolve().parents[1] / "data" / "processed"
    for name in (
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
        "build3_crm_reconciliation.csv",
        "build3_revenue_reconciliation.csv",
        "build3_funnel_audit.csv",
        "build3_sync_patch_plan.json",
        "build4_onboarding_normalized.csv",
        "build4_customer_health.csv",
        "build4_churn_alerts.json",
    ):
        (processed_dir / name).write_bytes((repo_processed / name).read_bytes())
    from wardline.bootstrap import load_processed_into_duckdb

    load_processed_into_duckdb(processed_dir, raw_dir, db_path)
    before = db_path.stat().st_mtime_ns

    ensure_local_data(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
    )

    assert db_path.stat().st_mtime_ns == before


def test_marcus_tracker_xlsx_is_repeatable(tmp_path: Path) -> None:
    first = tmp_path / "a"
    second = tmp_path / "b"
    generate_pack(first, seed=42)
    generate_pack(second, seed=42)
    name = "marcus_implementation_tracker.xlsx"
    assert _sha256(first / name) == _sha256(second / name)


def test_shared_warehouse_is_present_for_pipeline_tests() -> None:
    assert DUCKDB_PATH.exists()
