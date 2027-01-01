"""Apply approved Build 3 Salesforce patches and read each record back."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pandas as pd

from wardline.config import DUCKDB_PATH, RAW_DIR
from wardline.demo import (
    STALE_REASON,
    latest_approval_row,
    mark_patch_stale,
    patch_plan,
    prepare_demo_warehouse,
)
from wardline.env import env_flag, env_value, load_env
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.integrations.salesforce.errors import SalesforceError, SalesforceWritesDisabledError
from wardline.sync_log import append_sync_log

SF_PATCH_FIELDS = {
    "plan_tier": "Plan_Tier__c",
    "contract_value": "Contract_Value__c",
}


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


def _write_value(field: str, value: object) -> object:
    if field == "Contract_Value__c":
        return float(value)
    return value


def approved_salesforce_patches(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    patches = patch_plan(db_path)
    if patches.empty:
        return patches
    approved = patches[
        (patches["target_system"] == "salesforce") & (patches["latest_decision"] == "approved")
    ]
    return approved.reset_index(drop=True)


def expected_before_value(row: object, db_path: Path = DUCKDB_PATH) -> str:
    stored = str(getattr(row, "approved_before_value", "") or "")
    if stored:
        return stored
    latest = latest_approval_row(str(row.patch_id), db_path)
    if latest is not None:
        stored = str(latest.get("expected_before_value") or "")
        if stored:
            return stored
    return str(getattr(row, "before_value", "") or "")


def _log_patch(
    *,
    record_id: str,
    field: str,
    after_value: object,
    before_value: object,
    result: str,
    patch_id: str,
    run_id: str,
    db_path: Path,
    detail: str = "",
    retryable: bool = False,
) -> None:
    append_sync_log(
        system="salesforce",
        object_name="Account",
        record_id=record_id,
        fields_changed={field: after_value} if field else {},
        result=result,
        detail=detail or patch_id,
        db_path=db_path,
        run_id=run_id,
        patch_id=patch_id,
        before_values={field: before_value} if field else {},
        retryable=retryable,
    )


def sync_approved_salesforce_patches(
    *,
    apply: bool = False,
    db_path: Path = DUCKDB_PATH,
    raw_dir: Path = RAW_DIR,
    client: SalesforceClient | None = None,
    domains: set[str] | None = None,
    max_writes: int | None = None,
) -> dict:
    del raw_dir
    from wardline.sandbox_demo import sandbox_max_writes

    load_env()
    prepare_demo_warehouse(db_path)
    approved = approved_salesforce_patches(db_path)
    if domains is not None and not approved.empty:
        approved = approved[approved["canonical_domain"].astype(str).isin(domains)].reset_index(drop=True)
    write_cap = sandbox_max_writes() if max_writes is None else max_writes
    run_id = str(uuid.uuid4())
    summary = {
        "mode": "dry_run",
        "run_id": run_id,
        "approved_patches": int(len(approved)),
        "written": 0,
        "matched": 0,
        "mismatched": 0,
        "skipped_applied": 0,
        "stale": 0,
        "failed": 0,
        "missing": 0,
        "max_writes": write_cap,
        "skipped_reason": "",
    }
    if not apply:
        preview = []
        for row in approved.itertuples(index=False):
            preview.append(
                {
                    "patch_id": str(row.patch_id),
                    "object_id": str(row.object_id),
                    "field": str(row.field),
                    "approved_before": expected_before_value(row, db_path),
                    "after_value": str(row.after_value),
                }
            )
        summary["preview"] = preview
        summary["skipped_reason"] = "dry-run default. Pass --apply to write."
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
        for row in approved.itertuples(index=False):
            if summary["written"] >= write_cap:
                summary["skipped_reason"] = "write cap reached"
                break
            company_key = str(row.object_id)
            patch_id = str(row.patch_id)
            field = SF_PATCH_FIELDS.get(str(row.field))
            approved_before = expected_before_value(row, db_path)
            if not field:
                _log_patch(
                    record_id=company_key,
                    field=str(row.field),
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="skipped",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=f"unsupported field for {patch_id}",
                )
                continue
            try:
                live = salesforce.get_account_by_company_key(company_key)
            except SalesforceError as exc:
                _log_patch(
                    record_id=company_key,
                    field=field,
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="failed",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=f"{patch_id} read failed: {exc.message}",
                    retryable=bool(getattr(exc, "retryable", False)),
                )
                summary["failed"] += 1
                continue
            if not live:
                _log_patch(
                    record_id=company_key,
                    field=field,
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="missing",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=f"{patch_id} account {company_key} was not found",
                )
                summary["missing"] += 1
                continue
            live_value = live.get(field)
            record_id = str(live.get("Id") or company_key)
            if _values_match(row.after_value, live_value):
                _log_patch(
                    record_id=record_id,
                    field=field,
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="already_applied",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=f"{patch_id} live value already equals the approved after value",
                )
                summary["skipped_applied"] += 1
                continue
            if not _values_match(approved_before, live_value):
                mark_patch_stale(
                    patch_id,
                    live_value=_clean(live_value),
                    approved_before=approved_before,
                    db_path=db_path,
                )
                _log_patch(
                    record_id=record_id,
                    field=field,
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="stale",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=(
                        f"{STALE_REASON}: {patch_id} live value {_clean(live_value)!r} "
                        f"does not match approved before value {approved_before!r}"
                    ),
                )
                summary["stale"] += 1
                continue
            write_fields = {field: _write_value(field, row.after_value)}
            try:
                salesforce.update_account(record_id, write_fields)
                readback = salesforce.get_account_by_company_key(company_key) or {}
            except SalesforceError as exc:
                _log_patch(
                    record_id=record_id,
                    field=field,
                    after_value=row.after_value,
                    before_value=approved_before,
                    result="failed",
                    patch_id=patch_id,
                    run_id=run_id,
                    db_path=db_path,
                    detail=f"{patch_id} write failed: {exc.message}",
                    retryable=bool(getattr(exc, "retryable", False)),
                )
                summary["failed"] += 1
                continue
            matched = _values_match(row.after_value, readback.get(field))
            _log_patch(
                record_id=str(readback.get("Id") or record_id),
                field=field,
                after_value=row.after_value,
                before_value=approved_before,
                result="matched" if matched else "mismatch",
                patch_id=patch_id,
                run_id=run_id,
                db_path=db_path,
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1
    finally:
        if owns_client:
            salesforce.close()
    return summary


def parse_logged_values(raw: object) -> dict:
    if raw is None or (isinstance(raw, float) and pd.isna(raw)):
        return {}
    if isinstance(raw, dict):
        return raw
    text = str(raw).strip()
    if not text:
        return {}
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return {}
    return loaded if isinstance(loaded, dict) else {}
