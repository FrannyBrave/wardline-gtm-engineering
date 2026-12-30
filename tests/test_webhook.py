from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from wardline.bootstrap import ensure_local_data
from wardline.config import DUCKDB_PATH
from wardline.webhook import (
    accept_event,
    read_intake_log,
    read_webhook_routed,
    sign_payload,
)
from wardline.webhook_app import app

SECRET = "test-webhook-secret"


def _copy_db(tmp_path: Path) -> Path:
    ensure_local_data()
    dest = tmp_path / "wardline.duckdb"
    shutil.copy(DUCKDB_PATH, dest)
    return dest


def _body(event: dict) -> bytes:
    return json.dumps(event, separators=(",", ":")).encode("utf-8")


def _signup_event(key: str = "evt-signup-1") -> dict:
    return {
        "idempotency_key": key,
        "event_type": "signup",
        "source": "free_trial",
        "email": "alex.chen@riverbank.com",
        "job_title": "CISO",
        "company_name": "Riverbank",
        "company_domain": "riverbank.com",
    }


def test_good_signature_is_accepted_and_routed(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", SECRET)
    db_path = _copy_db(tmp_path)
    body = _body(_signup_event())
    timestamp = str(int(time.time()))
    result = accept_event(
        body,
        sign_payload(SECRET, timestamp, body),
        timestamp,
        db_path=db_path,
        secret=SECRET,
    )
    assert result["result"] == "accepted"
    assert result["routed"]
    assert result["routed"][0]["canonical_domain"] == "riverbank.com"
    assert result["routed"][0]["routing_destination"] == "open_opportunity_routing"
    assert result["routed"][0]["owner_role"] != "csm_ae"
    routed = read_webhook_routed(db_path)
    assert len(routed) == 1


def test_health_endpoint() -> None:
    client = TestClient(app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_bad_signature_is_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", SECRET)
    db_path = _copy_db(tmp_path)
    body = _body(_signup_event("evt-bad-sig"))
    timestamp = str(int(time.time()))
    try:
        accept_event(body, "00" * 32, timestamp, db_path=db_path, secret=SECRET)
        raise AssertionError("bad signature should be rejected")
    except Exception as exc:
        assert getattr(exc, "reason", "") == "BAD_SIGNATURE"
    log = read_intake_log(db_path)
    assert "BAD_SIGNATURE" in set(log["reason"])
    assert read_webhook_routed(db_path).empty


def test_stale_timestamp_is_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", SECRET)
    db_path = _copy_db(tmp_path)
    body = _body(_signup_event("evt-stale"))
    stale = str(int((datetime.now(timezone.utc) - timedelta(minutes=20)).timestamp()))
    try:
        accept_event(
            body,
            sign_payload(SECRET, stale, body),
            stale,
            db_path=db_path,
            secret=SECRET,
        )
        raise AssertionError("stale event should be rejected")
    except Exception as exc:
        assert getattr(exc, "reason", "") == "STALE_TIMESTAMP"
    log = read_intake_log(db_path)
    assert "STALE_TIMESTAMP" in set(log["reason"])
    assert read_webhook_routed(db_path).empty


def test_duplicate_idempotency_key_is_rejected(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", SECRET)
    db_path = _copy_db(tmp_path)
    body = _body(_signup_event("evt-dup"))
    timestamp = str(int(time.time()))
    signature = sign_payload(SECRET, timestamp, body)
    first = accept_event(body, signature, timestamp, db_path=db_path, secret=SECRET)
    assert first["result"] == "accepted"
    try:
        accept_event(body, signature, timestamp, db_path=db_path, secret=SECRET)
        raise AssertionError("duplicate event should be rejected")
    except Exception as exc:
        assert getattr(exc, "reason", "") == "DUPLICATE_EVENT"
    assert len(read_webhook_routed(db_path)) == 1


def test_customer_usage_event_does_not_route_to_bdr(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", SECRET)
    db_path = _copy_db(tmp_path)
    event = {
        "idempotency_key": "evt-cinder-usage",
        "event_type": "product_usage",
        "company_name": "Cinder Labs",
        "company_domain": "cinder.com",
        "plan_tier": "Team",
        "connected_servers": 6,
        "daily_scans": 120,
    }
    body = _body(event)
    timestamp = str(int(time.time()))
    result = accept_event(
        body,
        sign_payload(SECRET, timestamp, body),
        timestamp,
        db_path=db_path,
        secret=SECRET,
    )
    assert result["routed"]
    routed = result["routed"][0]
    assert routed["canonical_domain"] == "cinder.com"
    assert routed["account_status"] == "paying_customer"
    assert routed["routing_destination"] == "expansion_alert"
    assert routed["owner_role"] == "csm_ae"
    assert routed["owner_role"] != "bdr"


def test_missing_secret_refuses_intake(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WEBHOOK_HMAC_SECRET", "")
    db_path = _copy_db(tmp_path)
    body = _body(_signup_event("evt-nosecret"))
    timestamp = str(int(time.time()))
    try:
        accept_event(body, "abc", timestamp, db_path=db_path, secret="")
        raise AssertionError("missing secret should refuse intake")
    except Exception as exc:
        assert getattr(exc, "reason", "") == "WEBHOOK_SECRET_MISSING"
