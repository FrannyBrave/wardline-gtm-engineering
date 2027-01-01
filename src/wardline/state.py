"""Durable pipeline state that survives warehouse regeneration.

Approvals, the CRM sync log, follow-up task state, watermarks, processed
keys, and daily run history live here. Regenerating the synthetic pack
rebuilds data/wardline.duckdb and does not delete this file.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import duckdb
import pandas as pd

from wardline.config import DUCKDB_PATH, STATE_DB_PATH

APPROVALS_TABLE = "demo.crm_patch_approvals"
SYNC_LOG_TABLE = "demo.crm_sync_log"


def resolve_state_path(db_path: Path | None = None) -> Path:
    """Use the durable state store unless a test passed a copied warehouse."""
    if db_path is None:
        return STATE_DB_PATH
    path = Path(db_path)
    try:
        if path.resolve() == DUCKDB_PATH.resolve():
            return STATE_DB_PATH
    except OSError:
        return STATE_DB_PATH
    return path


def ensure_state_store(state_path: Path = STATE_DB_PATH) -> Path:
    state_path = Path(state_path)
    state_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(state_path))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute("CREATE SCHEMA IF NOT EXISTS state")
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.watermarks (
                build_name VARCHAR,
                watermark VARCHAR,
                updated_at TIMESTAMP
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.processed_keys (
                build_name VARCHAR,
                record_key VARCHAR,
                fingerprint VARCHAR,
                first_seen_as_of VARCHAR,
                last_seen_as_of VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.followup_tasks (
                signal_id VARCHAR,
                signal_key VARCHAR,
                status VARCHAR,
                owner VARCHAR,
                activity_date VARCHAR,
                salesforce_task_id VARCHAR,
                dry_run BOOLEAN,
                first_planned_as_of VARCHAR,
                last_seen_as_of VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.routed_signals (
                signal_id VARCHAR,
                first_routed_as_of VARCHAR,
                last_seen_as_of VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.proposed_patches (
                patch_id VARCHAR,
                first_proposed_as_of VARCHAR,
                last_seen_as_of VARCHAR,
                latest_decision VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.churn_alerts (
                alert_key VARCHAR,
                canonical_domain VARCHAR,
                health_score VARCHAR,
                first_alerted_as_of VARCHAR,
                last_seen_as_of VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.daily_runs (
                run_id VARCHAR,
                as_of VARCHAR,
                started_at TIMESTAMP,
                finished_at TIMESTAMP,
                status VARCHAR,
                dry_run BOOLEAN,
                alerts INTEGER,
                patches INTEGER,
                errors VARCHAR,
                summary_json VARCHAR
            )
            """
        )
        con.execute(
            """
            CREATE TABLE IF NOT EXISTS state.build_stats (
                run_id VARCHAR,
                build_name VARCHAR,
                rows_in INTEGER,
                rows_new INTEGER,
                rows_changed INTEGER,
                rows_skipped INTEGER,
                alerts INTEGER,
                patches INTEGER
            )
            """
        )
        _ensure_monitoring_schema(con)
    finally:
        con.close()
    return state_path


def _table_columns(con: duckdb.DuckDBPyConnection, schema: str, table: str) -> set[str]:
    return {
        str(row[0])
        for row in con.execute(
            """
            SELECT column_name
            FROM information_schema.columns
            WHERE table_schema = ? AND table_name = ?
            """,
            [schema, table],
        ).fetchall()
    }


def _add_column(con: duckdb.DuckDBPyConnection, table: str, name: str, sql_type: str) -> None:
    schema, _, table_name = table.partition(".")
    existing = _table_columns(con, schema, table_name)
    if name not in existing:
        con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")


def _ensure_monitoring_schema(con: duckdb.DuckDBPyConnection) -> None:
    """Extend PR #12 run tables and add health and alert history. Do not duplicate them."""
    _add_column(con, "state.daily_runs", "duration_seconds", "DOUBLE")
    _add_column(con, "state.daily_runs", "rows_in", "INTEGER")
    _add_column(con, "state.daily_runs", "rows_new", "INTEGER")
    _add_column(con, "state.daily_runs", "rows_changed", "INTEGER")
    _add_column(con, "state.daily_runs", "rows_skipped", "INTEGER")
    _add_column(con, "state.daily_runs", "error_details", "VARCHAR")
    _add_column(con, "state.build_stats", "status", "VARCHAR")
    _add_column(con, "state.build_stats", "duration_seconds", "DOUBLE")
    _add_column(con, "state.build_stats", "errors", "VARCHAR")
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS state.health_checks (
            run_id VARCHAR,
            checked_at TIMESTAMP,
            check_name VARCHAR,
            status VARCHAR,
            severity VARCHAR,
            actual VARCHAR,
            warn_threshold VARCHAR,
            fail_threshold VARCHAR,
            detail VARCHAR,
            runbook_anchor VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS state.alert_state (
            fingerprint VARCHAR,
            status VARCHAR,
            first_seen_at TIMESTAMP,
            last_seen_at TIMESTAMP,
            last_alerted_at TIMESTAMP,
            run_id VARCHAR,
            detail VARCHAR
        )
        """
    )
    con.execute(
        """
        CREATE TABLE IF NOT EXISTS state.alert_log (
            alert_id VARCHAR,
            sent_at TIMESTAMP,
            fingerprint VARCHAR,
            kind VARCHAR,
            channel VARCHAR,
            destination VARCHAR,
            text VARCHAR,
            run_id VARCHAR
        )
        """
    )


def _connect(state_path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    ensure_state_store(state_path)
    return duckdb.connect(str(state_path), read_only=read_only)


def get_watermark(build_name: str, state_path: Path = STATE_DB_PATH) -> str:
    con = _connect(state_path, read_only=True)
    try:
        rows = con.execute(
            "SELECT watermark FROM state.watermarks WHERE build_name = ? ORDER BY updated_at DESC LIMIT 1",
            [build_name],
        ).fetchall()
    finally:
        con.close()
    return str(rows[0][0]) if rows else ""


def set_watermark(build_name: str, watermark: str, state_path: Path = STATE_DB_PATH) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    con = _connect(state_path)
    try:
        con.execute("DELETE FROM state.watermarks WHERE build_name = ?", [build_name])
        con.execute(
            "INSERT INTO state.watermarks (build_name, watermark, updated_at) VALUES (?, ?, ?)",
            [build_name, watermark, now],
        )
    finally:
        con.close()


def processed_key_map(build_name: str, state_path: Path = STATE_DB_PATH) -> dict[str, str]:
    con = _connect(state_path, read_only=True)
    try:
        frame = con.execute(
            "SELECT record_key, fingerprint FROM state.processed_keys WHERE build_name = ?",
            [build_name],
        ).df()
    finally:
        con.close()
    if frame.empty:
        return {}
    return {str(row.record_key): str(row.fingerprint) for row in frame.itertuples(index=False)}


def classify_keys(
    build_name: str,
    current: dict[str, str],
    state_path: Path = STATE_DB_PATH,
) -> dict[str, list[str]]:
    previous = processed_key_map(build_name, state_path)
    new_keys = []
    changed_keys = []
    skipped_keys = []
    for key, fingerprint in current.items():
        if key not in previous:
            new_keys.append(key)
        elif previous[key] != fingerprint:
            changed_keys.append(key)
        else:
            skipped_keys.append(key)
    return {
        "new": sorted(new_keys),
        "changed": sorted(changed_keys),
        "skipped": sorted(skipped_keys),
    }


def record_processed_keys(
    build_name: str,
    current: dict[str, str],
    as_of: str,
    state_path: Path = STATE_DB_PATH,
) -> None:
    previous = processed_key_map(build_name, state_path)
    con = _connect(state_path)
    try:
        for key, fingerprint in current.items():
            if key in previous:
                con.execute(
                    """
                    UPDATE state.processed_keys
                    SET fingerprint = ?, last_seen_as_of = ?
                    WHERE build_name = ? AND record_key = ?
                    """,
                    [fingerprint, as_of, build_name, key],
                )
            else:
                con.execute(
                    """
                    INSERT INTO state.processed_keys
                    (build_name, record_key, fingerprint, first_seen_as_of, last_seen_as_of)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [build_name, key, fingerprint, as_of, as_of],
                )
    finally:
        con.close()


def known_ids(table: str, column: str, state_path: Path = STATE_DB_PATH) -> set[str]:
    con = _connect(state_path, read_only=True)
    try:
        frame = con.execute(f"SELECT {column} FROM {table}").df()
    finally:
        con.close()
    if frame.empty:
        return set()
    return {str(value) for value in frame[column].tolist() if str(value)}


def remember_ids(
    table: str,
    column: str,
    ids: list[str],
    as_of: str,
    extra: dict[str, str] | None = None,
    state_path: Path = STATE_DB_PATH,
) -> None:
    existing = known_ids(table, column, state_path)
    con = _connect(state_path)
    try:
        for item in ids:
            if item in existing:
                if table == "state.routed_signals":
                    con.execute(
                        "UPDATE state.routed_signals SET last_seen_as_of = ? WHERE signal_id = ?",
                        [as_of, item],
                    )
                elif table == "state.proposed_patches":
                    con.execute(
                        "UPDATE state.proposed_patches SET last_seen_as_of = ? WHERE patch_id = ?",
                        [as_of, item],
                    )
                elif table == "state.churn_alerts":
                    con.execute(
                        "UPDATE state.churn_alerts SET last_seen_as_of = ? WHERE alert_key = ?",
                        [as_of, item],
                    )
                continue
            if table == "state.routed_signals":
                con.execute(
                    """
                    INSERT INTO state.routed_signals (signal_id, first_routed_as_of, last_seen_as_of)
                    VALUES (?, ?, ?)
                    """,
                    [item, as_of, as_of],
                )
            elif table == "state.proposed_patches":
                decision = (extra or {}).get(item, "")
                con.execute(
                    """
                    INSERT INTO state.proposed_patches
                    (patch_id, first_proposed_as_of, last_seen_as_of, latest_decision)
                    VALUES (?, ?, ?, ?)
                    """,
                    [item, as_of, as_of, decision],
                )
            elif table == "state.churn_alerts":
                domain, _, score = item.partition("|")
                con.execute(
                    """
                    INSERT INTO state.churn_alerts
                    (alert_key, canonical_domain, health_score, first_alerted_as_of, last_seen_as_of)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    [item, domain, score, as_of, as_of],
                )
    finally:
        con.close()


def upsert_followup_tasks(tasks: pd.DataFrame, as_of: str, state_path: Path = STATE_DB_PATH) -> dict[str, int]:
    existing = known_ids("state.followup_tasks", "signal_id", state_path)
    created = 0
    skipped = 0
    con = _connect(state_path)
    try:
        for row in tasks.to_dict(orient="records"):
            signal_id = str(row.get("signal_id") or "")
            if not signal_id:
                continue
            if signal_id in existing:
                con.execute(
                    """
                    UPDATE state.followup_tasks
                    SET status = ?, last_seen_as_of = ?, salesforce_task_id = ?
                    WHERE signal_id = ?
                    """,
                    [
                        str(row.get("status") or ""),
                        as_of,
                        str(row.get("salesforce_task_id") or ""),
                        signal_id,
                    ],
                )
                skipped += 1
                continue
            con.execute(
                """
                INSERT INTO state.followup_tasks
                (signal_id, signal_key, status, owner, activity_date, salesforce_task_id,
                 dry_run, first_planned_as_of, last_seen_as_of)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    signal_id,
                    str(row.get("signal_key") or signal_id),
                    str(row.get("status") or ""),
                    str(row.get("owner") or ""),
                    str(row.get("activity_date") or ""),
                    str(row.get("salesforce_task_id") or ""),
                    bool(row.get("dry_run", True)),
                    as_of,
                    as_of,
                ],
            )
            created += 1
    finally:
        con.close()
    return {"created": created, "skipped": skipped, "existing": len(existing)}


def read_followup_state(state_path: Path = STATE_DB_PATH) -> pd.DataFrame:
    con = _connect(state_path, read_only=True)
    try:
        return con.execute("SELECT * FROM state.followup_tasks ORDER BY signal_id").df()
    finally:
        con.close()


def _duration_seconds(row: dict) -> float:
    if row.get("duration_seconds") is not None:
        return float(row["duration_seconds"])
    started = row.get("started_at")
    finished = row.get("finished_at")
    if isinstance(started, datetime) and isinstance(finished, datetime):
        return max(0.0, (finished - started).total_seconds())
    return 0.0


def _sum_build_field(build_rows: list[dict], field: str) -> int:
    return int(sum(int(build.get(field) or 0) for build in build_rows))


def record_daily_run(row: dict, build_rows: list[dict], state_path: Path = STATE_DB_PATH) -> None:
    con = _connect(state_path)
    try:
        con.execute(
            """
            INSERT INTO state.daily_runs
            (run_id, as_of, started_at, finished_at, status, dry_run, alerts, patches, errors, summary_json,
             duration_seconds, rows_in, rows_new, rows_changed, rows_skipped, error_details)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                row["run_id"],
                row["as_of"],
                row["started_at"],
                row["finished_at"],
                row["status"],
                bool(row.get("dry_run", True)),
                int(row.get("alerts") or 0),
                int(row.get("patches") or 0),
                row.get("errors") or "",
                json.dumps(row.get("summary") or {}, default=str),
                _duration_seconds(row),
                int(row.get("rows_in") or _sum_build_field(build_rows, "rows_in")),
                int(row.get("rows_new") or _sum_build_field(build_rows, "rows_new")),
                int(row.get("rows_changed") or _sum_build_field(build_rows, "rows_changed")),
                int(row.get("rows_skipped") or _sum_build_field(build_rows, "rows_skipped")),
                row.get("error_details") or "",
            ],
        )
        for build in build_rows:
            con.execute(
                """
                INSERT INTO state.build_stats
                (run_id, build_name, rows_in, rows_new, rows_changed, rows_skipped, alerts, patches,
                 status, duration_seconds, errors)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    row["run_id"],
                    build["build_name"],
                    int(build.get("rows_in") or 0),
                    int(build.get("rows_new") or 0),
                    int(build.get("rows_changed") or 0),
                    int(build.get("rows_skipped") or 0),
                    int(build.get("alerts") or 0),
                    int(build.get("patches") or 0),
                    build.get("status") or row.get("status") or "",
                    float(build.get("duration_seconds") or 0),
                    build.get("errors") or "",
                ],
            )
    finally:
        con.close()


def read_daily_runs(state_path: Path = STATE_DB_PATH) -> pd.DataFrame:
    path = Path(state_path)
    if not path.exists():
        return pd.DataFrame()
    con = duckdb.connect(str(path), read_only=True)
    try:
        tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'state'"
            ).fetchall()
        }
        if "daily_runs" not in tables:
            return pd.DataFrame()
        columns = _table_columns(con, "state", "daily_runs")
        extra = [
            name
            for name in (
                "duration_seconds",
                "rows_in",
                "rows_new",
                "rows_changed",
                "rows_skipped",
                "error_details",
            )
            if name in columns
        ]
        selected = [
            "run_id",
            "as_of",
            "started_at",
            "finished_at",
            "status",
            "dry_run",
            "alerts",
            "patches",
            "errors",
            "summary_json",
            *extra,
        ]
        return con.execute(
            f"""
            SELECT {", ".join(selected)}
            FROM state.daily_runs
            ORDER BY started_at, run_id
            """
        ).df()
    except duckdb.Error:
        return pd.DataFrame()
    finally:
        con.close()


def read_build_stats(state_path: Path = STATE_DB_PATH) -> pd.DataFrame:
    path = Path(state_path)
    if not path.exists():
        return pd.DataFrame()
    con = duckdb.connect(str(path), read_only=True)
    try:
        tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'state'"
            ).fetchall()
        }
        if "build_stats" not in tables:
            return pd.DataFrame()
        columns = _table_columns(con, "state", "build_stats")
        extra = [name for name in ("status", "duration_seconds", "errors") if name in columns]
        selected = [
            "run_id",
            "build_name",
            "rows_in",
            "rows_new",
            "rows_changed",
            "rows_skipped",
            "alerts",
            "patches",
            *extra,
        ]
        return con.execute(
            f"""
            SELECT {", ".join(selected)}
            FROM state.build_stats
            ORDER BY run_id, build_name
            """
        ).df()
    except duckdb.Error:
        return pd.DataFrame()
    finally:
        con.close()


def record_health_checks(run_id: str, checks: list[dict], state_path: Path = STATE_DB_PATH) -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    con = _connect(state_path)
    try:
        for check in checks:
            con.execute(
                """
                INSERT INTO state.health_checks
                (run_id, checked_at, check_name, status, severity, actual, warn_threshold,
                 fail_threshold, detail, runbook_anchor)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    run_id,
                    check.get("checked_at") or now,
                    check["name"],
                    check["status"],
                    check.get("severity") or "",
                    str(check.get("actual") if check.get("actual") is not None else ""),
                    str(check.get("warn_threshold") if check.get("warn_threshold") is not None else ""),
                    str(check.get("fail_threshold") if check.get("fail_threshold") is not None else ""),
                    check.get("detail") or "",
                    check.get("runbook_anchor") or "",
                ],
            )
    finally:
        con.close()


def read_health_checks(state_path: Path = STATE_DB_PATH, run_id: str = "") -> pd.DataFrame:
    path = Path(state_path)
    if not path.exists():
        return pd.DataFrame()
    con = duckdb.connect(str(path), read_only=True)
    try:
        tables = {
            row[0]
            for row in con.execute(
                "SELECT table_name FROM information_schema.tables WHERE table_schema = 'state'"
            ).fetchall()
        }
        if "health_checks" not in tables:
            return pd.DataFrame()
        if run_id:
            return con.execute(
                """
                SELECT run_id, checked_at, check_name, status, severity, actual, warn_threshold,
                       fail_threshold, detail, runbook_anchor
                FROM state.health_checks
                WHERE run_id = ?
                ORDER BY checked_at, check_name
                """,
                [run_id],
            ).df()
        latest = con.execute(
            "SELECT run_id FROM state.health_checks ORDER BY checked_at DESC, run_id DESC LIMIT 1"
        ).fetchall()
        if not latest:
            return pd.DataFrame()
        return con.execute(
            """
            SELECT run_id, checked_at, check_name, status, severity, actual, warn_threshold,
                   fail_threshold, detail, runbook_anchor
            FROM state.health_checks
            WHERE run_id = ?
            ORDER BY check_name
            """,
            [latest[0][0]],
        ).df()
    except duckdb.Error:
        return pd.DataFrame()
    finally:
        con.close()


def read_alert_state(state_path: Path = STATE_DB_PATH) -> pd.DataFrame:
    path = Path(state_path)
    if not path.exists():
        return pd.DataFrame()
    ensure_state_store(path)
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute(
            """
            SELECT fingerprint, status, first_seen_at, last_seen_at, last_alerted_at, run_id, detail
            FROM state.alert_state
            ORDER BY fingerprint
            """
        ).df()
    except duckdb.Error:
        return pd.DataFrame()
    finally:
        con.close()


def upsert_alert_state(row: dict, state_path: Path = STATE_DB_PATH) -> None:
    con = _connect(state_path)
    try:
        existing = con.execute(
            "SELECT fingerprint FROM state.alert_state WHERE fingerprint = ?",
            [row["fingerprint"]],
        ).fetchall()
        if existing:
            con.execute(
                """
                UPDATE state.alert_state
                SET status = ?, last_seen_at = ?, last_alerted_at = ?, run_id = ?, detail = ?
                WHERE fingerprint = ?
                """,
                [
                    row["status"],
                    row.get("last_seen_at"),
                    row.get("last_alerted_at"),
                    row.get("run_id") or "",
                    row.get("detail") or "",
                    row["fingerprint"],
                ],
            )
        else:
            con.execute(
                """
                INSERT INTO state.alert_state
                (fingerprint, status, first_seen_at, last_seen_at, last_alerted_at, run_id, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    row["fingerprint"],
                    row["status"],
                    row.get("first_seen_at"),
                    row.get("last_seen_at"),
                    row.get("last_alerted_at"),
                    row.get("run_id") or "",
                    row.get("detail") or "",
                ],
            )
    finally:
        con.close()


def append_alert_log(row: dict, state_path: Path = STATE_DB_PATH) -> None:
    con = _connect(state_path)
    try:
        con.execute(
            """
            INSERT INTO state.alert_log
            (alert_id, sent_at, fingerprint, kind, channel, destination, text, run_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                row["alert_id"],
                row["sent_at"],
                row["fingerprint"],
                row["kind"],
                row.get("channel") or "",
                row.get("destination") or "",
                row.get("text") or "",
                row.get("run_id") or "",
            ],
        )
    finally:
        con.close()


def read_alert_log(state_path: Path = STATE_DB_PATH) -> pd.DataFrame:
    path = Path(state_path)
    if not path.exists():
        return pd.DataFrame()
    ensure_state_store(path)
    con = duckdb.connect(str(path), read_only=True)
    try:
        return con.execute(
            """
            SELECT alert_id, sent_at, fingerprint, kind, channel, destination, text, run_id
            FROM state.alert_log
            ORDER BY sent_at, alert_id
            """
        ).df()
    except duckdb.Error:
        return pd.DataFrame()
    finally:
        con.close()


def last_successful_run(state_path: Path = STATE_DB_PATH) -> dict | None:
    runs = read_daily_runs(state_path)
    if runs.empty:
        return None
    success = runs[runs["status"].astype(str) == "success"]
    if success.empty:
        return None
    row = success.sort_values(["finished_at", "run_id"]).iloc[-1]
    return row.to_dict()


def trailing_row_counts(state_path: Path = STATE_DB_PATH, limit: int = 7, exclude_run_id: str = "") -> list[int]:
    runs = read_daily_runs(state_path)
    if runs.empty:
        return []
    success = runs[runs["status"].astype(str) == "success"]
    if exclude_run_id:
        success = success[success["run_id"].astype(str) != exclude_run_id]
    if success.empty:
        return []
    if "rows_in" not in success.columns:
        stats = read_build_stats(state_path)
        if stats.empty:
            return []
        totals = stats.groupby("run_id", as_index=False)["rows_in"].sum()
        success = success.merge(totals, on="run_id", how="left")
    values = [int(value) for value in success.sort_values(["finished_at", "run_id"])["rows_in"].fillna(0).tolist()]
    if limit > 0:
        values = values[-limit:]
    return values


def state_store_ready(state_path: Path = STATE_DB_PATH) -> bool:
    path = Path(state_path)
    if not path.exists():
        return False
    runs = read_daily_runs(path)
    return not runs.empty


def parse_as_of_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value)[:10])
