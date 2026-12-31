"""Load Build 1 HubSpot-ready contacts and companies, and apply approved HubSpot patches."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from wardline.config import DUCKDB_PATH, PROCESSED_DIR
from wardline.demo import patch_plan, prepare_demo_warehouse
from wardline.env import env_flag, env_value, load_env
from wardline.integrations.hubspot.client import HubSpotClient
from wardline.integrations.hubspot.errors import HubSpotError, HubSpotWritesDisabledError
from wardline.sync_log import append_sync_log

COMPANY_PROPERTIES = ["name", "domain", "wardline_industry", "numberofemployees"]
LIFECYCLE_MAP = {
    "lead": "lead",
    "mql": "marketingqualifiedlead",
    "sql": "salesqualifiedlead",
    "opportunity": "opportunity",
    "customer": "customer",
}
CONTACT_PROPERTIES = [
    "email",
    "firstname",
    "lastname",
    "jobtitle",
    "company",
    "cloud_provider",
    "tech_team_size",
    "bdr_owner",
    "icp_score",
    "email_verification",
    "wardline_lead_status",
]


def _text(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def company_payload(row: pd.Series) -> dict[str, str]:
    payload = {
        "name": _text(row["Company Name"]),
        "domain": _text(row["Company Domain Name"]),
        "wardline_industry": _text(row["Industry"]),
        "numberofemployees": _text(row["Number of Employees"]),
    }
    return {key: value for key, value in payload.items() if value}


def contact_payload(row: pd.Series) -> dict[str, str]:
    payload = {
        "email": _text(row["Email"]).lower(),
        "firstname": _text(row["First Name"]),
        "lastname": _text(row["Last Name"]),
        "jobtitle": _text(row["Job Title"]),
        "company": _text(row["Company Name"]),
        "cloud_provider": _text(row["Cloud Provider"]),
        "tech_team_size": _text(row["Tech Team Size"]),
        "bdr_owner": _text(row["BDR Owner"]),
        "icp_score": _text(row["ICP Score"]),
        "email_verification": _text(row["Email Verification"]),
        "wardline_lead_status": _text(row["Lead Status"]),
    }
    return {key: value for key, value in payload.items() if value}


def load_hubspot_export(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    path = processed_dir / "hubspot_outbound_buyers.csv"
    if not path.exists():
        raise FileNotFoundError(f"Build 1 HubSpot export not found at {path}")
    return pd.read_csv(path)


def _under_write_cap(written: int, max_writes: int | None) -> bool:
    return max_writes is None or written < max_writes


def planned_hubspot_upserts(export: pd.DataFrame) -> dict:
    companies = (
        export.drop_duplicates("Company Domain Name")
        .sort_values("Company Domain Name")
        .reset_index(drop=True)
    )
    return {
        "companies": [company_payload(row) for _, row in companies.iterrows()],
        "contacts": [contact_payload(row) for _, row in export.iterrows()],
    }


def _match_readback(expected: dict[str, str], record: dict) -> bool:
    props = record.get("properties") or {}
    for key, value in expected.items():
        actual = "" if props.get(key) is None else str(props.get(key))
        if actual != str(value):
            return False
    return True


def sync_build1_to_hubspot(
    *,
    apply: bool = False,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path = DUCKDB_PATH,
    client: HubSpotClient | None = None,
    domains: set[str] | None = None,
    max_writes: int | None = None,
) -> dict:
    load_env()
    prepare_demo_warehouse(db_path)
    export = load_hubspot_export(processed_dir)
    if domains is not None:
        export = export[export["Company Domain Name"].astype(str).isin(domains)].reset_index(drop=True)
    plan = planned_hubspot_upserts(export)
    summary = {
        "mode": "dry_run",
        "companies": len(plan["companies"]),
        "contacts": len(plan["contacts"]),
        "written": 0,
        "matched": 0,
        "mismatched": 0,
        "skipped_reason": "",
    }
    if not apply:
        summary["skipped_reason"] = "dry-run default. Pass --apply to write."
        return summary

    token = env_value("HUBSPOT_ACCESS_TOKEN")
    if client is None and not token:
        summary["skipped_reason"] = "HUBSPOT_ACCESS_TOKEN is not set. Staying offline."
        return summary
    if client is None and not env_flag("HUBSPOT_ALLOW_WRITES"):
        summary["skipped_reason"] = "HUBSPOT_ALLOW_WRITES is not true. Writes stay gated."
        return summary

    owns_client = client is None
    hubspot = client or HubSpotClient(
        token,
        allow_writes=True,
        base_url=env_value("HUBSPOT_BASE_URL") or "https://api.hubapi.com",
        api_version=env_value("HUBSPOT_API_VERSION") or "2026-09",
    )
    summary["mode"] = "apply"
    company_ids: dict[str, str] = {}
    try:
        if not hubspot.writes_enabled:
            raise HubSpotWritesDisabledError("HubSpot writes are disabled.")
        for payload in plan["companies"]:
            if not _under_write_cap(summary["written"], max_writes):
                summary["skipped_reason"] = "write cap reached"
                break
            domain = payload["domain"]
            record, action = hubspot.upsert_company(domain, payload)
            company_ids[domain] = str(record["id"])
            readback = hubspot.get_company(str(record["id"]), COMPANY_PROPERTIES)
            matched = _match_readback(payload, readback)
            append_sync_log(
                system="hubspot",
                object_name="company",
                record_id=str(record["id"]),
                fields_changed=payload,
                result="matched" if matched else "mismatch",
                detail=action,
                db_path=db_path,
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1

        for payload in plan["contacts"]:
            if not _under_write_cap(summary["written"], max_writes):
                summary["skipped_reason"] = "write cap reached"
                break
            email = payload["email"]
            record, action = hubspot.upsert_contact(email, payload)
            domain = ""
            match = export[export["Email"].astype(str).str.lower() == email]
            if not match.empty:
                domain = _text(match.iloc[0]["Company Domain Name"])
            if domain and domain in company_ids:
                hubspot.associate_contact_to_company(str(record["id"]), company_ids[domain])
            readback = hubspot.get_contact(str(record["id"]), CONTACT_PROPERTIES)
            matched = _match_readback(payload, readback)
            append_sync_log(
                system="hubspot",
                object_name="contact",
                record_id=str(record["id"]),
                fields_changed=payload,
                result="matched" if matched else "mismatch",
                detail=action,
                db_path=db_path,
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1
    except HubSpotError:
        raise
    finally:
        if owns_client:
            hubspot.close()
    return summary


def approved_hubspot_patches(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    patches = patch_plan(db_path)
    if patches.empty:
        return patches
    approved = patches[
        (patches["target_system"] == "hubspot") & (patches["latest_decision"] == "approved")
    ]
    return approved.reset_index(drop=True)


HS_PATCH_FIELDS = {
    "lifecycle_stage": "lifecyclestage",
    "domain": "domain",
}


def sync_approved_hubspot_patches(
    *,
    apply: bool = False,
    db_path: Path = DUCKDB_PATH,
    client: HubSpotClient | None = None,
    domains: set[str] | None = None,
    max_writes: int | None = None,
) -> dict:
    load_env()
    prepare_demo_warehouse(db_path)
    approved = approved_hubspot_patches(db_path)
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
    token = env_value("HUBSPOT_ACCESS_TOKEN")
    if client is None and not token:
        summary["skipped_reason"] = "HUBSPOT_ACCESS_TOKEN is not set. Staying offline."
        return summary
    if client is None and not env_flag("HUBSPOT_ALLOW_WRITES"):
        summary["skipped_reason"] = "HUBSPOT_ALLOW_WRITES is not true. Writes stay gated."
        return summary

    owns_client = client is None
    hubspot = client or HubSpotClient(token, allow_writes=True)
    summary["mode"] = "apply"
    try:
        for row in approved.itertuples(index=False):
            if not _under_write_cap(summary["written"], max_writes):
                summary["skipped_reason"] = "write cap reached"
                break
            field = HS_PATCH_FIELDS.get(str(row.field), str(row.field))
            value = str(row.after_value)
            if field == "lifecyclestage":
                value = LIFECYCLE_MAP.get(value.lower(), value)
            company = hubspot.find_company_by_domain(str(row.canonical_domain))
            if not company:
                append_sync_log(
                    system="hubspot",
                    object_name="company",
                    record_id=str(row.object_id),
                    fields_changed={field: value},
                    result="missing",
                    detail=str(row.patch_id),
                    db_path=db_path,
                )
                continue
            hubspot.update_company(str(company["id"]), {field: value})
            readback = hubspot.get_company(str(company["id"]), [field])
            matched = _match_readback({field: value}, readback)
            append_sync_log(
                system="hubspot",
                object_name="company",
                record_id=str(company["id"]),
                fields_changed={field: value},
                result="matched" if matched else "mismatch",
                detail=str(row.patch_id),
                db_path=db_path,
            )
            summary["written"] += 1
            summary["matched" if matched else "mismatched"] += 1
    finally:
        if owns_client:
            hubspot.close()
    return summary
