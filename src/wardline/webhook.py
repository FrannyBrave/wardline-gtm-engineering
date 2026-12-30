"""Signed Build 2 webhook intake. Offline by default. Synthetic events only."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from pipelines.build2.constants import EXPANSION_SERVER_THRESHOLD, HIGH_USAGE_SCAN_FLOOR
from pipelines.build2.ingest import (
    load_billing,
    load_build1_buyers,
    load_opportunities,
    load_salesforce_accounts,
)
from pipelines.build2.resolve import build_account_directory, build_name_index, load_alias_map
from pipelines.build2.route import route_inbound_row, route_usage_row
from pipelines.build2.run import ROUTED_COLUMNS
from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.env import env_value, load_env

INTAKE_TABLE = "demo.webhook_intake_log"
ROUTED_TABLE = "processed.webhook_routed_signals"
SUPPRESSION_TABLE = "processed.webhook_suppression_log"
SIGNATURE_HEADER = "X-Wardline-Signature"
TIMESTAMP_HEADER = "X-Wardline-Timestamp"
MAX_AGE_SECONDS = 300
ALLOWED_EVENT_TYPES = frozenset({"signup", "product_usage", "pricing_page_visit"})


class WebhookError(Exception):
    def __init__(self, status_code: int, reason: str) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason


def webhook_secret() -> str:
    load_env()
    return env_value("WEBHOOK_HMAC_SECRET")


def sign_payload(secret: str, timestamp: str, body: bytes) -> str:
    message = timestamp.encode("utf-8") + b"." + body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def signatures_match(expected: str, actual: str) -> bool:
    if not expected or not actual:
        return False
    return hmac.compare_digest(expected, actual)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_timestamp(value: str) -> datetime:
    try:
        unix = int(value)
    except (TypeError, ValueError) as exc:
        raise WebhookError(400, "STALE_OR_INVALID_TIMESTAMP") from exc
    return datetime.fromtimestamp(unix, tz=timezone.utc)


def _connect(db_path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(db_path), read_only=read_only)


def ensure_webhook_tables(db_path: Path = DUCKDB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    con = _connect(db_path)
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute("CREATE SCHEMA IF NOT EXISTS processed")
        con.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {INTAKE_TABLE} (
                intake_id VARCHAR,
                received_at TIMESTAMP,
                idempotency_key VARCHAR,
                event_type VARCHAR,
                result VARCHAR,
                reason VARCHAR,
                signal_id VARCHAR,
                detail VARCHAR
            )
            """
        )
        routed_cols = ", ".join(f"{name} VARCHAR" for name in ROUTED_COLUMNS)
        con.execute(f"CREATE TABLE IF NOT EXISTS {ROUTED_TABLE} ({routed_cols})")
        con.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {SUPPRESSION_TABLE} (
                signal_id VARCHAR,
                source_system VARCHAR,
                source_row_id VARCHAR,
                canonical_domain VARCHAR,
                canonical_account_name VARCHAR,
                account_status VARCHAR,
                signal_type VARCHAR,
                reason_code VARCHAR,
                reason_detail VARCHAR,
                email VARCHAR,
                raw_domain VARCHAR,
                company_name VARCHAR
            )
            """
        )
    finally:
        con.close()


def _append_intake(
    db_path: Path,
    *,
    idempotency_key: str,
    event_type: str,
    result: str,
    reason: str,
    signal_id: str = "",
    detail: str = "",
) -> None:
    con = _connect(db_path)
    try:
        con.execute(
            f"""
            INSERT INTO {INTAKE_TABLE}
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                str(uuid.uuid4()),
                _now().replace(tzinfo=None),
                idempotency_key,
                event_type,
                result,
                reason,
                signal_id,
                detail,
            ],
        )
    finally:
        con.close()


def accepted_idempotency_keys(db_path: Path = DUCKDB_PATH) -> set[str]:
    ensure_webhook_tables(db_path)
    con = _connect(db_path, read_only=True)
    try:
        rows = con.execute(
            f"SELECT idempotency_key FROM {INTAKE_TABLE} WHERE result = 'accepted'"
        ).fetchall()
    finally:
        con.close()
    return {str(row[0]) for row in rows if row[0]}


def read_intake_log(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    ensure_webhook_tables(db_path)
    con = _connect(db_path, read_only=True)
    try:
        return con.execute(f"SELECT * FROM {INTAKE_TABLE} ORDER BY received_at, intake_id").df()
    finally:
        con.close()


def read_webhook_routed(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    ensure_webhook_tables(db_path)
    con = _connect(db_path, read_only=True)
    try:
        return con.execute(f"SELECT * FROM {ROUTED_TABLE}").df()
    finally:
        con.close()


def _insert_frame(db_path: Path, table: str, frame: pd.DataFrame) -> None:
    if frame.empty:
        return
    con = _connect(db_path)
    try:
        con.register("webhook_frame", frame)
        con.execute(f"INSERT INTO {table} SELECT * FROM webhook_frame")
        con.unregister("webhook_frame")
    finally:
        con.close()


def load_routing_context(
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
) -> tuple[dict, dict, dict]:
    salesforce = load_salesforce_accounts(db_path, raw_dir)
    opportunities = load_opportunities(db_path, raw_dir)
    billing = load_billing(db_path, raw_dir)
    buyers = load_build1_buyers(db_path, processed_dir)
    alias_csv = None
    alias_path = reference_dir / "domain_aliases.csv"
    if alias_path.exists():
        alias_csv = pd.read_csv(alias_path)
    alias_map = load_alias_map(salesforce, alias_csv)
    name_index = build_name_index(salesforce, alias_map)
    directory = build_account_directory(salesforce, opportunities, billing, buyers, alias_map)
    return directory, alias_map, name_index


def _inbound_row(event: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "signup_id": str(event.get("idempotency_key") or ""),
        "source": source,
        "email": event.get("email") or "",
        "job_title": event.get("job_title") or "",
        "company_name": event.get("company_name") or "",
        "company_domain": event.get("company_domain") or "",
    }


def _usage_row(event: dict[str, Any]) -> dict[str, Any]:
    plan = str(event.get("plan_tier") or "")
    servers = int(event.get("connected_servers") or 0)
    scans = float(event.get("daily_scans") or 0)
    domain = str(event.get("company_domain") or "")
    return {
        "source_row_id": f"webhook:{event.get('idempotency_key')}",
        "company_key": str(event.get("company_key") or domain),
        "account_name": event.get("company_name") or "",
        "raw_domain": domain,
        "plan_tier": plan,
        "connected_servers": servers,
        "avg_daily_scans_7d": scans,
        "sixth_server_trigger": plan == "Team" and servers >= EXPANSION_SERVER_THRESHOLD,
        "high_usage_spike": scans >= HIGH_USAGE_SCAN_FLOOR,
    }


def route_webhook_event(
    event: dict[str, Any],
    directory: dict,
    alias_map: dict,
    name_index: dict,
) -> tuple[list[dict], list[dict]]:
    event_type = str(event.get("event_type") or "")
    if event_type == "signup":
        routed, suppressed = route_inbound_row(
            _inbound_row(event, str(event.get("source") or "free_trial")),
            directory,
            alias_map,
            name_index,
        )
        return ([routed] if routed else []), ([suppressed] if suppressed else [])
    if event_type == "pricing_page_visit":
        routed, suppressed = route_inbound_row(
            _inbound_row(event, "pricing_page"),
            directory,
            alias_map,
            name_index,
        )
        return ([routed] if routed else []), ([suppressed] if suppressed else [])
    if event_type == "product_usage":
        return route_usage_row(_usage_row(event), directory, alias_map, name_index)
    raise WebhookError(400, "UNSUPPORTED_EVENT_TYPE")


def verify_request(
    body: bytes,
    signature: str,
    timestamp: str,
    *,
    secret: str | None = None,
    now: datetime | None = None,
) -> None:
    secret = webhook_secret() if secret is None else secret
    if not secret:
        raise WebhookError(503, "WEBHOOK_SECRET_MISSING")
    if not signature or not timestamp:
        raise WebhookError(401, "MISSING_SIGNATURE")
    expected = sign_payload(secret, timestamp, body)
    if not signatures_match(expected, signature):
        raise WebhookError(401, "BAD_SIGNATURE")
    stamped = _parse_timestamp(timestamp)
    current = now or _now()
    age = abs((current - stamped).total_seconds())
    if age > MAX_AGE_SECONDS:
        raise WebhookError(400, "STALE_TIMESTAMP")


def accept_event(
    body: bytes,
    signature: str,
    timestamp: str,
    *,
    db_path: Path = DUCKDB_PATH,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    secret: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    ensure_webhook_tables(db_path)
    event_type = ""
    idempotency_key = ""
    try:
        verify_request(body, signature, timestamp, secret=secret, now=now)
        try:
            event = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WebhookError(400, "INVALID_JSON") from exc
        if not isinstance(event, dict):
            raise WebhookError(400, "INVALID_JSON")
        idempotency_key = str(event.get("idempotency_key") or "").strip()
        event_type = str(event.get("event_type") or "").strip()
        if not idempotency_key:
            raise WebhookError(400, "MISSING_IDEMPOTENCY_KEY")
        if event_type not in ALLOWED_EVENT_TYPES:
            raise WebhookError(400, "UNSUPPORTED_EVENT_TYPE")
        if idempotency_key in accepted_idempotency_keys(db_path):
            raise WebhookError(409, "DUPLICATE_EVENT")

        directory, alias_map, name_index = load_routing_context(
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
        )
        routed, suppressed = route_webhook_event(event, directory, alias_map, name_index)
        if routed:
            frame = pd.DataFrame(routed)
            for column in ROUTED_COLUMNS:
                if column not in frame.columns:
                    frame[column] = ""
            _insert_frame(db_path, ROUTED_TABLE, frame[ROUTED_COLUMNS].astype(str))
        if suppressed:
            _insert_frame(db_path, SUPPRESSION_TABLE, pd.DataFrame(suppressed).astype(str))

        signal_id = ""
        if routed:
            signal_id = str(routed[0].get("signal_id") or "")
        elif suppressed:
            signal_id = str(suppressed[0].get("signal_id") or "")
        _append_intake(
            db_path,
            idempotency_key=idempotency_key,
            event_type=event_type,
            result="accepted",
            reason="ROUTED" if routed else "SUPPRESSED",
            signal_id=signal_id,
            detail=json.dumps({"routed": len(routed), "suppressed": len(suppressed)}),
        )
        return {
            "result": "accepted",
            "idempotency_key": idempotency_key,
            "event_type": event_type,
            "routed": routed,
            "suppressed": suppressed,
        }
    except WebhookError as exc:
        _append_intake(
            db_path,
            idempotency_key=idempotency_key,
            event_type=event_type,
            result="rejected",
            reason=exc.reason,
        )
        raise
