"""Apply approved Build 3 Salesforce patches and read each record back."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from wardline.config import DUCKDB_PATH, RAW_DIR
from wardline.demo import patch_plan, prepare_demo_warehouse
from wardline.env import env_flag, env_value, load_env
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.integrations.salesforce.errors import SalesforceWritesDisabledError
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


def approved_salesforce_patches(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    patches = patch_plan(db_path)
    if patches.empty:
        return patches
    approved = patches[
        (patches["target_system"] == "salesforce") & (patches["latest_decision"] == "approved")
    ]
    return approved.reset_index(drop=True)


def account_seed_rows(raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    accounts = pd.read_csv(raw_dir / "salesforce_accounts.csv")
    primary = accounts[accounts["is_duplicate_record"].astype(str).str.lower().isin(["false", "0"])]
    return primary.reset_index(drop=True)


def _values_match(expected: object, actual: object) -> bool:
    return _clean(expected) == _clean(actual)


def sync_approved_salesforce_patches(
    *,
    apply: bool = False,
    db_path: Path = DUCKDB_PATH,
    raw_dir: Path = RAW_DIR,
    client: SalesforceClient | None = None,
    domains: set[str] | None = None,
    max_writes: int | None = None,
) -> dict:
    load_env()
    prepare_demo_warehouse(db_path)
    approved = approved_salesforce_patches(db_path)
    if domains is not None and not approved.empty:
        approved = approved[approved["canonical_domain"].astype(str).isin(domains)].reset_index(drop=True)
    summary = {
        "mode": "dry_run",
        "approved_patches": int(len(approved)),
        "written": 0,
        "matched": 0,
        "mismatched": 0,
        "skipped_reason": "",
    }
    if not apply:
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
    seeds = account_seed_rows(raw_dir).set_index("company_key")
    try:
        if not salesforce.writes_enabled:
            raise SalesforceWritesDisabledError("Salesforce writes are disabled.")
        salesforce.login()
        for row in approved.itertuples(index=False):
            if max_writes is not None and summary["written"] >= max_writes:
                summary["skipped_reason"] = "write cap reached"
                break
            company_key = str(row.object_id)
            field = SF_PATCH_FIELDS.get(str(row.field))
            if not field:
                append_sync_log(
                    system="salesforce",
                    object_name="Account",
                    record_id=company_key,
                    fields_changed={str(row.field): row.after_value},
                    result="skipped",
                    detail=f"unsupported field for {row.patch_id}",
                    db_path=db_path,
                )
                continue
            seed = seeds.loc[company_key] if company_key in seeds.index else None
            upsert_fields = {
                "Name": str(seed["account_name"]) if seed is not None else company_key,
                "Website": str(row.canonical_domain),
                "Company_Key__c": company_key,
                field: row.after_value if field != "Contract_Value__c" else float(row.after_value),
            }
            salesforce.upsert_account(company_key, upsert_fields)
            readback = salesforce.get_account_by_company_key(company_key) or {}
            matched = _values_match(row.after_value, readback.get(field))
            append_sync_log(
                system="salesforce",
                object_name="Account",
                record_id=str(readback.get("Id") or company_key),
                fields_changed={field: row.after_value},
                result="matched" if matched else "mismatch",
                detail=str(row.patch_id),
                db_path=db_path,
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1
    finally:
        if owns_client:
            salesforce.close()
    return summary
