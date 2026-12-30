"""Append-only CRM sync log in the local DuckDB warehouse."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from wardline.config import DUCKDB_PATH

SYNC_LOG_TABLE = "demo.crm_sync_log"


def ensure_sync_log(db_path: Path = DUCKDB_PATH) -> None:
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
) -> dict:
    ensure_sync_log(db_path)
    if not isinstance(fields_changed, str):
        fields_changed = json.dumps(fields_changed, sort_keys=True)
    row = {
        "log_id": str(uuid.uuid4()),
        "logged_at": datetime.now(timezone.utc).replace(tzinfo=None),
        "system": system,
        "object_name": object_name,
        "record_id": record_id,
        "fields_changed": fields_changed,
        "result": result,
        "detail": detail,
    }
    con = duckdb.connect(str(db_path))
    try:
        con.execute(
            f"""
            INSERT INTO {SYNC_LOG_TABLE}
            (log_id, logged_at, system, object_name, record_id, fields_changed, result, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
            ],
        )
    finally:
        con.close()
    return row


def read_sync_log(db_path: Path = DUCKDB_PATH) -> pd.DataFrame:
    ensure_sync_log(db_path)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(
            f"""
            SELECT log_id, logged_at, system, object_name, record_id, fields_changed, result, detail
            FROM {SYNC_LOG_TABLE}
            ORDER BY logged_at, log_id
            """
        ).df()
    finally:
        con.close()
