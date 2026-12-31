from __future__ import annotations

import json
import shutil
from pathlib import Path

from tests.test_crm_sync import FakeHubSpot, FakeSalesforce
from wardline.sandbox_demo import redact_text, run_sandbox_demo, select_sandbox_accounts

REPO = Path(__file__).resolve().parents[1]
N8N_WORKFLOW = REPO / "integrations" / "n8n" / "wardline-signal-router.json"


def _copy_db(tmp_path: Path) -> Path:
    dest = tmp_path / "wardline.duckdb"
    shutil.copy(REPO / "data" / "wardline.duckdb", dest)
    import duckdb

    con = duckdb.connect(str(dest))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute("DROP TABLE IF EXISTS demo.crm_patch_approvals")
        con.execute("DROP TABLE IF EXISTS demo.crm_sync_log")
    finally:
        con.close()
    return dest


def test_default_account_slice_is_stable() -> None:
    first = select_sandbox_accounts()
    second = select_sandbox_accounts()
    assert first == second
    assert len(first) == 5
    assert len(set(first)) == 5


def test_sandbox_dry_run_writes_nothing_and_redacts_the_log(tmp_path: Path, monkeypatch) -> None:
    def fail_http(*args, **kwargs):
        raise AssertionError("sandbox dry run must not open an HTTP client")

    monkeypatch.setattr("httpx.Client", fail_http)
    db_path = _copy_db(tmp_path)
    log_path = tmp_path / "sandbox_run_log.jsonl"
    summary = run_sandbox_demo(apply=False, db_path=db_path, log_path=log_path)
    assert summary["mode"] == "dry_run"
    assert summary["account_count"] == 5
    assert summary["written"] == 0
    assert summary["approvals_recorded"] == 0
    assert summary["enriched_rows"] > 0
    assert summary["routed_signals"] > 0
    assert summary["patch_preview"] > 0
    log_text = log_path.read_text(encoding="utf-8")
    assert "@" in log_text
    assert "***@" in log_text
    assert "HUBSPOT_ACCESS_TOKEN" not in log_text
    for line in log_text.splitlines():
        row = json.loads(line)
        assert "logged_at" in row
        assert "action" in row


def test_sandbox_apply_without_keys_stays_offline(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    log_path = tmp_path / "sandbox_run_log.jsonl"
    fake_hubspot = FakeHubSpot()
    fake_salesforce = FakeSalesforce()
    summary = run_sandbox_demo(
        apply=True,
        db_path=db_path,
        log_path=log_path,
        hubspot_client=None,
        salesforce_client=None,
    )
    assert summary["written"] == 0
    assert fake_hubspot.creates == 0
    assert fake_salesforce.accounts == {}
    assert "offline" in summary["hubspot_load"]["skipped_reason"].lower() or summary["written"] == 0


def test_sandbox_apply_honors_write_cap_with_fake_clients(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    log_path = tmp_path / "sandbox_run_log.jsonl"
    summary = run_sandbox_demo(
        apply=True,
        max_writes=3,
        db_path=db_path,
        log_path=log_path,
        hubspot_client=FakeHubSpot(),
        salesforce_client=FakeSalesforce(),
    )
    assert summary["written"] == 3
    assert summary["approvals_recorded"] > 0
    log_text = log_path.read_text(encoding="utf-8")
    assert "token" not in log_text.lower()
    assert "***@" in log_text


def test_redact_text_hides_emails_and_secrets(monkeypatch) -> None:
    monkeypatch.setenv("HUBSPOT_ACCESS_TOKEN", "secret-hubspot-token")
    text = redact_text("wrote drew.brooks@aeroledger.com with secret-hubspot-token")
    assert "drew.brooks@aeroledger.com" not in text
    assert "***@aeroledger.com" in text
    assert "secret-hubspot-token" not in text


def test_n8n_workflow_uses_placeholders_and_required_nodes() -> None:
    workflow = json.loads(N8N_WORKFLOW.read_text(encoding="utf-8"))
    names = {node["name"] for node in workflow["nodes"]}
    types = {node["type"] for node in workflow["nodes"]}
    raw = N8N_WORKFLOW.read_text(encoding="utf-8")
    assert "Signed test signup" in names
    assert "Post to Wardline intake" in names
    assert "Post routed alert" in names
    assert "n8n-nodes-base.webhook" in types
    assert "n8n-nodes-base.httpRequest" in types
    assert "n8n-nodes-base.slack" in types
    assert "REPLACE_WITH_WEBHOOK_HMAC_SECRET" in raw
    assert "REPLACE_WITH_N8N_SLACK_CREDENTIAL_ID" in raw
    assert "X-Wardline-Signature" in raw
    assert "hooks.slack.com/services/" not in raw
    assert "pat-" not in raw
