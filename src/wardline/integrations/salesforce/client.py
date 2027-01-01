"""Salesforce REST client for Developer Edition sandbox writes.

Login uses the SOAP partner login so a connected app is optional.
Writes stay gated by SALESFORCE_ALLOW_WRITES. Tokens and passwords are never logged.
"""

from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from typing import Any
from urllib.parse import quote
from xml.sax.saxutils import escape

import httpx

from wardline.integrations.salesforce.errors import (
    SalesforceAuthError,
    SalesforceConfigError,
    SalesforceError,
    SalesforceNotFoundError,
    SalesforceWritesDisabledError,
)

logger = logging.getLogger(__name__)

IDEMPOTENT_METHODS = {"GET", "PATCH"}
RETRYABLE_FOR_IDEMPOTENT = {500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 10.0
SOAP_NS = {
    "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
    "urn": "urn:partner.soap.sforce.com",
}


class SalesforceClient:
    def __init__(
        self,
        username: str | None,
        password: str | None,
        security_token: str | None,
        *,
        domain: str = "login",
        allow_writes: bool = False,
        api_version: str = "59.0",
        timeout_seconds: float = 15.0,
        max_attempts: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._username = (username or "").strip()
        self._password = (password or "").strip()
        self._security_token = (security_token or "").strip()
        self._domain = (domain or "login").strip() or "login"
        self._allow_writes = allow_writes
        self._api_version = api_version
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._session_id = ""
        self._instance_url = ""
        self._http = httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self._http.close()

    @property
    def writes_enabled(self) -> bool:
        return self._allow_writes

    @property
    def instance_url(self) -> str:
        return self._instance_url

    def login(self) -> None:
        if not self._username or not self._password:
            raise SalesforceConfigError(
                "SALESFORCE_USERNAME and SALESFORCE_PASSWORD are not set. Add them to your .env file."
            )
        login_url = f"https://{self._domain}.salesforce.com/services/Soap/u/{self._api_version}"
        secret = f"{self._password}{self._security_token}"
        body = f"""<?xml version="1.0" encoding="utf-8"?>
<env:Envelope xmlns:xsd="http://www.w3.org/2001/XMLSchema"
              xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
              xmlns:env="http://schemas.xmlsoap.org/soap/envelope/">
  <env:Body>
    <n1:login xmlns:n1="urn:partner.soap.sforce.com">
      <n1:username>{escape(self._username)}</n1:username>
      <n1:password>{escape(secret)}</n1:password>
    </n1:login>
  </env:Body>
</env:Envelope>
"""
        response = self._http.post(
            login_url,
            content=body.encode("utf-8"),
            headers={"Content-Type": "text/xml; charset=UTF-8", "SOAPAction": "login"},
        )
        if response.status_code >= 400:
            raise SalesforceAuthError("Salesforce login failed.", status_code=response.status_code)
        root = ET.fromstring(response.text)
        fault = root.find(".//soapenv:Fault", SOAP_NS)
        if fault is not None:
            raise SalesforceAuthError("Salesforce login failed.")
        session = root.find(".//urn:sessionId", SOAP_NS)
        server = root.find(".//urn:serverUrl", SOAP_NS)
        if session is None or server is None or not session.text or not server.text:
            raise SalesforceAuthError("Salesforce login did not return a session.")
        self._session_id = session.text
        # serverUrl looks like https://na1.salesforce.com/services/Soap/u/59.0/00D...
        self._instance_url = server.text.split("/services/")[0]
        logger.info("salesforce login succeeded")

    def get_account_by_company_key(self, company_key: str) -> dict[str, Any] | None:
        soql = (
            "SELECT Id, Name, Website, Plan_Tier__c, Contract_Value__c, Company_Key__c "
            f"FROM Account WHERE Company_Key__c = '{company_key.replace(chr(39), '')}' LIMIT 1"
        )
        data = self._request("GET", "/query", params={"q": soql})
        records = data.get("records") or []
        return records[0] if records else None

    def get_account(self, account_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/sobjects/Account/{account_id}",
            params={"fields": "Id,Name,Website,Plan_Tier__c,Contract_Value__c,Company_Key__c"},
        )

    def upsert_account(self, company_key: str, fields: dict[str, Any]) -> dict[str, Any]:
        self._ensure_writes_allowed("upsert_account")
        path = f"/sobjects/Account/Company_Key__c/{company_key}"
        self._request("PATCH", path, json=fields)
        found = self.get_account_by_company_key(company_key)
        if not found:
            raise SalesforceNotFoundError(f"Account {company_key} was not found after upsert.")
        return found

    def update_account(self, account_id: str, fields: dict[str, Any]) -> None:
        self._ensure_writes_allowed("update_account")
        self._request("PATCH", f"/sobjects/Account/{account_id}", json=fields)

    def query(self, soql: str) -> list[dict[str, Any]]:
        data = self._request("GET", "/query", params={"q": soql})
        return list(data.get("records") or [])

    def get_account_by_domain(self, domain: str) -> dict[str, Any] | None:
        safe = domain.replace(chr(39), "")
        soql = (
            "SELECT Id, Name, Website, Company_Key__c FROM Account "
            f"WHERE Website = '{safe}' OR Website = 'https://{safe}' OR Website = 'http://{safe}' "
            "LIMIT 1"
        )
        records = self.query(soql)
        return records[0] if records else None

    def get_task_by_signal_key(self, signal_key: str) -> dict[str, Any] | None:
        safe = signal_key.replace(chr(39), "")
        soql = (
            "SELECT Id, Subject, Description, ActivityDate, Priority, Status, WhatId, OwnerId, "
            "Wardline_Signal_Key__c "
            f"FROM Task WHERE Wardline_Signal_Key__c = '{safe}' LIMIT 1"
        )
        records = self.query(soql)
        return records[0] if records else None

    def get_task(self, task_id: str) -> dict[str, Any]:
        return self._request(
            "GET",
            f"/sobjects/Task/{task_id}",
            params={
                "fields": "Id,Subject,Description,ActivityDate,Priority,Status,WhatId,OwnerId,Wardline_Signal_Key__c"
            },
        )

    def upsert_task(self, signal_key: str, fields: dict[str, Any]) -> dict[str, Any]:
        self._ensure_writes_allowed("upsert_task")
        encoded = quote(signal_key, safe="")
        path = f"/sobjects/Task/Wardline_Signal_Key__c/{encoded}"
        body = {key: value for key, value in fields.items() if key != "Wardline_Signal_Key__c"}
        self._request("PATCH", path, json=body)
        found = self.get_task_by_signal_key(signal_key)
        if not found:
            raise SalesforceNotFoundError(f"Task {signal_key} was not found after upsert.")
        return found

    def list_open_wardline_tasks(self) -> list[dict[str, Any]]:
        soql = (
            "SELECT Id, Subject, Description, ActivityDate, Priority, Status, WhatId, OwnerId, "
            "Wardline_Signal_Key__c FROM Task "
            "WHERE Wardline_Signal_Key__c != null AND Status != 'Completed'"
        )
        return self.query(soql)

    def _ensure_writes_allowed(self, operation: str) -> None:
        if not self._allow_writes:
            raise SalesforceWritesDisabledError(
                f"{operation} refused: CRM writes are disabled (set SALESFORCE_ALLOW_WRITES=true to enable)."
            )

    def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        if not self._session_id or not self._instance_url:
            self.login()
        url = f"{self._instance_url}/services/data/v{self._api_version}{path}"
        headers = {"Authorization": f"Bearer {self._session_id}"}
        safe_to_repeat = method in IDEMPOTENT_METHODS

        for attempt in range(1, self._max_attempts + 1):
            last = attempt == self._max_attempts
            try:
                response = self._http.request(method, url, headers=headers, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                logger.warning("salesforce %s %s attempt %s: %s", method, path, attempt, type(exc).__name__)
                if last:
                    raise SalesforceError(f"Could not reach Salesforce ({type(exc).__name__}).") from exc
                self._backoff(attempt)
                continue
            except httpx.TimeoutException as exc:
                logger.warning("salesforce %s %s attempt %s timed out", method, path, attempt)
                if last or not safe_to_repeat:
                    raise SalesforceError(
                        "Salesforce did not respond before the timeout.",
                        ambiguous=not safe_to_repeat,
                    ) from exc
                self._backoff(attempt)
                continue

            logger.info("salesforce %s %s -> %s (attempt %s)", method, path, response.status_code, attempt)
            if response.is_success:
                if not response.content:
                    return {}
                return response.json()
            retryable = response.status_code == 429 or (
                safe_to_repeat and response.status_code in RETRYABLE_FOR_IDEMPOTENT
            )
            if retryable and not last:
                self._backoff(attempt)
                continue
            if response.status_code == 401:
                raise SalesforceAuthError("Salesforce rejected the session.", status_code=401)
            if response.status_code == 404:
                raise SalesforceNotFoundError("Salesforce record was not found.", status_code=404)
            raise SalesforceError(
                f"Salesforce request failed with status {response.status_code}: {response.text[:500]}",
                status_code=response.status_code,
                ambiguous=not safe_to_repeat and response.status_code >= 500,
            )
        raise AssertionError("unreachable")

    def _backoff(self, attempt: int) -> None:
        self._sleep(min(0.5 * 2 ** (attempt - 1), MAX_BACKOFF_SECONDS))
