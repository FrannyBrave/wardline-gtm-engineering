from __future__ import annotations

import pytest

from wardline.bootstrap import ensure_local_data


@pytest.fixture(scope="session", autouse=True)
def shared_dataset() -> None:
    """Build the synthetic pack and DuckDB warehouse if this clone does not have them."""
    ensure_local_data()


@pytest.fixture(autouse=True)
def offline_crm_defaults(monkeypatch) -> None:
    """Keep CRM tests offline even if a local .env file exists."""
    for name in (
        "HUBSPOT_ACCESS_TOKEN",
        "SALESFORCE_USERNAME",
        "SALESFORCE_PASSWORD",
        "SALESFORCE_SECURITY_TOKEN",
        "APOLLO_API_KEY",
        "APOLLO_MAX_CALLS_PER_RUN",
        "WATERFALL_PROVIDERS",
        "WEBHOOK_HMAC_SECRET",
        "SLACK_WEBHOOK_URL",
        "SLACK_BOT_TOKEN",
        "SANDBOX_MAX_WRITES",
        "SALESFORCE_DEFAULT_USER_ID",
    ):
        monkeypatch.setenv(name, "")
    monkeypatch.setenv("HUBSPOT_ALLOW_WRITES", "false")
    monkeypatch.setenv("SALESFORCE_ALLOW_WRITES", "false")
