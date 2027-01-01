from __future__ import annotations

import logging

import httpx
import pytest

from wardline.integrations.salesforce.client import SalesforceClient
from wardline.integrations.salesforce.errors import (
    SalesforceAuthError,
    SalesforceConfigError,
    SalesforceWritesDisabledError,
)

FAKE_PASSWORD = "sf-password-not-real"
FAKE_TOKEN = "sf-token-not-real"
LOGIN_XML = """<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:urn="urn:partner.soap.sforce.com">
  <soapenv:Body>
    <urn:loginResponse>
      <urn:result>
        <urn:sessionId>session-not-real</urn:sessionId>
        <urn:serverUrl>https://example.my.salesforce.com/services/Soap/u/59.0/00Dxx</urn:serverUrl>
      </urn:result>
    </urn:loginResponse>
  </soapenv:Body>
</soapenv:Envelope>
"""


def make_client(handler, **kwargs) -> SalesforceClient:
    return SalesforceClient(
        kwargs.pop("username", "sandbox@example.com"),
        kwargs.pop("password", FAKE_PASSWORD),
        kwargs.pop("security_token", FAKE_TOKEN),
        transport=httpx.MockTransport(handler),
        sleep=lambda _: None,
        **kwargs,
    )


def test_missing_credentials_fail_before_any_request() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no request should be sent without credentials")

    client = make_client(handler, username="", password="")
    with pytest.raises(SalesforceConfigError):
        client.login()
    client.close()


def test_writes_are_refused_by_default() -> None:
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("no write request may be sent while writes are disabled")

    client = make_client(handler)
    with pytest.raises(SalesforceWritesDisabledError):
        client.upsert_account("maple", {"Plan_Tier__c": "Growth"})
    with pytest.raises(SalesforceWritesDisabledError):
        client.upsert_task("inbound:abc", {"Subject": "P1: free_trial at Maple"})
    client.close()


def test_login_and_query_use_session_without_logging_secrets(caplog: pytest.LogCaptureFixture) -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/Soap/u/59.0"):
            return httpx.Response(200, text=LOGIN_XML)
        if request.url.path.endswith("/query"):
            return httpx.Response(
                200,
                json={"records": [{"Id": "001maple", "Company_Key__c": "maple", "Plan_Tier__c": "Growth"}]},
            )
        raise AssertionError(f"unexpected {request.method} {request.url}")

    caplog.set_level(logging.DEBUG)
    client = make_client(handler)
    found = client.get_account_by_company_key("maple")
    client.close()
    assert found["Id"] == "001maple"
    assert seen[0].headers["SOAPAction"] == "login"
    assert seen[1].headers["Authorization"] == "Bearer session-not-real"
    assert FAKE_PASSWORD not in caplog.text
    assert FAKE_TOKEN not in caplog.text
    assert "session-not-real" not in caplog.text


def test_login_fault_is_an_auth_error() -> None:
    fault = """<?xml version="1.0" encoding="UTF-8"?>
<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/">
  <soapenv:Body>
    <soapenv:Fault>
      <faultstring>INVALID_LOGIN</faultstring>
    </soapenv:Fault>
  </soapenv:Body>
</soapenv:Envelope>
"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=fault)

    client = make_client(handler)
    with pytest.raises(SalesforceAuthError):
        client.login()
    client.close()


def test_upsert_patches_external_id_then_reads_back() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/Soap/u/59.0"):
            return httpx.Response(200, text=LOGIN_XML)
        if request.method == "PATCH":
            return httpx.Response(204)
        if request.url.path.endswith("/query"):
            return httpx.Response(
                200,
                json={"records": [{"Id": "001maple", "Company_Key__c": "maple", "Plan_Tier__c": "Growth"}]},
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = make_client(handler, allow_writes=True)
    record = client.upsert_account("maple", {"Name": "Maple", "Company_Key__c": "maple", "Plan_Tier__c": "Growth"})
    client.close()
    assert record["Id"] == "001maple"
    assert any(item.startswith("PATCH ") and item.endswith("/sobjects/Account/Company_Key__c/maple") for item in methods)


def test_upsert_task_patches_external_id_then_reads_back() -> None:
    methods: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        methods.append(f"{request.method} {request.url.path}")
        if request.url.path.endswith("/Soap/u/59.0"):
            return httpx.Response(200, text=LOGIN_XML)
        if request.method == "PATCH":
            body = request.content.decode("utf-8")
            assert "Wardline_Signal_Key__c" not in body
            return httpx.Response(204)
        if request.url.path.endswith("/query"):
            return httpx.Response(
                200,
                json={
                    "records": [
                        {
                            "Id": "00Tmaple",
                            "Subject": "P1: free_trial at Maple",
                            "Wardline_Signal_Key__c": "inbound:abc",
                            "Status": "Not Started",
                        }
                    ]
                },
            )
        raise AssertionError(f"unexpected {request.method} {request.url.path}")

    client = make_client(handler, allow_writes=True)
    record = client.upsert_task(
        "inbound:abc",
        {"Subject": "P1: free_trial at Maple", "Wardline_Signal_Key__c": "inbound:abc", "Priority": "High"},
    )
    client.close()
    assert record["Id"] == "00Tmaple"
    assert any("Wardline_Signal_Key__c" in item for item in methods)
