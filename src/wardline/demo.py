"""Read-only warehouse queries and append-only demo approvals for the Streamlit app."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from wardline.bootstrap import ensure_local_data
from wardline.config import DUCKDB_PATH

APPROVALS_TABLE = "demo.crm_patch_approvals"
VALID_DECISIONS = frozenset({"approved", "rejected"})


def prepare_demo_warehouse(db_path: Path = DUCKDB_PATH) -> Path:
    ensure_local_data(db_path=db_path)
    ensure_approvals_table(db_path)
    return db_path


def _connect(db_path: Path, read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(db_path), read_only=read_only)


def _query(db_path: Path, sql: str, params: list | None = None) -> pd.DataFrame:
    con = _connect(db_path, read_only=True)
    try:
        if params:
            return con.execute(sql, params).df()
        return con.execute(sql).df()
    finally:
        con.close()


def _clean_json_value(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value)
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        try:
            loaded = json.loads(text)
        except json.JSONDecodeError:
            return text
        return "" if loaded is None else str(loaded)
    return text


def outbound_funnel(db_path: Path = DUCKDB_PATH) -> dict:
    decisions = _query(db_path, "SELECT * FROM processed.row_decisions")
    buyers = _query(db_path, "SELECT * FROM processed.verified_security_buyers")
    dropped = decisions[decisions["reason_code"] != "OUTBOUND_READY"]
    drop_counts = (
        dropped.groupby("reason_code", dropna=False)
        .size()
        .reset_index(name="rows_dropped")
        .sort_values(["rows_dropped", "reason_code"], ascending=[False, True])
        .reset_index(drop=True)
    )
    collisions = 0
    if not buyers.empty:
        collisions = int((buyers.groupby("canonical_domain")["bdr_owner"].nunique() > 1).sum())
    return {
        "rows_in": int(len(decisions)),
        "rows_dropped": int(len(dropped)),
        "verified_buyers": int(len(buyers)),
        "canonical_accounts": int(buyers["canonical_domain"].nunique()) if not buyers.empty else 0,
        "bdr_collisions": collisions,
        "drop_counts": drop_counts,
        "buyers": buyers,
    }


def routed_signals(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    frame = _query(
        db_path,
        """
        SELECT
            signal_id,
            priority,
            signal_type,
            canonical_account_name,
            canonical_domain,
            account_status,
            owner,
            owner_role,
            routing_destination,
            sla_deadline,
            recommended_next_step,
            reason_code
        FROM processed.build2_routed_signals
        ORDER BY priority, canonical_domain, signal_id
        """,
    )
    if frame.empty:
        frame["why_routed"] = []
        return frame
    frame["why_routed"] = frame.apply(_why_routed, axis=1)
    return frame


def _why_routed(row: pd.Series) -> str:
    return (
        f"{row['signal_type']} on a {row['account_status']} account "
        f"went to {row['routing_destination']} because {row['recommended_next_step']}"
    )


def patch_plan(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    frame = _query(
        db_path,
        """
        SELECT
            patch_id,
            target_system,
            object_type,
            object_id,
            canonical_domain,
            field,
            current_value,
            proposed_value,
            system_of_record,
            reason,
            overwrite_protection,
            dry_run
        FROM (
            SELECT unnest(patches, recursive := true)
            FROM processed.build3_sync_patch_plan
        )
        ORDER BY canonical_domain, field, patch_id
        """,
    )
    if frame.empty:
        return frame
    frame["before_value"] = frame["current_value"].map(_clean_json_value)
    frame["after_value"] = frame["proposed_value"].map(_clean_json_value)
    latest = latest_approvals(db_path)
    if latest.empty:
        frame["latest_decision"] = ""
    else:
        frame = frame.merge(latest, on="patch_id", how="left")
        frame["latest_decision"] = frame["latest_decision"].fillna("")
    return frame


def at_risk_customers(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    return _query(
        db_path,
        """
        SELECT
            canonical_account_name,
            canonical_domain,
            health_score,
            csm,
            renewal_date,
            days_to_renewal,
            true_arr_at_risk,
            risk_drivers,
            open_setup_tickets,
            scan_ratio,
            onboarding_status,
            marcus_health
        FROM processed.build4_customer_health
        WHERE health_score IN ('Red', 'Yellow')
        ORDER BY
            CASE health_score WHEN 'Red' THEN 0 ELSE 1 END,
            true_arr_at_risk DESC,
            canonical_account_name
        """,
    )


def ensure_approvals_table(db_path: Path = DUCKDB_PATH) -> None:
    con = _connect(db_path, read_only=False)
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {APPROVALS_TABLE} (
                approval_id VARCHAR,
                decided_at TIMESTAMP,
                patch_id VARCHAR,
                decision VARCHAR,
                actor VARCHAR,
                note VARCHAR
            )
            """
        )
    finally:
        con.close()


def record_approval(
    patch_id: str,
    decision: str,
    db_path: Path = DUCKDB_PATH,
    actor: str = "demo",
    note: str = "Demo mode. Not sent to HubSpot or Salesforce.",
) -> dict:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(VALID_DECISIONS)}")
    patches = patch_plan(db_path)
    if patch_id not in set(patches["patch_id"].astype(str)):
        raise ValueError(f"unknown patch_id: {patch_id}")

    row = {
        "approval_id": str(uuid.uuid4()),
        "decided_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "patch_id": patch_id,
        "decision": decision,
        "actor": actor,
        "note": note,
    }
    ensure_approvals_table(db_path)
    con = _connect(db_path, read_only=False)
    try:
        con.execute(
            f"""
            INSERT INTO {APPROVALS_TABLE}
            (approval_id, decided_at, patch_id, decision, actor, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                row["approval_id"],
                row["decided_at"],
                row["patch_id"],
                row["decision"],
                row["actor"],
                row["note"],
            ],
        )
    finally:
        con.close()
    return row


def approval_log(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    ensure_approvals_table(db_path)
    return _query(
        db_path,
        f"""
        SELECT approval_id, decided_at, patch_id, decision, actor, note
        FROM {APPROVALS_TABLE}
        ORDER BY decided_at, approval_id
        """,
    )


def latest_approvals(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    ensure_approvals_table(db_path)
    return _query(
        db_path,
        f"""
        SELECT patch_id, decision AS latest_decision
        FROM (
            SELECT
                patch_id,
                decision,
                ROW_NUMBER() OVER (PARTITION BY patch_id ORDER BY decided_at DESC, approval_id DESC) AS rn
            FROM {APPROVALS_TABLE}
        )
        WHERE rn = 1
        """,
    )
