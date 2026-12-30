"""HubSpot CRM client for contacts and companies.

Mirrors the DistrictSignal HubSpot client:
  * Bearer token, never logged
  * request timeout
  * typed errors
  * retries only when repeating the call cannot create a duplicate
  * writes refused unless HUBSPOT_ALLOW_WRITES is true
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from wardline.integrations.hubspot.errors import (
    HubSpotAuthError,
    HubSpotConfigError,
    HubSpotError,
    HubSpotNotFoundError,
    HubSpotPermissionError,
    HubSpotRateLimitError,
    HubSpotTimeoutError,
    HubSpotUnavailableError,
    HubSpotValidationError,
    HubSpotWritesDisabledError,
)

logger = logging.getLogger(__name__)

IDEMPOTENT_METHODS = {"GET", "PATCH"}
RETRYABLE_FOR_IDEMPOTENT = {500, 502, 503, 504}
MAX_BACKOFF_SECONDS = 10.0
CONTACT_TO_COMPANY = 1


class HubSpotClient:
    def __init__(
        self,
        token: str | None,
        *,
        allow_writes: bool = False,
        base_url: str = "https://api.hubapi.com",
        api_version: str = "2026-09",
        timeout_seconds: float = 10.0,
        max_attempts: int = 3,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._token = (token or "").strip()
        self._allow_writes = allow_writes
        self._max_attempts = max_attempts
        self._sleep = sleep
        self._api_version = api_version
        self._contacts_path = f"/crm/objects/{api_version}/contacts"
        self._companies_path = f"/crm/objects/{api_version}/companies"
        self._http = httpx.Client(
            base_url=base_url,
            timeout=httpx.Timeout(timeout_seconds),
            transport=transport,
            headers={"Accept": "application/json"},
        )

    def close(self) -> None:
        self._http.close()

    @property
    def writes_enabled(self) -> bool:
        return self._allow_writes

    def find_company_by_domain(self, domain: str) -> dict[str, Any] | None:
        body = {
            "filterGroups": [{"filters": [{"propertyName": "domain", "operator": "EQ", "value": domain}]}],
            "properties": ["name", "domain", "wardline_industry", "numberofemployees", "lifecyclestage"],
            "limit": 10,
        }
        data = self._request("POST", f"{self._companies_path}/search", json=body, idempotent=True)
        results = data.get("results") or []
        return results[0] if results else None

    def find_contact_by_email(self, email: str) -> dict[str, Any] | None:
        body = {
            "filterGroups": [{"filters": [{"propertyName": "email", "operator": "EQ", "value": email}]}],
            "properties": ["email", "firstname", "lastname", "jobtitle", "company"],
            "limit": 10,
        }
        data = self._request("POST", f"{self._contacts_path}/search", json=body, idempotent=True)
        results = data.get("results") or []
        return results[0] if results else None

    def get_company(self, company_id: str, properties: list[str] | None = None) -> dict[str, Any]:
        params = {"properties": ",".join(properties or ["name", "domain", "wardline_industry", "lifecyclestage"])}
        return self._request("GET", f"{self._companies_path}/{company_id}", params=params)

    def get_contact(self, contact_id: str, properties: list[str] | None = None) -> dict[str, Any]:
        params = {"properties": ",".join(properties or ["email", "firstname", "lastname", "jobtitle"])}
        return self._request("GET", f"{self._contacts_path}/{contact_id}", params=params)

    def create_company(self, properties: dict[str, str]) -> dict[str, Any]:
        self._ensure_writes_allowed("create_company")
        return self._request("POST", self._companies_path, json={"properties": properties, "associations": []})

    def update_company(self, company_id: str, properties: dict[str, str]) -> dict[str, Any]:
        self._ensure_writes_allowed("update_company")
        return self._request("PATCH", f"{self._companies_path}/{company_id}", json={"properties": properties})

    def create_contact(self, properties: dict[str, str]) -> dict[str, Any]:
        self._ensure_writes_allowed("create_contact")
        return self._request("POST", self._contacts_path, json={"properties": properties, "associations": []})

    def update_contact(self, contact_id: str, properties: dict[str, str]) -> dict[str, Any]:
        self._ensure_writes_allowed("update_contact")
        return self._request("PATCH", f"{self._contacts_path}/{contact_id}", json={"properties": properties})

    def associate_contact_to_company(self, contact_id: str, company_id: str) -> None:
        self._ensure_writes_allowed("associate_contact_to_company")
        path = (
            f"/crm/objects/{self._api_version}/contacts/{contact_id}/associations/companies/"
            f"{company_id}/{CONTACT_TO_COMPANY}"
        )
        self._request("PUT", path, idempotent=True)

    def upsert_company(self, domain: str, properties: dict[str, str]) -> tuple[dict[str, Any], str]:
        existing = self.find_company_by_domain(domain)
        if existing:
            updated = self.update_company(str(existing["id"]), properties)
            return updated, "updated"
        created = self.create_company(properties)
        return created, "created"

    def upsert_contact(self, email: str, properties: dict[str, str]) -> tuple[dict[str, Any], str]:
        existing = self.find_contact_by_email(email)
        if existing:
            updated = self.update_contact(str(existing["id"]), properties)
            return updated, "updated"
        created = self.create_contact(properties)
        return created, "created"

    def _ensure_writes_allowed(self, operation: str) -> None:
        if not self._allow_writes:
            raise HubSpotWritesDisabledError(
                f"{operation} refused: CRM writes are disabled (set HUBSPOT_ALLOW_WRITES=true to enable)."
            )

    def _auth_headers(self) -> dict[str, str]:
        if not self._token:
            raise HubSpotConfigError("HUBSPOT_ACCESS_TOKEN is not set. Add it to your .env file.")
        return {"Authorization": f"Bearer {self._token}"}

    def _request(self, method: str, path: str, *, idempotent: bool | None = None, **kwargs: Any) -> dict[str, Any]:
        headers = self._auth_headers()
        safe_to_repeat = method in IDEMPOTENT_METHODS if idempotent is None else idempotent

        for attempt in range(1, self._max_attempts + 1):
            last = attempt == self._max_attempts
            try:
                response = self._http.request(method, path, headers=headers, **kwargs)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                logger.warning("hubspot %s %s attempt %s: %s", method, path, attempt, type(exc).__name__)
                if last:
                    raise HubSpotUnavailableError(f"Could not reach HubSpot ({type(exc).__name__}).") from exc
                self._backoff(attempt, None)
                continue
            except httpx.TimeoutException as exc:
                logger.warning("hubspot %s %s attempt %s timed out", method, path, attempt)
                if last or not safe_to_repeat:
                    raise HubSpotTimeoutError(
                        "HubSpot did not respond before the timeout.",
                        ambiguous=not safe_to_repeat,
                    ) from exc
                self._backoff(attempt, None)
                continue
            except httpx.RequestError as exc:
                logger.warning("hubspot %s %s network error: %s", method, path, type(exc).__name__)
                raise HubSpotUnavailableError(
                    f"Network error talking to HubSpot ({type(exc).__name__}).",
                    ambiguous=not safe_to_repeat,
                ) from exc

            logger.info("hubspot %s %s -> %s (attempt %s)", method, path, response.status_code, attempt)
            if response.is_success:
                if not response.content:
                    return {}
                return response.json()

            retryable = response.status_code == 429 or (
                safe_to_repeat and response.status_code in RETRYABLE_FOR_IDEMPOTENT
            )
            if retryable and not last:
                self._backoff(attempt, response.headers.get("Retry-After"))
                continue
            error = self._error_from_response(response)
            error.ambiguous = not safe_to_repeat and response.status_code >= 500
            raise error
        raise AssertionError("unreachable")

    def _backoff(self, attempt: int, retry_after: str | None) -> None:
        delay = 0.5 * 2 ** (attempt - 1)
        if retry_after:
            try:
                delay = float(retry_after)
            except ValueError:
                pass
        self._sleep(min(delay, MAX_BACKOFF_SECONDS))

    @staticmethod
    def _error_from_response(response: httpx.Response) -> HubSpotError:
        try:
            body = response.json()
        except ValueError:
            body = {}
        message = body.get("message") or response.reason_phrase or "Unknown HubSpot error"
        common = {"status_code": response.status_code, "correlation_id": body.get("correlationId")}
        status = response.status_code
        logger.warning(
            "hubspot error status=%s category=%s correlationId=%s",
            status,
            body.get("category") or body.get("errorType"),
            body.get("correlationId"),
        )
        if status == 401:
            return HubSpotAuthError(f"HubSpot rejected the access token: {message}", **common)
        if status == 403:
            return HubSpotPermissionError(f"Token lacks permission (check scopes): {message}", **common)
        if status == 404:
            return HubSpotNotFoundError(message, **common)
        if status == 429:
            return HubSpotRateLimitError(message, retry_after=response.headers.get("Retry-After"), **common)
        if status in (400, 409, 422):
            return HubSpotValidationError(message, **common)
        if status >= 500:
            return HubSpotUnavailableError(f"HubSpot server error: {message}", **common)
        return HubSpotError(message, **common)
