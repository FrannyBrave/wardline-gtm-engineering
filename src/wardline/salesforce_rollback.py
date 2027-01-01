"""Restore Salesforce fields from the sync log. Dry-run is the default."""

from __future__ import annotations

import uuid
from pathlib import Path

import pandas as pd

from wardline.config import DUCKDB_PATH
from wardline.demo import prepare_demo_warehouse
from wardline.env import env_flag, env_value, load_env
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.integrations.salesforce.errors import SalesforceError, SalesforceWritesDisabledError
from wardline.salesforce_sync import _clean, _values_match, _write_value, parse_logged_values
from wardline.sync_log import append_sync_log, read_sync_log

WRITE_RESULTS = {"matched", "mismatch"}


def _company_key_from_row(row: pd.Series, client_record: dict | None = None) -> str:
    if client_record and client_record.get("Company_Key__c"):
        return str(client_record["Company_Key__c"])
    record_id = str(row.get("record_id") or "")
    if record_id.startswith("001"):
        return ""
    return record_id


def rollback_candidates(
    *,
    db_path: Path = DUCKDB_PATH,
    run_id: str = "",
    patch_id: str = "",
) -> pd.DataFrame:
    log = read_sync_log(db_path)
    if log.empty:
        return log
    rows = log[
        (log["system"] == "salesforce")
        & (log["object_name"] == "Account")
        & (log["result"].isin(WRITE_RESULTS))
    ].copy()
    if run_id:
        rows = rows[rows["run_id"].astype(str) == run_id]
    if patch_id:
        rows = rows[rows["patch_id"].astype(str) == patch_id]
    if rows.empty:
        return rows.reset_index(drop=True)
    rows = rows.sort_values(["logged_at", "log_id"]).drop_duplicates("patch_id", keep="last")
    return rows.reset_index(drop=True)


def rollback_salesforce_writes(
    *,
    apply: bool = False,
    db_path: Path = DUCKDB_PATH,
    client: SalesforceClient | None = None,
    run_id: str = "",
    patch_id: str = "",
    max_writes: int | None = None,
) -> dict:
    from wardline.sandbox_demo import sandbox_max_writes

    load_env()
    prepare_demo_warehouse(db_path)
    write_cap = sandbox_max_writes() if max_writes is None else max_writes
    rollback_run_id = str(uuid.uuid4())
    candidates = rollback_candidates(db_path=db_path, run_id=run_id, patch_id=patch_id)
    planned = []
    for row in candidates.itertuples(index=False):
        before_values = parse_logged_values(row.before_values)
        after_values = parse_logged_values(row.fields_changed)
        planned.append(
            {
                "patch_id": str(row.patch_id or ""),
                "record_id": str(row.record_id or ""),
                "before_values": before_values,
                "after_values": after_values,
                "source_run_id": str(row.run_id or ""),
            }
        )
    summary = {
        "mode": "dry_run",
        "run_id": rollback_run_id,
        "source_run_id": run_id,
        "patch_id": patch_id,
        "candidates": int(len(planned)),
        "planned": planned,
        "written": 0,
        "matched": 0,
        "mismatched": 0,
        "conflicts": 0,
        "skipped_restored": 0,
        "failed": 0,
        "max_writes": write_cap,
        "skipped_reason": "",
    }
    if not run_id and not patch_id:
        summary["skipped_reason"] = "Pass --run-id or --patch-id."
        return summary
    if not apply:
        summary["skipped_reason"] = "dry-run default. Pass --apply to restore."
        return summary

    username = env_value("SALESFORCE_USERNAME")
    password = env_value("SALESFORCE_PASSWORD")
    if client is None and (not username or not password):
        summary["skipped_reason"] = "Salesforce credentials are not set. Staying offline."
        return summary
    if client is None and not env_flag("SALESFORCE_ALLOW_WRITES"):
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
    try:
        if not salesforce.writes_enabled:
            raise SalesforceWritesDisabledError("Salesforce writes are disabled.")
        salesforce.login()
        for item in planned:
            if summary["written"] >= write_cap:
                summary["skipped_reason"] = "write cap reached"
                break
            before_values = item["before_values"]
            after_values = item["after_values"]
            if not before_values or not after_values:
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=item["record_id"],
                    fields_changed=after_values,
                    result="skipped",
                    detail=f"{item['patch_id']} rollback skipped: logged before or after value is missing",
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values=before_values,
                )
                continue
            field = next(iter(after_values))
            after_value = after_values[field]
            before_value = before_values.get(field, "")
            record_id = item["record_id"]
            try:
                live = None
                if record_id.startswith("001"):
                    live = salesforce.get_account(record_id)
                company_key = _company_key_from_row(pd.Series(item), live)
                if live is None and company_key:
                    live = salesforce.get_account_by_company_key(company_key)
                if live is None and not record_id.startswith("001"):
                    live = salesforce.get_account_by_company_key(record_id)
            except SalesforceError as exc:
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=record_id,
                    fields_changed={field: before_value},
                    result="failed",
                    detail=f"{item['patch_id']} rollback read failed: {exc.message}",
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values={field: after_value},
                    retryable=bool(getattr(exc, "retryable", False)),
                )
                summary["failed"] += 1
                continue
            if not live:
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=record_id,
                    fields_changed={field: before_value},
                    result="missing",
                    detail=f"{item['patch_id']} rollback account was not found",
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values={field: after_value},
                )
                continue
            live_value = live.get(field)
            live_id = str(live.get("Id") or record_id)
            company_key = str(live.get("Company_Key__c") or company_key or record_id)
            if _values_match(before_value, live_value):
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=live_id,
                    fields_changed={field: before_value},
                    result="already_restored",
                    detail=f"{item['patch_id']} live value already equals the logged before value",
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values={field: after_value},
                )
                summary["skipped_restored"] += 1
                continue
            if not _values_match(after_value, live_value):
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=live_id,
                    fields_changed={field: before_value},
                    result="conflict",
                    detail=(
                        f"ROLLBACK_CONFLICT: {item['patch_id']} live value {_clean(live_value)!r} "
                        f"no longer equals the value Wardline wrote {_clean(after_value)!r}"
                    ),
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values={field: after_value},
                )
                summary["conflicts"] += 1
                continue
            try:
                salesforce.update_account(live_id, {field: _write_value(field, before_value)})
                readback = salesforce.get_account_by_company_key(company_key) or salesforce.get_account(live_id)
            except SalesforceError as exc:
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=live_id,
                    fields_changed={field: before_value},
                    result="failed",
                    detail=f"{item['patch_id']} rollback write failed: {exc.message}",
                    db_path=db_path,
                    run_id=rollback_run_id,
                    patch_id=item["patch_id"],
                    before_values={field: after_value},
                    retryable=bool(getattr(exc, "retryable", False)),
                )
                summary["failed"] += 1
                continue
            matched = _values_match(before_value, (readback or {}).get(field))
            append_sync_log(
                system="salesforce",
                object_name="Account",
                record_id=str((readback or {}).get("Id") or live_id),
                fields_changed={field: before_value},
                result="rollback_matched" if matched else "rollback_mismatch",
                detail=item["patch_id"],
                db_path=db_path,
                run_id=rollback_run_id,
                patch_id=item["patch_id"],
                before_values={field: after_value},
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1
    finally:
        if owns_client:
            salesforce.close()
    return summary
