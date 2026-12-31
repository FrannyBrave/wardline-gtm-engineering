from __future__ import annotations

import httpx
import pandas as pd
import pytest

from pipelines.build1.enrich import EnrichmentRun, configured_providers, waterfall_enrich_frame, waterfall_enrich_row
from wardline.integrations.apollo.client import ApolloClient, ApolloError


SECRET = "test-apollo-key-do-not-log"


def _match_transport(calls: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        assert SECRET not in str(request.url)
        assert request.headers["X-Api-Key"] == SECRET
        return httpx.Response(
            200,
            json={
                "person": {
                    "title": "CISO",
                    "organization": {"industry": "Fintech", "estimated_num_employees": 180},
                }
            },
        )

    return httpx.MockTransport(handler)


def test_empty_key_keeps_mock_waterfall_and_makes_no_http_call(monkeypatch) -> None:
    def fail_client(*args, **kwargs):
        raise AssertionError("HTTP client should not start when APOLLO_API_KEY is empty")

    monkeypatch.setattr("wardline.integrations.apollo.client.httpx.Client", fail_client)
    run = EnrichmentRun(api_key="", call_limit=25, clock=lambda: "2026-12-22T00:00:00+00:00")
    payload = run.lookup("apollo", "unknownco.com", "blair@unknownco.com", {})
    assert run.apollo_calls == 0
    assert payload == run.lookup("apollo", "unknownco.com", "blair@unknownco.com", {})
    run.close()


def test_live_apollo_fills_blank_title_and_logs_the_call() -> None:
    calls: list[httpx.Request] = []
    client = ApolloClient(SECRET, transport=_match_transport(calls))
    run = EnrichmentRun(
        api_key=SECRET,
        call_limit=25,
        client=client,
        clock=lambda: "2026-12-22T00:00:00+00:00",
    )
    row = {
        "email": "blair@unknownco.com",
        "canonical_domain": "unknownco.com",
        "title": "",
        "cloud_provider": "",
        "tech_team_size": None,
        "industry": "",
        "employee_count": None,
    }
    enriched = waterfall_enrich_row(row, truth={}, enrichment_run=run)
    run.close()
    client.close()

    assert len(calls) == 1
    assert enriched["title"] == "CISO"
    assert enriched["title_source"] == "apollo"
    assert enriched["industry"] == "Fintech"
    title_rows = [item for item in run.log if item["field"] == "title"]
    assert title_rows
    assert title_rows[0]["provider"] == "apollo"
    assert title_rows[0]["filled_at"] == "2026-12-22T00:00:00+00:00"
    assert title_rows[0]["apollo_calls"] == 1
    assert SECRET not in str(run.log)


def test_apollo_call_cap_falls_back_to_mock() -> None:
    calls: list[httpx.Request] = []
    client = ApolloClient(SECRET, transport=_match_transport(calls))
    run = EnrichmentRun(api_key=SECRET, call_limit=1, client=client, clock=lambda: "2026-12-22T00:00:00+00:00")
    frame = pd.DataFrame(
        [
            {
                "email": "one@unknownco.com",
                "canonical_domain": "unknownco.com",
                "title": "",
                "cloud_provider": "",
                "tech_team_size": None,
                "industry": "",
                "employee_count": None,
            },
            {
                "email": "two@unknownco.com",
                "canonical_domain": "unknownco.com",
                "title": "",
                "cloud_provider": "",
                "tech_team_size": None,
                "industry": "",
                "employee_count": None,
            },
        ]
    )
    enriched = waterfall_enrich_frame(frame, truth={}, providers=("apollo", "clearbit", "zoominfo"), enrichment_run=run)
    run.close()
    client.close()

    assert len(calls) == 1
    assert run.apollo_calls == 1
    assert list(enriched["title_source"]) == ["apollo", "apollo"]
    assert SECRET not in str(run.log)


def test_live_apollo_is_skipped_when_salesforce_already_filled_fields() -> None:
    calls: list[httpx.Request] = []
    client = ApolloClient(SECRET, transport=_match_transport(calls))
    run = EnrichmentRun(api_key=SECRET, call_limit=25, client=client)
    truth = {
        "acmehealth.com": {
            "cloud_provider": "AWS",
            "tech_team_size": 22,
            "industry": "Healthcare SaaS",
            "employee_count": 271,
            "account_name": "Acme Health",
        }
    }
    row = {
        "email": "alex@acmehealth.com",
        "canonical_domain": "acmehealth.com",
        "title": "CISO",
        "cloud_provider": "",
        "tech_team_size": None,
        "industry": "",
        "employee_count": None,
    }
    waterfall_enrich_row(row, truth, enrichment_run=run)
    run.close()
    client.close()
    assert calls == []
    assert run.apollo_calls == 0


def test_waterfall_order_comes_from_env(monkeypatch) -> None:
    monkeypatch.setenv("WATERFALL_PROVIDERS", "zoominfo,clearbit,apollo")
    assert configured_providers() == ("zoominfo", "clearbit", "apollo")

    def fake_lookup(provider: str, domain: str, email: str, truth_map: dict) -> dict:
        if provider == "zoominfo":
            return {"title": "VP of Security", "tech_team_size": 22, "cloud_provider": "GCP", "industry": "SaaS"}
        if provider == "clearbit":
            return {"title": "CISO", "cloud_provider": "AWS", "industry": "Healthcare SaaS"}
        if provider == "apollo":
            return {"title": "Head of Cloud Infrastructure"}
        return {}

    row = {
        "email": "blair@unknownco.com",
        "canonical_domain": "unknownco.com",
        "title": "",
        "cloud_provider": "",
        "tech_team_size": None,
        "industry": "",
        "employee_count": 400,
    }
    enriched = waterfall_enrich_row(row, truth={}, providers=configured_providers(), provider_lookup=fake_lookup)
    assert enriched["title"] == "VP of Security"
    assert enriched["title_source"] == "zoominfo"


def test_apollo_errors_do_not_include_the_key() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "nope"})

    client = ApolloClient(SECRET, transport=httpx.MockTransport(handler))
    with pytest.raises(ApolloError) as caught:
        client.match_person("blair@unknownco.com", "unknownco.com")
    client.close()
    assert SECRET not in str(caught.value)
    assert "401" in str(caught.value)
