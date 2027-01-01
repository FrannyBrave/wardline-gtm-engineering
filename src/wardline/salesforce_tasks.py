"""Create Salesforce Tasks for P1 routed signals. Dry-run is the default."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build2.alerts import build_slack_alerts, write_slack_alerts
from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.demo import prepare_demo_warehouse
from wardline.env import env_flag, env_value, load_env
from wardline.followup import (
    FOLLOWUP_TASKS_NAME,
    SIGNAL_KEY_FIELD,
    default_salesforce_user_id,
    is_salesforce_id,
    plan_p1_tasks,
    read_followup_tasks,
    salesforce_task_fields,
    task_url,
    write_followup_tasks,
)
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.integrations.salesforce.errors import SalesforceWritesDisabledError
from wardline.sandbox_demo import sandbox_max_writes
from wardline.sync_log import append_sync_log

READBACK_FIELDS = ("Subject", "ActivityDate", "Priority", "Status", "OwnerId")


def _clean(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        try:
            return str(int(float(text)))
        except ValueError:
            return text
    return text


def _values_match(expected: object, actual: object) -> bool:
    return _clean(expected) == _clean(actual)


def load_routed_signals(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    path = processed_dir / "build2_routed_signals.csv"
    if not path.exists():
        raise FileNotFoundError(f"Build 2 routed signals not found at {path}")
    return pd.read_csv(path)


def refresh_slack_alerts(processed_dir: Path, routed: pd.DataFrame, tasks: pd.DataFrame) -> list[dict]:
    alerts = build_slack_alerts(routed, tasks)
    write_slack_alerts(processed_dir / "build2_slack_alerts.json", alerts)
    return alerts


def write_local_followup_plan(
    *,
    processed_dir: Path = PROCESSED_DIR,
    raw_dir: Path = RAW_DIR,
    reference_dir: Path = REFERENCE_DIR,
    default_user_id: str | None = None,
) -> pd.DataFrame:
    routed = load_routed_signals(processed_dir)
    tasks = plan_p1_tasks(
        routed,
        raw_dir=raw_dir,
        reference_dir=reference_dir,
        default_user_id=default_user_id,
    )
    write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, tasks)
    refresh_slack_alerts(processed_dir, routed, tasks)
    return tasks


def _readback_matches(expected: dict, record: dict) -> bool:
    for field in READBACK_FIELDS:
        if field not in expected:
            continue
        if not _values_match(expected.get(field), record.get(field)):
            return False
    if expected.get("WhatId") and not _values_match(expected.get("WhatId"), record.get("WhatId")):
        return False
    return True


def _live_what_id(salesforce: SalesforceClient, domain: str, fallback: str) -> str:
    found = salesforce.get_account_by_domain(domain) if domain else None
    if found and found.get("Id"):
        return str(found["Id"])
    if is_salesforce_id(fallback):
        return fallback
    return ""


def sync_p1_followup_tasks(
    *,
    apply: bool = False,
    processed_dir: Path = PROCESSED_DIR,
    raw_dir: Path = RAW_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    client: SalesforceClient | None = None,
    max_writes: int | None = None,
) -> dict:
    load_env()
    prepare_demo_warehouse(db_path)
    routed = load_routed_signals(processed_dir)
    planned = plan_p1_tasks(
        routed,
        raw_dir=raw_dir,
        reference_dir=reference_dir,
        default_user_id=default_salesforce_user_id(),
    )
    write_cap = sandbox_max_writes() if max_writes is None else max_writes
    summary = {
        "mode": "dry_run",
        "p1_signals": int(len(planned)),
        "planned_tasks": int(len(planned)),
        "written": 0,
        "created": 0,
        "existing": 0,
        "matched": 0,
        "mismatched": 0,
        "max_writes": write_cap,
        "skipped_reason": "",
        "owners": [],
    }
    for row in planned.to_dict(orient="records"):
        summary["owners"].append(
            {
                "signal_id": row["signal_id"],
                "owner": row["owner"],
                "owner_id": row["owner_id"],
                "owner_source": row["owner_source"],
            }
        )

    if not apply:
        write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, planned)
        refresh_slack_alerts(processed_dir, routed, planned)
        summary["skipped_reason"] = "dry-run default. Pass --apply to write."
        return summary

    username = env_value("SALESFORCE_USERNAME")
    password = env_value("SALESFORCE_PASSWORD")
    if client is None and (not username or not password):
        write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, planned)
        refresh_slack_alerts(processed_dir, routed, planned)
        summary["skipped_reason"] = "Salesforce credentials are not set. Staying offline."
        return summary
    if client is None and not env_flag("SALESFORCE_ALLOW_WRITES"):
        write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, planned)
        refresh_slack_alerts(processed_dir, routed, planned)
        summary["skipped_reason"] = "SALESFORCE_ALLOW_WRITES is not true. Writes stay gated."
        return summary

    owns_client = client is None
    salesforce = client or SalesforceClient(
        username,
        password,
        env_value("SALESFORCE_SECURITY_TOKEN"),
        domain=env_value("SALESFORCE_DOMAIN") or "login",
        allow_writes=True,
    )
    summary["mode"] = "apply"
    written_rows = planned.copy()
    try:
        if not salesforce.writes_enabled:
            raise SalesforceWritesDisabledError("Salesforce writes are disabled.")
        salesforce.login()
        instance_url = getattr(salesforce, "instance_url", "") or ""
        for index, row in planned.iterrows():
            signal_key = str(row["signal_key"])
            existing = salesforce.get_task_by_signal_key(signal_key)
            if existing:
                task_id = str(existing.get("Id") or "")
                written_rows.at[index, "salesforce_task_id"] = task_id
                written_rows.at[index, "salesforce_task_url"] = task_url(task_id, instance_url)
                written_rows.at[index, "status"] = str(existing.get("Status") or row["status"])
                written_rows.at[index, "what_id"] = str(existing.get("WhatId") or row["what_id"] or "")
                written_rows.at[index, "dry_run"] = False
                append_sync_log(
                    system="salesforce",
                    object_name="Task",
                    record_id=task_id or signal_key,
                    fields_changed={SIGNAL_KEY_FIELD: signal_key, "OwnerId": row["owner_id"]},
                    result="existing",
                    detail=f"{signal_key} owner {row['owner']} -> {row['owner_id']} ({row['owner_source']})",
                    db_path=db_path,
                )
                summary["existing"] += 1
                continue
            if summary["written"] >= write_cap:
                summary["skipped_reason"] = "write cap reached"
                break
            live_what = _live_what_id(salesforce, str(row["canonical_domain"]), str(row["what_id"] or ""))
            payload = dict(row)
            payload["what_id"] = live_what
            fields = salesforce_task_fields(payload)
            if fields.get("OwnerId") == "sandbox-user":
                fields.pop("OwnerId")
            salesforce.upsert_task(signal_key, fields)
            readback = salesforce.get_task_by_signal_key(signal_key) or {}
            matched = _readback_matches(fields, readback)
            task_id = str(readback.get("Id") or "")
            written_rows.at[index, "salesforce_task_id"] = task_id
            written_rows.at[index, "salesforce_task_url"] = task_url(task_id, instance_url) if task_id else row["salesforce_task_url"]
            written_rows.at[index, "what_id"] = str(readback.get("WhatId") or live_what)
            written_rows.at[index, "status"] = str(readback.get("Status") or row["status"])
            written_rows.at[index, "dry_run"] = False
            append_sync_log(
                system="salesforce",
                object_name="Task",
                record_id=task_id or signal_key,
                fields_changed=fields,
                result="matched" if matched else "mismatch",
                detail=f"{signal_key} owner {row['owner']} -> {row['owner_id']} ({row['owner_source']})",
                db_path=db_path,
            )
            summary["written"] += 1
            summary["created"] += 1
            summary["matched" if matched else "mismatched"] += 1
        write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, written_rows)
        refresh_slack_alerts(processed_dir, routed, written_rows)
    finally:
        if owns_client:
            salesforce.close()
    return summary


def local_open_tasks(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    tasks = read_followup_tasks(processed_dir)
    if tasks.empty:
        tasks = write_local_followup_plan(processed_dir=processed_dir)
    return tasks
