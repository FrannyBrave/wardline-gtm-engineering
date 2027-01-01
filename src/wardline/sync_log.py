"""Append-only CRM sync log in the local DuckDB warehouse."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from wardline.config import DUCKDB_PATH
from wardline.state import ensure_state_store, resolve_state_path

SYNC_LOG_TABLE = "demo.crm_sync_log"
SYNC_LOG_COLUMNS = (
    "log_id",
    "logged_at",
    "system",
    "object_name",
    "record_id",
    "fields_changed",
    "result",
    "detail",
    "run_id",
    "patch_id",
    "before_values",
    "retryable",
)


def _json_text(value: dict | list | str | None) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)


def ensure_sync_log(db_path: Path = DUCKDB_PATH) -> None:
    db_path = resolve_state_path(db_path)
    ensure_state_store(db_path)
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(db_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute(
            f"""
            CREATE TABLE IF NOT EXISTS {SYNC_LOG_TABLE} (
                log_id VARCHAR,
                logged_at TIMESTAMP,
                system VARCHAR,
                object_name VARCHAR,
                record_id VARCHAR,
                fields_changed VARCHAR,
                result VARCHAR,
                detail VARCHAR
            )
            """
        )
        existing = {
            str(row[0])
            for row in con.execute(
                """
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = 'demo' AND table_name = 'crm_sync_log'
                """
            ).fetchall()
        }
        extras = {
            "run_id": "VARCHAR",
            "patch_id": "VARCHAR",
            "before_values": "VARCHAR",
            "retryable": "BOOLEAN",
        }
        for name, sql_type in extras.items():
            if name not in existing:
                con.execute(f"ALTER TABLE {SYNC_LOG_TABLE} ADD COLUMN {name} {sql_type}")
    finally:
        con.close()


def append_sync_log(
    *,
    system: str,
    object_name: str,
    record_id: str,
    fields_changed: dict | list | str,
    result: str,
    detail: str = "",
    db_path: Path = DUCKDB_PATH,
    run_id: str = "",
    patch_id: str = "",
    before_values: dict | list | str | None = None,
    retryable: bool = False,
) -> dict:
    db_path = resolve_state_path(db_path)
    ensure_sync_log(db_path)
    row = {
        "log_id": str(uuid.uuid4()),
        "logged_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "system": system,
        "object_name": object_name,
        "record_id": record_id,
        "fields_changed": _json_text(fields_changed),
        "result": result,
        "detail": detail,
        "run_id": run_id,
        "patch_id": patch_id,
        "before_values": _json_text(before_values),
        "retryable": bool(retryable),
    }
    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            f"""
            INSERT INTO {SYNC_LOG_TABLE}
            (log_id, logged_at, system, object_name, record_id, fields_changed, result, detail,
             run_id, patch_id, before_values, retryable)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                row["log_id"],
                row["logged_at"],
                row["system"],
                row["object_name"],
                row["record_id"],
                row["fields_changed"],
                row["result"],
                row["detail"],
                row["run_id"],
                row["patch_id"],
                row["before_values"],
                row["retryable"],
            ],
        )
    finally:
        con.close()
    return row


def read_sync_log(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    db_path = resolve_state_path(db_path)
    ensure_sync_log(db_path)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(
            f"""
            SELECT {", ".join(SYNC_LOG_COLUMNS)}
            FROM {SYNC_LOG_TABLE}
            ORDER BY logged_at, log_id
            """
        ).df()
    finally:
        con.close()
