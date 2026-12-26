"""Row filters: personal email, duplicates, customers, personas, ICP, owners."""

from __future__ import annotations

import hashlib

import pandas as pd

from pipelines.build1.constants import (
    BDR_OWNERS,
    FINTECH_INDUSTRIES,
    ICP_BUYER_TITLES,
    ICP_CLOUDS,
    ICP_EMPLOYEE_MAX,
    ICP_EMPLOYEE_MIN,
    NON_BUYER_PATTERNS,
    REASON_DUPLICATE_CONTACT,
    REASON_EXISTING_CUSTOMER,
    REASON_ICP_CLOUD,
    REASON_ICP_EMPLOYEES,
    REASON_ICP_INDUSTRY,
    REASON_ICP_TITLE,
    REASON_INVALID_EMAIL,
    REASON_LIKELY_BOUNCE,
    REASON_MISSING_EMAIL,
    REASON_NON_BUYER,
    REASON_OUTBOUND_READY,
    REASON_PERSONAL_EMAIL,
    REASON_ROLE_ACCOUNT,
    SAAS_INDUSTRIES,
)
from pipelines.build1.domains import canonicalize_domain, resolve_canonical_domain
from pipelines.build1.emails import is_personal_email, is_valid_email, mock_verify_email, normalize_email


def _blank(value: object) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    return str(value).strip() == ""


def normalize_title(title: object) -> str:
    if _blank(title):
        return ""
    return " ".join(str(title).strip().split())


def icp_buyer_title(title: object) -> str:
    key = normalize_title(title).lower()
    return ICP_BUYER_TITLES.get(key, "")


def is_non_buyer_persona(title: object) -> bool:
    key = normalize_title(title).lower()
    if not key:
        return False
    return any(pattern in key for pattern in NON_BUYER_PATTERNS)


def industry_family(industry: object) -> str:
    key = "" if _blank(industry) else str(industry).strip().lower()
    if key in SAAS_INDUSTRIES:
        return "SaaS"
    if key in FINTECH_INDUSTRIES:
        return "Fintech"
    return ""


def score_icp(row: dict) -> tuple[int, list[str]]:
    """Return ICP score 0-100 and any hard-fail reason codes."""
    fails: list[str] = []
    score = 0

    title = icp_buyer_title(row.get("title"))
    if title:
        score += 40
    else:
        fails.append(REASON_ICP_TITLE)

    employees = row.get("employee_count")
    try:
        employees_n = int(employees) if not _blank(employees) else None
    except (TypeError, ValueError):
        employees_n = None
    if employees_n is not None and ICP_EMPLOYEE_MIN <= employees_n <= ICP_EMPLOYEE_MAX:
        score += 20
    else:
        fails.append(REASON_ICP_EMPLOYEES)

    if industry_family(row.get("industry")):
        score += 20
    else:
        fails.append(REASON_ICP_INDUSTRY)

    cloud = "" if _blank(row.get("cloud_provider")) else str(row.get("cloud_provider")).strip().lower()
    if cloud in ICP_CLOUDS:
        score += 20
    else:
        fails.append(REASON_ICP_CLOUD)

    return score, fails


def customer_canonical_domains(salesforce_accounts: pd.DataFrame, alias_map: dict[str, str]) -> set[str]:
    customers = salesforce_accounts[
        salesforce_accounts["account_type"].astype(str).str.lower().eq("customer")
    ]
    domains = set()
    for domain in customers["domain"]:
        canonical = resolve_canonical_domain(domain, alias_map)
        if canonical:
            domains.add(canonical)
    return domains


def assign_bdr_owners(df: pd.DataFrame) -> pd.DataFrame:
    """Assign exactly one BDR owner per canonical account."""
    if df.empty:
        out = df.copy()
        out["bdr_owner"] = []
        return out

    owners: dict[str, str] = {}
    for domain, group in df.groupby("canonical_domain", sort=True):
        apollo_owners = [
            owner
            for owner in group["list_owner"].fillna("").astype(str)
            if owner in BDR_OWNERS
        ]
        if apollo_owners:
            counts = pd.Series(apollo_owners).value_counts()
            top = counts.max()
            candidates = sorted(counts[counts == top].index.tolist())
            digest = int(hashlib.md5(str(domain).encode("utf-8")).hexdigest(), 16)
            owners[domain] = candidates[digest % len(candidates)]
        else:
            digest = int(hashlib.md5(str(domain).encode("utf-8")).hexdigest(), 16)
            owners[domain] = BDR_OWNERS[digest % len(BDR_OWNERS)]

    out = df.copy()
    out["bdr_owner"] = out["canonical_domain"].map(owners)
    return out


def collision_count(df: pd.DataFrame) -> int:
    if df.empty or "canonical_domain" not in df.columns or "bdr_owner" not in df.columns:
        return 0
    nunique = df.groupby("canonical_domain")["bdr_owner"].nunique()
    return int((nunique > 1).sum())
