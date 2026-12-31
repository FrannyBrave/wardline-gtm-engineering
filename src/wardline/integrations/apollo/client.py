"""Apollo People Match client. The API key is never logged."""

from __future__ import annotations

from typing import Any

import httpx

APOLLO_MATCH_URL = "https://api.apollo.io/api/v1/people/match"


class ApolloError(Exception):
    """Raised when Apollo cannot return a person match."""


class ApolloClient:
    def __init__(
        self,
        api_key: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 10.0,
    ) -> None:
        if not api_key:
            raise ApolloError("APOLLO_API_KEY is empty.")
        self._api_key = api_key
        self._client = httpx.Client(transport=transport, timeout=timeout)

    def close(self) -> None:
        self._client.close()

    def match_person(self, email: str, domain: str) -> dict[str, Any]:
        try:
            response = self._client.post(
                APOLLO_MATCH_URL,
                headers={"X-Api-Key": self._api_key, "Content-Type": "application/json"},
                json={"email": email, "domain": domain},
            )
        except httpx.HTTPError as exc:
            raise ApolloError("Apollo request failed.") from exc
        if response.status_code >= 400:
            raise ApolloError(f"Apollo returned HTTP {response.status_code}.")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ApolloError("Apollo returned a response that was not JSON.") from exc
        person = payload.get("person") or {}
        organization = person.get("organization") or {}
        mapped: dict[str, Any] = {}
        title = str(person.get("title") or "").strip()
        industry = str(organization.get("industry") or "").strip()
        employees = organization.get("estimated_num_employees")
        if title:
            mapped["title"] = title
        if industry:
            mapped["industry"] = industry
        if employees not in (None, ""):
            mapped["employee_count"] = int(employees)
        return mapped
