"""Daily runner: generate the feed, run the four builds, and record history."""

from __future__ import annotations

import json
import time
import traceback
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

from pipelines.build1.run import run_build1
from pipelines.build2.run import run_build2
from pipelines.build3.run import run_build3
from pipelines.build4.run import run_build4
from wardline.config import (
    AS_OF_DATE,
    DUCKDB_PATH,
    PROCESSED_DIR,
    RAW_DIR,
    REFERENCE_DIR,
    SEED,
    STATE_DB_PATH,
)
from wardline.followup import (
    build_escalation_alerts,
    parse_as_of,
    read_followup_tasks,
    write_escalation_alerts,
)
from wardline.generate_daily import generate_day, partner_filename
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb, reload_raw_into_duckdb
from wardline.monitor import health_exit_code, monitor_run
from wardline.quality import run_daily_quality_gates, run_quality_gates
from wardline.salesforce_tasks import sync_p1_followup_tasks
from wardline.state import ensure_state_store, record_daily_run, upsert_followup_tasks
from wardline.sync_log import append_sync_log

SIMULATE_FAILURES = ("missing-day-file", "sync-error")


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _build_row(name: str, summary: dict, *, status: str, duration_seconds: float, errors: str = "") -> dict:
    return {
        "build_name": name,
        "rows_in": int(summary.get("rows_in") or summary.get("total_raw_rows") or summary.get("source_units") or 0),
        "rows_new": int(summary.get("rows_new") or 0),
        "rows_changed": int(summary.get("rows_changed") or 0),
        "rows_skipped": int(summary.get("rows_skipped") or 0),
        "alerts": int(summary.get("alerts") or summary.get("new_slack_alerts") or 0),
        "patches": int(summary.get("patches") or summary.get("new_patches") or 0),
        "status": status,
        "duration_seconds": round(duration_seconds, 3),
        "errors": errors,
    }


def _sum_rows(build_rows: list[dict], field: str) -> int:
    return int(sum(int(row.get(field) or 0) for row in build_rows))


def run_daily(
    as_of: date | str,
    *,
    dry_run: bool = True,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    state_path: Path = STATE_DB_PATH,
    seed: int = SEED,
    fail_build: str = "",
    simulate_failure: str = "",
    monitor: bool = True,
    now: datetime | None = None,
) -> dict:
    as_of_date = parse_as_of(as_of)
    started = now or _now()
    run_id = str(uuid.uuid4())
    ensure_state_store(state_path)
    errors: list[str] = []
    error_details = ""
    build_rows: list[dict] = []
    summaries: dict[str, dict] = {}
    status = "success"
    alerts = 0
    patches = 0
    restored_file: tuple[Path, bytes] | None = None

    try:
        if simulate_failure and simulate_failure not in SIMULATE_FAILURES:
            raise ValueError(f"simulate_failure must be one of {SIMULATE_FAILURES}")
        if not (raw_dir / "inbound_signups.csv").exists():
            generate_pack(raw_dir, seed=seed)
            load_raw_into_duckdb(raw_dir, db_path)
        feed = generate_day(raw_dir, as_of=as_of_date, seed=seed)
        if simulate_failure == "missing-day-file":
            missing = raw_dir / partner_filename(as_of_date)
            if missing.exists():
                restored_file = (missing, missing.read_bytes())
                missing.unlink()
            raise RuntimeError(f"missing day file: {missing.name}")
        if db_path.exists():
            reload_raw_into_duckdb(raw_dir, db_path)
        else:
            load_raw_into_duckdb(raw_dir, db_path)

        runners = (
            ("build1", run_build1),
            ("build2", run_build2),
            ("build3", run_build3),
            ("build4", run_build4),
        )
        for name, runner in runners:
            if fail_build == name:
                raise RuntimeError(f"forced failure in {name}")
            build_started = time.perf_counter()
            summary = runner(
                raw_dir=raw_dir,
                processed_dir=processed_dir,
                reference_dir=reference_dir,
                db_path=db_path,
                load_warehouse=True,
                incremental=True,
                as_of=as_of_date,
                state_path=state_path,
            )
            duration = time.perf_counter() - build_started
            summaries[name] = summary
            row = _build_row(name, summary, status="success", duration_seconds=duration)
            build_rows.append(row)
            alerts += row["alerts"]
            patches += row["patches"]

        inbound_count = int(summaries["build1"].get("total_raw_rows") or 0)
        if as_of_date == AS_OF_DATE and inbound_count == 520:
            quality = run_quality_gates(processed_dir=processed_dir, raw_dir=raw_dir)
        else:
            quality = run_daily_quality_gates(processed_dir=processed_dir, raw_dir=raw_dir, as_of=as_of_date)
        summaries["quality"] = {
            "passed": quality["passed"],
            "gate_count": quality["gate_count"],
            "failed_count": quality["failed_count"],
            "scope": quality.get("scope") or "",
        }
        if not quality["passed"]:
            raise RuntimeError("quality gates failed")

        if simulate_failure == "sync-error":
            append_sync_log(
                system="salesforce",
                object_name="Account",
                record_id="simulated",
                fields_changed={"Contract_Value__c": "0"},
                result="failed",
                detail="simulated sync error",
                db_path=db_path,
                run_id=run_id,
                retryable=True,
            )

        task_summary = sync_p1_followup_tasks(
            apply=False,
            processed_dir=processed_dir,
            raw_dir=raw_dir,
            reference_dir=reference_dir,
            db_path=db_path,
        )
        tasks = read_followup_tasks(processed_dir)
        task_state = upsert_followup_tasks(tasks, as_of_date.isoformat(), state_path)
        summaries["followup"] = {**task_summary, **{f"state_{key}": value for key, value in task_state.items()}}

        escalation = build_escalation_alerts(tasks, as_of=as_of_date, reference_dir=reference_dir)
        write_escalation_alerts(processed_dir / "build2_sla_escalations.json", escalation)
        summaries["sla_escalation"] = {"overdue": len(escalation), "dry_run": True}
        summaries["feed"] = feed
        summaries["dry_run"] = dry_run
        summaries["simulate_failure"] = simulate_failure
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        errors.append(f"{type(exc).__name__}: {exc}")
        error_details = traceback.format_exc()
        errors.append(error_details)
    finally:
        if restored_file is not None:
            path, content = restored_file
            path.write_bytes(content)

    finished = _now() if now is None else now
    duration_seconds = max(0.0, (finished - started).total_seconds())
    row = {
        "run_id": run_id,
        "as_of": as_of_date.isoformat(),
        "started_at": started,
        "finished_at": finished,
        "duration_seconds": round(duration_seconds, 3),
        "status": status,
        "dry_run": dry_run,
        "alerts": alerts,
        "patches": patches,
        "rows_in": _sum_rows(build_rows, "rows_in"),
        "rows_new": _sum_rows(build_rows, "rows_new"),
        "rows_changed": _sum_rows(build_rows, "rows_changed"),
        "rows_skipped": _sum_rows(build_rows, "rows_skipped"),
        "errors": "; ".join(errors[:1]),
        "error_details": error_details,
        "summary": {
            "builds": summaries,
            "build_rows": build_rows,
            "errors": errors,
            "synthetic": True,
        },
    }
    record_daily_run(row, build_rows, state_path)
    if monitor:
        health = monitor_run(
            row,
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            db_path=db_path,
            state_path=state_path,
            now=now,
        )
        row["health"] = health
        row["exit_code"] = health_exit_code(row, health)
    else:
        row["exit_code"] = 0 if status == "success" else 1
    return row


def format_run_summary(row: dict) -> str:
    summary = row.get("summary") or {}
    lines = [
        "Wardline daily run. Synthetic data only.",
        f"  run_id: {row['run_id']}",
        f"  as_of: {row['as_of']}",
        f"  status: {row['status']}",
        f"  dry_run: {row.get('dry_run', True)}",
        f"  duration_seconds: {row.get('duration_seconds', 0)}",
        f"  rows_in: {row.get('rows_in', 0)}",
        f"  rows_new: {row.get('rows_new', 0)}",
        f"  rows_changed: {row.get('rows_changed', 0)}",
        f"  rows_skipped: {row.get('rows_skipped', 0)}",
        f"  alerts: {row.get('alerts', 0)}",
        f"  patches: {row.get('patches', 0)}",
    ]
    if row.get("errors"):
        lines.append(f"  errors: {row['errors']}")
    for build in summary.get("build_rows") or []:
        lines.append(
            f"  {build['build_name']}: in {build['rows_in']} new {build['rows_new']} "
            f"changed {build['rows_changed']} skipped {build['rows_skipped']} "
            f"alerts {build['alerts']} patches {build['patches']} "
            f"status {build.get('status', '')} duration {build.get('duration_seconds', 0)}"
        )
    followup = (summary.get("builds") or {}).get("followup") or {}
    if followup:
        lines.append(
            f"  follow-up tasks: planned {followup.get('planned_tasks', 0)} "
            f"new {followup.get('state_created', 0)} skipped {followup.get('state_skipped', 0)}"
        )
    sla = (summary.get("builds") or {}).get("sla_escalation") or {}
    if sla:
        lines.append(f"  SLA escalation: {sla.get('overdue', 0)} overdue")
    health = row.get("health") or {}
    if health:
        lines.append(health.get("formatted") or "")
        for item in (health.get("alerts") or {}).get("sent") or []:
            lines.append("Alert:")
            lines.append(str(item.get("text") or ""))
    return "\n".join(line for line in lines if line is not None)


def write_run_summary(row: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row, indent=2, default=str) + "\n", encoding="utf-8")
    return path
