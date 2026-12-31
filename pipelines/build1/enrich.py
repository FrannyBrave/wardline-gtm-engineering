"""Waterfall enrichment. Live Apollo runs only when APOLLO_API_KEY is set."""

from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any

import pandas as pd

from pipelines.build1.constants import WATERFALL_PROVIDERS
from pipelines.build1.domains import canonicalize_domain
from wardline.env import env_value, load_env
from wardline.integrations.apollo.client import ApolloClient, ApolloError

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


def configured_providers() -> tuple[str, ...]:
    load_env()
    raw = env_value("WATERFALL_PROVIDERS")
    if not raw:
        return WATERFALL_PROVIDERS
    providers = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    unknown = [name for name in providers if name not in WATERFALL_PROVIDERS]
    if not providers or unknown:
        raise ValueError("WATERFALL_PROVIDERS must be a comma-separated list of apollo, clearbit, and zoominfo.")
    return providers


def apollo_call_limit() -> int:
    load_env()
    raw = env_value("APOLLO_MAX_CALLS_PER_RUN")
    if not raw:
        return 25
    try:
        limit = int(raw)
    except ValueError as exc:
        raise ValueError("APOLLO_MAX_CALLS_PER_RUN must be an integer.") from exc
    if limit < 0:
        raise ValueError("APOLLO_MAX_CALLS_PER_RUN must be 0 or more.")
    return limit


class EnrichmentRun:
    """Track provider lookups, the Apollo call cap, and the per-field log."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        call_limit: int | None = None,
        client: ApolloClient | None = None,
        clock=None,
    ) -> None:
        load_env()
        self.api_key = env_value("APOLLO_API_KEY") if api_key is None else api_key
        self.call_limit = apollo_call_limit() if call_limit is None else call_limit
        self.client = client
        self.clock = clock or (lambda: datetime.now(timezone.utc).replace(microsecond=0).isoformat())
        self.apollo_calls = 0
        self.log: list[dict[str, Any]] = []
        self._owns_client = False
        if self.client is None and self.api_key:
            self.client = ApolloClient(self.api_key)
            self._owns_client = True

    def close(self) -> None:
        if self._owns_client and self.client is not None:
            self.client.close()

    def lookup(
        self,
        provider: str,
        domain: str,
        email: str,
        truth: dict[str, dict],
        needs_live: bool = True,
    ) -> dict[str, Any]:
        mock = mock_provider_lookup(provider, domain, email, truth)
        if (
            provider != "apollo"
            or not needs_live
            or self.client is None
            or self.apollo_calls >= self.call_limit
        ):
            return mock
        self.apollo_calls += 1
        try:
            live = self.client.match_person(email, domain)
        except ApolloError:
            live = {}
        if not live:
            return mock
        merged = dict(mock)
        merged.update(live)
        return merged

    def record(self, row: dict[str, Any], field: str, provider: str) -> None:
        self.log.append(
            {
                "email": row.get("email", ""),
                "canonical_domain": row.get("canonical_domain", ""),
                "field": field,
                "provider": provider,
                "filled_at": self.clock(),
                "apollo_calls": self.apollo_calls,
            }
        )


def waterfall_enrich_row(
    row: dict[str, Any],
    truth: dict[str, dict],
    providers: tuple[str, ...] = WATERFALL_PROVIDERS,
    provider_lookup=mock_provider_lookup,
    enrichment_run: EnrichmentRun | None = None,
) -> dict[str, Any]:
    """Fill missing fields in provider order and record who supplied each value."""
    enriched = dict(row)
    domain = canonicalize_domain(enriched.get("canonical_domain") or enriched.get("raw_domain"))
    email = str(enriched.get("email") or "")

    def lookup(provider: str, domain_name: str, email_value: str, truth_map: dict[str, dict]) -> dict[str, Any]:
        if enrichment_run is not None:
            needs_live = any(
                _blank(enriched.get(field)) for field in (*ENRICHABLE_FIELDS, "employee_count")
            )
            return enrichment_run.lookup(
                provider,
                domain_name,
                email_value,
                truth_map,
                needs_live=needs_live,
            )
        return provider_lookup(provider, domain_name, email_value, truth_map)

    def note(field: str, provider: str) -> None:
        if enrichment_run is not None and provider:
            enrichment_run.record(enriched, field, provider)

    for field in ENRICHABLE_FIELDS:
        source_key = f"{field}_source"
        if not _blank(enriched.get(field)):
            enriched[source_key] = enriched.get(source_key) or "source"
            note(field, str(enriched[source_key]))
        else:
            enriched[field] = "" if field != "tech_team_size" else None
            enriched[source_key] = ""

    firm = truth.get(domain, {})
    for field in ("cloud_provider", "tech_team_size", "industry"):
        if _blank(enriched.get(field)) and not _blank(firm.get(field)):
            enriched[field] = firm[field]
            enriched[f"{field}_source"] = "salesforce"
            note(field, "salesforce")

    if _blank(enriched.get("employee_count")):
        if firm.get("employee_count") is not None:
            enriched["employee_count"] = firm["employee_count"]
            enriched["employee_count_source"] = "salesforce"
            note("employee_count", "salesforce")
        else:
            enriched["employee_count_source"] = ""
    else:
        enriched["employee_count_source"] = enriched.get("employee_count_source") or "source"
        note("employee_count", str(enriched["employee_count_source"]))

    for provider in providers:
        payload = lookup(provider, domain, email, truth)
        for field in ENRICHABLE_FIELDS:
            if _blank(enriched.get(field)) and not _blank(payload.get(field)):
                enriched[field] = payload[field]
                enriched[f"{field}_source"] = provider
                note(field, provider)
        if _blank(enriched.get("employee_count")) and not _blank(payload.get("employee_count")):
            enriched["employee_count"] = payload["employee_count"]
            enriched["employee_count_source"] = provider
            note("employee_count", provider)

    return enriched


def waterfall_enrich_frame(
    df: pd.DataFrame,
    truth: dict[str, dict],
    providers: tuple[str, ...] | None = None,
    provider_lookup=mock_provider_lookup,
    enrichment_run: EnrichmentRun | None = None,
) -> pd.DataFrame:
    order = configured_providers() if providers is None else providers
    records = [
        waterfall_enrich_row(
            row,
            truth,
            providers=order,
            provider_lookup=provider_lookup,
            enrichment_run=enrichment_run,
        )
        for row in df.to_dict(orient="records")
    ]
    return pd.DataFrame(records)
