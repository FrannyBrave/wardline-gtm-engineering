"""Resolve signals onto canonical accounts and commercial status."""

from __future__ import annotations

import re

import pandas as pd

from pipelines.build1.domains import (
    build_alias_map,
    canonicalize_domain,
    resolve_canonical_domain,
)
from pipelines.build2.constants import (
    FINTECH_INDUSTRIES,
    ICP_CLOUDS,
    SAAS_INDUSTRIES,
)

_NAME_RE = re.compile(r"[^a-z0-9]+")


def normalize_name(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return _NAME_RE.sub("", str(value).strip().lower())


def load_alias_map(salesforce_accounts: pd.DataFrame, alias_csv: pd.DataFrame | None = None) -> dict[str, str]:
    alias_map = build_alias_map(salesforce_accounts)
    if alias_csv is not None and not alias_csv.empty:
        for row in alias_csv.itertuples(index=False):
            alias = canonicalize_domain(getattr(row, "alias_domain", ""))
            canonical = canonicalize_domain(getattr(row, "canonical_domain", ""))
            if alias and canonical:
                alias_map[alias] = canonical
    return alias_map


def build_name_index(salesforce_accounts: pd.DataFrame, alias_map: dict[str, str]) -> dict[str, str]:
    index: dict[str, str] = {}
    for row in salesforce_accounts.itertuples(index=False):
        domain = resolve_canonical_domain(getattr(row, "domain", ""), alias_map)
        name = normalize_name(getattr(row, "account_name", ""))
        if name and domain:
            index.setdefault(name, domain)
    return index


def build_account_directory(
    salesforce_accounts: pd.DataFrame,
    opportunities: pd.DataFrame,
    billing: pd.DataFrame,
    buyers: pd.DataFrame,
    alias_map: dict[str, str],
) -> dict[str, dict]:
    directory: dict[str, dict] = {}
    for row in salesforce_accounts.itertuples(index=False):
        canonical = resolve_canonical_domain(getattr(row, "domain", ""), alias_map)
        if not canonical:
            continue
        is_dup = str(getattr(row, "is_duplicate_record", False)).lower() in {"true", "1"}
        current = directory.setdefault(
            canonical,
            {
                "canonical_domain": canonical,
                "canonical_account_name": "",
                "account_status": "net_new_prospect",
                "account_type": "",
                "plan_tier": "",
                "industry": "",
                "cloud_provider": "",
                "employee_count": None,
                "owner_ae": "",
                "csm": "",
                "bdr_owner": "",
                "open_opportunity": False,
                "icp_tier": "unknown",
            },
        )
        if not is_dup or not current["canonical_account_name"]:
            current["canonical_account_name"] = str(getattr(row, "account_name", "") or current["canonical_account_name"])
            current["account_type"] = str(getattr(row, "account_type", "") or current["account_type"])
            current["owner_ae"] = str(getattr(row, "owner_ae", "") or current["owner_ae"])
            current["csm"] = str(getattr(row, "csm", "") or current["csm"])
            current["plan_tier"] = str(getattr(row, "plan_tier", "") or current["plan_tier"])
        industry = getattr(row, "industry", "")
        if pd.notna(industry) and str(industry).strip() and not current["industry"]:
            current["industry"] = str(industry).strip()
        cloud = getattr(row, "cloud_provider", "")
        if pd.notna(cloud) and str(cloud).strip() and not current["cloud_provider"]:
            current["cloud_provider"] = str(cloud).strip()
        employees = getattr(row, "employee_count", None)
        if pd.notna(employees) and current["employee_count"] is None:
            current["employee_count"] = int(employees)

    billing_domains = set()
    for row in billing.itertuples(index=False):
        billing_domains.add(resolve_canonical_domain(getattr(row, "domain", ""), alias_map))

    open_opp_domains = set()
    for row in opportunities.itertuples(index=False):
        stage = str(getattr(row, "stage", "") or "")
        if stage and stage != "Closed Lost":
            open_opp_domains.add(resolve_canonical_domain(getattr(row, "domain", ""), alias_map))

    bdr_by_domain = {}
    cloud_by_domain = {}
    if buyers is not None and not buyers.empty:
        for row in buyers.itertuples(index=False):
            domain = canonicalize_domain(getattr(row, "canonical_domain", ""))
            owner = str(getattr(row, "bdr_owner", "") or "")
            if domain and owner:
                bdr_by_domain.setdefault(domain, owner)
            cloud = str(getattr(row, "cloud_provider", "") or "")
            if domain and cloud:
                cloud_by_domain.setdefault(domain, cloud)

    for domain, account in directory.items():
        is_customer = account["account_type"].lower() == "customer" or domain in billing_domains
        if is_customer:
            account["account_status"] = "paying_customer"
        elif domain in open_opp_domains:
            account["account_status"] = "open_opportunity"
            account["open_opportunity"] = True
        else:
            account["account_status"] = "net_new_prospect"
        if domain in bdr_by_domain:
            account["bdr_owner"] = bdr_by_domain[domain]
        if not account["cloud_provider"] and domain in cloud_by_domain:
            account["cloud_provider"] = cloud_by_domain[domain]
        account["icp_tier"] = score_icp_tier(account)
    return directory


def score_icp_tier(account: dict) -> str:
    industry = str(account.get("industry") or "").strip().lower()
    cloud = str(account.get("cloud_provider") or "").strip().lower()
    employees = account.get("employee_count")
    industry_ok = industry in SAAS_INDUSTRIES or industry in FINTECH_INDUSTRIES
    cloud_ok = cloud in ICP_CLOUDS or cloud == ""
    try:
        employees_n = int(employees) if employees is not None and str(employees) != "" else None
    except (TypeError, ValueError):
        employees_n = None
    size_ok = employees_n is not None and 200 <= employees_n <= 2000
    if industry_ok and size_ok and (cloud in ICP_CLOUDS or cloud == ""):
        return "ICP"
    if industry_ok and size_ok:
        return "ICP"
    if industry_ok or size_ok:
        return "near_ICP"
    return "non_ICP"


def resolve_domain(
    raw_domain: object,
    company_name: object,
    alias_map: dict[str, str],
    name_index: dict[str, str],
) -> str:
    domain = resolve_canonical_domain(raw_domain, alias_map)
    if domain:
        return domain
    return name_index.get(normalize_name(company_name), "")
