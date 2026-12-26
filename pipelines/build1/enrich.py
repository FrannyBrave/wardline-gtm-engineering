"""Mock Apollo -> Clearbit -> ZoomInfo waterfall enrichment."""

from __future__ import annotations

import hashlib
from typing import Any

import pandas as pd

from pipelines.build1.constants import WATERFALL_PROVIDERS
from pipelines.build1.domains import canonicalize_domain

ENRICHABLE_FIELDS = ("title", "cloud_provider", "tech_team_size", "industry")
CLOUDS = ("AWS", "GCP", "Azure")
FALLBACK_TITLES = ("CISO", "VP of Security", "Head of Cloud Infrastructure")
FALLBACK_INDUSTRIES = ("SaaS", "Fintech", "Healthcare SaaS", "Payments")


def _blank(value: Any) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    return str(value).strip() == ""


def _stable_int(key: str) -> int:
    return int(hashlib.md5(key.encode("utf-8")).hexdigest(), 16)


def build_salesforce_truth(salesforce_accounts: pd.DataFrame, alias_map: dict[str, str]) -> dict[str, dict]:
    """Best-known firmographics from Salesforce, keyed by canonical domain."""
    from pipelines.build1.domains import resolve_canonical_domain

    truth: dict[str, dict] = {}
    for row in salesforce_accounts.itertuples(index=False):
        domain = resolve_canonical_domain(getattr(row, "domain", ""), alias_map)
        if not domain:
            continue
        current = truth.setdefault(
            domain,
            {
                "cloud_provider": "",
                "tech_team_size": None,
                "industry": "",
                "employee_count": None,
                "account_name": "",
            },
        )
        cloud = "" if _blank(getattr(row, "cloud_provider", "")) else str(row.cloud_provider).strip()
        industry = "" if _blank(getattr(row, "industry", "")) else str(row.industry).strip()
        tech = None if _blank(getattr(row, "tech_team_size", None)) else int(float(row.tech_team_size))
        employees = None if _blank(getattr(row, "employee_count", None)) else int(float(row.employee_count))
        if cloud and not current["cloud_provider"]:
            current["cloud_provider"] = cloud
        if industry and not current["industry"]:
            current["industry"] = industry
        if tech is not None and current["tech_team_size"] is None:
            current["tech_team_size"] = tech
        if employees is not None and current["employee_count"] is None:
            current["employee_count"] = employees
        is_dup = str(getattr(row, "is_duplicate_record", False)).lower() in {"true", "1"}
        if not is_dup and not current["account_name"]:
            current["account_name"] = str(getattr(row, "account_name", "") or "")
    return truth


def mock_provider_lookup(provider: str, domain: str, email: str, truth: dict[str, dict]) -> dict[str, Any]:
    """Return a sparse provider payload so later providers actually fill gaps."""
    firm = truth.get(domain, {})
    seed = _stable_int(f"{provider}:{domain}:{email}")
    payload: dict[str, Any] = {}

    if provider == "apollo":
        # Apollo is strongest on titles, weak on cloud.
        if seed % 3 != 0:
            payload["title"] = FALLBACK_TITLES[seed % len(FALLBACK_TITLES)]
        if firm.get("industry") and seed % 2 == 0:
            payload["industry"] = firm["industry"]
        return payload

    if provider == "clearbit":
        if firm.get("cloud_provider"):
            payload["cloud_provider"] = firm["cloud_provider"]
        elif seed % 4 != 0:
            payload["cloud_provider"] = CLOUDS[seed % len(CLOUDS)]
        if firm.get("industry"):
            payload["industry"] = firm["industry"]
        elif seed % 5 != 0:
            payload["industry"] = FALLBACK_INDUSTRIES[seed % len(FALLBACK_INDUSTRIES)]
        if seed % 4 == 0:
            payload["title"] = FALLBACK_TITLES[seed % len(FALLBACK_TITLES)]
        return payload

    # ZoomInfo fills remaining firmographics, including tech team size.
    if firm.get("tech_team_size") is not None:
        payload["tech_team_size"] = firm["tech_team_size"]
    else:
        payload["tech_team_size"] = 8 + (seed % 40)
    if firm.get("cloud_provider"):
        payload["cloud_provider"] = firm["cloud_provider"]
    else:
        payload["cloud_provider"] = CLOUDS[seed % len(CLOUDS)]
    if firm.get("industry"):
        payload["industry"] = firm["industry"]
    else:
        payload["industry"] = FALLBACK_INDUSTRIES[seed % len(FALLBACK_INDUSTRIES)]
    if firm.get("employee_count") is not None:
        payload["employee_count"] = firm["employee_count"]
    payload["title"] = FALLBACK_TITLES[seed % len(FALLBACK_TITLES)]
    return payload


def waterfall_enrich_row(
    row: dict[str, Any],
    truth: dict[str, dict],
    providers: tuple[str, ...] = WATERFALL_PROVIDERS,
    provider_lookup=mock_provider_lookup,
) -> dict[str, Any]:
    """Fill missing fields in provider order and record who supplied each value."""
    enriched = dict(row)
    domain = canonicalize_domain(enriched.get("canonical_domain") or enriched.get("raw_domain"))
    email = str(enriched.get("email") or "")

    for field in ENRICHABLE_FIELDS:
        source_key = f"{field}_source"
        if not _blank(enriched.get(field)):
            enriched[source_key] = enriched.get(source_key) or "source"
        else:
            enriched[field] = "" if field != "tech_team_size" else None
            enriched[source_key] = ""

    firm = truth.get(domain, {})
    for field in ("cloud_provider", "tech_team_size", "industry"):
        if _blank(enriched.get(field)) and not _blank(firm.get(field)):
            enriched[field] = firm[field]
            enriched[f"{field}_source"] = "salesforce"

    if _blank(enriched.get("employee_count")):
        if firm.get("employee_count") is not None:
            enriched["employee_count"] = firm["employee_count"]
            enriched["employee_count_source"] = "salesforce"
        else:
            enriched["employee_count_source"] = ""
    else:
        enriched["employee_count_source"] = enriched.get("employee_count_source") or "source"

    for provider in providers:
        payload = provider_lookup(provider, domain, email, truth)
        for field in ENRICHABLE_FIELDS:
            if _blank(enriched.get(field)) and not _blank(payload.get(field)):
                enriched[field] = payload[field]
                enriched[f"{field}_source"] = provider
        if _blank(enriched.get("employee_count")) and not _blank(payload.get("employee_count")):
            enriched["employee_count"] = payload["employee_count"]
            enriched["employee_count_source"] = provider

    return enriched


def waterfall_enrich_frame(
    df: pd.DataFrame,
    truth: dict[str, dict],
    providers: tuple[str, ...] = WATERFALL_PROVIDERS,
    provider_lookup=mock_provider_lookup,
) -> pd.DataFrame:
    records = [
        waterfall_enrich_row(row, truth, providers=providers, provider_lookup=provider_lookup)
        for row in df.to_dict(orient="records")
    ]
    return pd.DataFrame(records)
