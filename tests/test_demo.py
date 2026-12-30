from __future__ import annotations

from pathlib import Path

import duckdb

from wardline.bootstrap import processed_tables_ready
from wardline.config import DUCKDB_PATH
from wardline.demo import (
    approval_log,
    at_risk_customers,
    outbound_funnel,
    patch_plan,
    prepare_demo_warehouse,
    record_approval,
    routed_signals,
)


def test_prepare_demo_warehouse_loads_processed_tables() -> None:
    prepare_demo_warehouse()
    assert processed_tables_ready(DUCKDB_PATH)
    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    try:
        buyers = con.execute("SELECT COUNT(*) FROM processed.verified_security_buyers").fetchone()[0]
        signals = con.execute("SELECT COUNT(*) FROM processed.build2_routed_signals").fetchone()[0]
        health = con.execute("SELECT COUNT(*) FROM processed.build4_customer_health").fetchone()[0]
    finally:
        con.close()
    assert buyers == 216
    assert signals == 165
    assert health == 160


def test_outbound_funnel_matches_build1_totals() -> None:
    funnel = outbound_funnel()
    assert funnel["rows_in"] == 520
    assert funnel["verified_buyers"] == 216
    assert funnel["bdr_collisions"] == 0
    assert funnel["canonical_accounts"] == 96
    reasons = set(funnel["drop_counts"]["reason_code"])
    assert "PERSONAL_EMAIL" in reasons
    assert "EXISTING_CUSTOMER" in reasons
    assert int(funnel["drop_counts"]["rows_dropped"].sum()) == funnel["rows_dropped"]


def test_routed_signals_include_owner_sla_and_why() -> None:
    signals = routed_signals()
    assert len(signals) == 165
    assert signals["owner"].astype(str).str.len().gt(0).all()
    assert signals["sla_deadline"].notna().all()
    assert signals["why_routed"].astype(str).str.len().gt(0).all()
    expansion = signals[signals["signal_type"] == "expansion_sixth_server"]
    assert set(expansion["canonical_domain"]) == {"cinder.com", "quillstack.com", "truewire.com"}


def test_patch_plan_has_before_and_after_values() -> None:
    patches = patch_plan()
    assert len(patches) == 268
    assert patches["patch_id"].is_unique
    assert patches["before_value"].astype(str).str.len().gt(0).all()
    assert patches["after_value"].astype(str).str.len().gt(0).all()
    sample = patches.iloc[0]
    assert sample["before_value"] != sample["after_value"] or sample["reason"]


def test_at_risk_customers_include_score_drivers() -> None:
    health = at_risk_customers()
    assert set(health["health_score"]).issubset({"Red", "Yellow"})
    red = health[health["health_score"] == "Red"]
    assert len(red) == 18
    assert red["risk_drivers"].astype(str).str.len().gt(0).all()


def test_approvals_are_append_only_and_local(tmp_path: Path) -> None:
    source = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    dest_path = tmp_path / "wardline.duckdb"
    dest = duckdb.connect(str(dest_path))
    try:
        source.execute("DETACH DATABASE IF EXISTS copy_src")
        dest.execute(f"ATTACH '{DUCKDB_PATH.as_posix()}' AS src (READ_ONLY)")
        dest.execute("CREATE SCHEMA processed")
        dest.execute("CREATE TABLE processed.build3_sync_patch_plan AS SELECT * FROM src.processed.build3_sync_patch_plan")
    finally:
        source.close()
        dest.close()

    patches = patch_plan(dest_path)
    patch_id = str(patches.iloc[0]["patch_id"])
    first = record_approval(patch_id, "approved", dest_path)
    second = record_approval(patch_id, "rejected", dest_path)
    log = approval_log(dest_path)
    assert len(log) == 2
    assert list(log["decision"]) == ["approved", "rejected"]
    assert first["approval_id"] != second["approval_id"]
    latest = patch_plan(dest_path)
    assert latest.loc[latest["patch_id"] == patch_id, "latest_decision"].iloc[0] == "rejected"
    assert "Demo mode. Not sent to HubSpot or Salesforce." in set(log["note"])
