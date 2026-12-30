from __future__ import annotations

import logging

import httpx
import pytest

from wardline.integrations.hubspot.client import HubSpotClient
from wardline.integrations.hubspot.errors import (
    HubSpotAuthError,
    HubSpotConfigError,
    HubSpotRateLimitError,
    HubSpotWritesDisabledError,
)

FAKE_TOKEN = "pat-test-token-not-real"


def make_client(handler, sleeps: list[float] | None = None, **kwargs) -> HubSpotClient:
    record = sleeps.append if sleeps is not None else (lambda _: None)
    return HubSpotClient(
        kwargs.pop("token", FAKE_TOKEN),
        transport=httpx.MockTransport(handler),
        sleep=record,
        **kwargs,
    )


def test_missing_token_fails_before_any_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request should be sent without a token")

    with pytest.raises(HubSpotConfigError):
        make_client(handler, token="").find_company_by_domain("acmehealth.com")


def test_writes_are_refused_by_default() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no write request may be sent while writes are disabled")

    client = make_client(handler)
    with pytest.raises(HubSpotWritesDisabledError):
        client.create_company({"name": "Acme", "domain": "acmehealth.com"})
    with pytest.raises(HubSpotWritesDisabledError):
        client.update_contact("1", {"email": "a@acmehealth.com"})


def test_search_sends_auth_and_is_retryable() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if len(seen) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, json={"message": "limit"})
        return httpx.Response(200, json={"results": [{"id": "101", "properties": {"domain": "acmehealth.com"}}]})

    sleeps: list[float] = []
    found = make_client(handler, sleeps=sleeps).find_company_by_domain("acmehealth.com")
    assert found["id"] == "101"
    assert seen[0].headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
    assert seen[0].url.path.endswith("/companies/search")
    assert sleeps == [0.0]


def test_upsert_updates_existing_company_instead_of_creating() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(request.method)
        if request.url.path.endswith("/search"):
            return httpx.Response(200, json={"results": [{"id": "55", "properties": {"domain": "acmehealth.com"}}]})
        if request.method == "PATCH":
            return httpx.Response(200, json={"id": "55", "properties": {"domain": "acmehealth.com"}})
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    record, action = make_client(handler, allow_writes=True).upsert_company(
        "acmehealth.com", {"name": "Acme Health", "domain": "acmehealth.com"}
    )
    assert action == "updated"
    assert record["id"] == "55"
    assert methods == ["POST", "PATCH"]


def test_token_never_appears_in_logs(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Authentication credentials not found."})

    caplog.set_level(logging.DEBUG)
    with pytest.raises(HubSpotAuthError):
        make_client(handler).find_contact_by_email("drew.brooks@aeroledger.com")
    assert FAKE_TOKEN not in caplog.text


def test_rate_limit_error_keeps_retry_after() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "10"}, json={"message": "limit"})

    with pytest.raises(HubSpotRateLimitError) as exc_info:
        make_client(handler, max_attempts=1).find_company_by_domain("acmehealth.com")
    assert exc_info.value.retry_after == "10"
