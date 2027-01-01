"""Read-only warehouse queries and append-only demo approvals for the Streamlit app."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from wardline.bootstrap import ensure_local_data
from wardline.config import DUCKDB_PATH, PROCESSED_DIR
from wardline.state import ensure_state_store, resolve_state_path
from wardline.sync_log import ensure_sync_log

APPROVALS_TABLE = "demo.crm_patch_approvals"
VALID_DECISIONS = frozenset({"approved", "rejected"})
STALE_DECISION = "stale"
STALE_REASON = "STALE_LIVE_VALUE"
APPROVAL_COLUMNS = (
    "approval_id",
    "decided_at",
    "patch_id",
    "decision",
    "actor",
    "note",
    "expected_before_value",
    "expected_after_value",
    "reason_code",
)


def prepare_demo_warehouse(db_path: Path = DUCKDB_PATH) -> Path:
    ensure_local_data(db_path=db_path)
    state_path = resolve_state_path(db_path)
    ensure_state_store(state_path)
    ensure_approvals_table(db_path)
    ensure_sync_log(db_path)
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


def followup_tasks(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    try:
        return _query(
            db_path,
            """
            SELECT *
            FROM processed.build2_followup_tasks
            ORDER BY canonical_domain, signal_id
            """,
        )
    except duckdb.Error:
        from wardline.followup import plan_p1_tasks

        signals = _query(db_path, "SELECT * FROM processed.build2_routed_signals")
        return plan_p1_tasks(signals)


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
        frame["approved_before_value"] = ""
        frame["stale_reason"] = ""
        frame["live_value"] = ""
    else:
        frame = frame.merge(latest, on="patch_id", how="left")
        frame["latest_decision"] = frame["latest_decision"].fillna("")
        frame["approved_before_value"] = frame["approved_before_value"].fillna("")
        frame["stale_reason"] = frame["stale_reason"].fillna("")
        frame["live_value"] = frame["live_value"].fillna("")
    return frame


def funnel_stages(processed_dir: Path = PROCESSED_DIR) -> list[dict]:
    """Return the Build 1 funnel stages from the processed summary file."""
    path = processed_dir / "build1_funnel_summary.json"
    summary = json.loads(path.read_text(encoding="utf-8"))
    return [
        {"stage": "Raw rows", "rows": int(summary["total_raw_rows"])},
        {"stage": "After email hygiene", "rows": int(summary["after_email_hygiene"])},
        {"stage": "After customer suppression", "rows": int(summary["after_customer_suppression"])},
        {"stage": "After verification", "rows": int(summary["after_email_verification"])},
        {"stage": "Outbound ready", "rows": int(summary["outbound_ready_buyers"])},
    ]


def trustworthy_arr(db_path: Path = DUCKDB_PATH) -> float:
    frame = _query(
        db_path,
        "SELECT COALESCE(SUM(recommended_acv), 0) AS trustworthy_arr FROM processed.build3_revenue_reconciliation",
    )
    return float(frame.iloc[0]["trustworthy_arr"])


def paying_customers_sent_to_bdrs(db_path: Path = DUCKDB_PATH) -> int:
    frame = _query(
        db_path,
        """
        SELECT COUNT(*) AS leaks
        FROM processed.build2_routed_signals
        WHERE account_status = 'paying_customer'
          AND (routing_destination = 'net_new_routing' OR owner_role = 'bdr')
        """,
    )
    return int(frame.iloc[0]["leaks"])


def customer_health(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    return _query(
        db_path,
        """
        SELECT
            canonical_account_name,
            canonical_domain,
            plan_tier,
            health_score,
            csm,
            renewal_date,
            days_to_renewal,
            true_arr,
            true_arr_at_risk,
            risk_drivers,
            open_setup_tickets,
            scan_ratio,
            onboarding_status,
            marcus_health
        FROM processed.build4_customer_health
        ORDER BY
            CASE health_score WHEN 'Red' THEN 0 WHEN 'Yellow' THEN 1 ELSE 2 END,
            true_arr_at_risk DESC,
            canonical_account_name
        """,
    )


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
    db_path = resolve_state_path(db_path)
    ensure_state_store(db_path)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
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
        existing = {
            str(row[0])
            for row in con.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'demo' AND table_name = 'crm_patch_approvals'
                """
            ).fetchall()
        }
        extras = {
            "expected_before_value": "VARCHAR",
            "expected_after_value": "VARCHAR",
            "reason_code": "VARCHAR",
        }
        for name, sql_type in extras.items():
            if name not in existing:
                con.execute(f"ALTER TABLE {APPROVALS_TABLE} ADD COLUMN {name} {sql_type}")
    finally:
        con.close()


def _patch_row(patch_id: str, db_path: Path) -> pd.Series:
    patches = patch_plan(db_path)
    match = patches[patches["patch_id"].astype(str) == patch_id]
    if match.empty:
        raise ValueError(f"unknown patch_id: {patch_id}")
    return match.iloc[0]


def _insert_approval(row: dict, db_path: Path) -> dict:
    db_path = resolve_state_path(db_path)
    ensure_approvals_table(db_path)
    con = _connect(db_path, read_only=False)
    try:
        con.execute(
            f"""
            INSERT INTO {APPROVALS_TABLE}
            (approval_id, decided_at, patch_id, decision, actor, note,
             expected_before_value, expected_after_value, reason_code)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                row["approval_id"],
                row["decided_at"],
                row["patch_id"],
                row["decision"],
                row["actor"],
                row["note"],
                row["expected_before_value"],
                row["expected_after_value"],
                row["reason_code"],
            ],
        )
    finally:
        con.close()
    return row


def record_approval(
    patch_id: str,
    decision: str,
    db_path: Path = DUCKDB_PATH,
    actor: str = "demo",
    note: str = "Demo mode. Not sent to HubSpot or Salesforce.",
) -> dict:
    if decision not in VALID_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(VALID_DECISIONS)}")
    patch = _patch_row(patch_id, db_path)
    expected_before = str(patch["before_value"])
    latest = latest_approval_row(patch_id, db_path)
    if latest is not None and str(latest.get("decision") or "") == STALE_DECISION:
        live_value = str(latest.get("expected_before_value") or "")
        if live_value:
            expected_before = live_value
    row = {
        "approval_id": str(uuid.uuid4()),
        "decided_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "patch_id": patch_id,
        "decision": decision,
        "actor": actor,
        "note": note,
        "expected_before_value": expected_before,
        "expected_after_value": str(patch["after_value"]),
        "reason_code": "",
    }
    return _insert_approval(row, db_path)


def mark_patch_stale(
    patch_id: str,
    *,
    live_value: object,
    approved_before: object,
    db_path: Path = DUCKDB_PATH,
    actor: str = "salesforce_sync",
) -> dict:
    patch = _patch_row(patch_id, db_path)
    live_text = "" if live_value is None else str(live_value)
    before_text = "" if approved_before is None else str(approved_before)
    row = {
        "approval_id": str(uuid.uuid4()),
        "decided_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "patch_id": patch_id,
        "decision": STALE_DECISION,
        "actor": actor,
        "note": (
            f"{STALE_REASON}: live value {live_text!r} no longer matches "
            f"approved before value {before_text!r}. Approve again after review."
        ),
        "expected_before_value": live_text,
        "expected_after_value": str(patch["after_value"]),
        "reason_code": STALE_REASON,
    }
    return _insert_approval(row, db_path)


def account_names(db_path: Path = DUCKDB_PATH) -> dict[str, str]:
    frame = _query(
        db_path,
        """
        SELECT DISTINCT canonical_domain, canonical_name
        FROM raw.canonical_companies
        """,
    )
    return {
        str(row.canonical_domain): str(row.canonical_name)
        for row in frame.itertuples(index=False)
    }


def approval_log(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    db_path = resolve_state_path(db_path)
    ensure_approvals_table(db_path)
    return _query(
        db_path,
        f"""
        SELECT {", ".join(APPROVAL_COLUMNS)}
        FROM {APPROVALS_TABLE}
        ORDER BY decided_at, approval_id
        """,
    )


def latest_approval_row(patch_id: str, db_path: Path = DUCKDB_PATH) -> dict | None:
    db_path = resolve_state_path(db_path)
    ensure_approvals_table(db_path)
    frame = _query(
        db_path,
        f"""
        SELECT {", ".join(APPROVAL_COLUMNS)}
        FROM {APPROVALS_TABLE}
        WHERE patch_id = ?
        ORDER BY decided_at DESC, approval_id DESC
        LIMIT 1
        """,
        [patch_id],
    )
    if frame.empty:
        return None
    return frame.iloc[0].to_dict()


def latest_approvals(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    db_path = resolve_state_path(db_path)
    ensure_approvals_table(db_path)
    return _query(
        db_path,
        f"""
        SELECT
            patch_id,
            decision AS latest_decision,
            expected_before_value AS approved_before_value,
            reason_code AS stale_reason,
            CASE WHEN decision = '{STALE_DECISION}' THEN expected_before_value ELSE '' END AS live_value
        FROM (
            SELECT
                patch_id,
                decision,
                expected_before_value,
                reason_code,
                ROW_NUMBER() OVER (PARTITION BY patch_id ORDER BY decided_at DESC, approval_id DESC) AS rn
            FROM {APPROVALS_TABLE}
        )
        WHERE rn = 1
        """,
    )


def daily_run_history(
    state_path: Path | None = None,
    demo_path: Path | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, str]:
    """Return run history and per-build stats. Fall back to bundled dry-run data."""
    from wardline.config import DAILY_RUNS_DEMO_PATH, STATE_DB_PATH
    from wardline.state import read_build_stats, read_daily_runs

    state_path = Path(state_path or STATE_DB_PATH)
    demo_path = Path(demo_path or DAILY_RUNS_DEMO_PATH)
    runs = read_daily_runs(state_path)
    stats = read_build_stats(state_path)
    if not runs.empty:
        return runs, stats, "state"
    if demo_path.exists():
        payload = json.loads(demo_path.read_text(encoding="utf-8"))
        runs = pd.DataFrame(payload.get("runs") or [])
        stats = pd.DataFrame(payload.get("build_stats") or [])
        return runs, stats, "bundled"
    return pd.DataFrame(), pd.DataFrame(), "empty"


def system_health_report(
    state_path: Path | None = None,
    demo_path: Path | None = None,
) -> tuple[dict, str]:
    """Return the latest health checks. Fall back to bundled example data."""
    from wardline.config import HEALTH_DEMO_PATH, STATE_DB_PATH
    from wardline.health import load_health_config, runbook_link
    from wardline.state import read_health_checks

    state_path = Path(state_path or STATE_DB_PATH)
    demo_path = Path(demo_path or HEALTH_DEMO_PATH)
    checks = read_health_checks(state_path)
    config = load_health_config()
    if not checks.empty:
        rows = checks.to_dict(orient="records")
        for row in rows:
            row["runbook"] = runbook_link(config, str(row.get("runbook_anchor") or ""))
        fail_count = sum(1 for row in rows if str(row.get("status")) == "fail")
        warn_count = sum(1 for row in rows if str(row.get("status")) == "warn")
        return {
            "run_id": str(rows[0].get("run_id") or ""),
            "checks": rows,
            "fail_count": fail_count,
            "warn_count": warn_count,
            "passed": fail_count == 0,
        }, "state"
    if demo_path.exists():
        payload = json.loads(demo_path.read_text(encoding="utf-8"))
        rows = list(payload.get("checks") or [])
        for row in rows:
            row["runbook"] = runbook_link(config, str(row.get("runbook_anchor") or ""))
        payload["checks"] = rows
        return payload, "bundled"
    return {"checks": [], "fail_count": 0, "warn_count": 0, "passed": True}, "empty"


def stale_patches(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    patches = patch_plan(db_path)
    if patches.empty:
        return patches
    stale = patches[patches["latest_decision"] == STALE_DECISION]
    return stale.reset_index(drop=True)
