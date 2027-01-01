"""Daily runner: generate the feed, run the four builds, and record history."""

from __future__ import annotations

import json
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
from wardline.generate_daily import generate_day
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb, reload_raw_into_duckdb
from wardline.quality import run_daily_quality_gates, run_quality_gates
from wardline.salesforce_tasks import sync_p1_followup_tasks
from wardline.state import ensure_state_store, record_daily_run, upsert_followup_tasks


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _build_row(name: str, summary: dict) -> dict:
    return {
        "build_name": name,
        "rows_in": int(summary.get("rows_in") or summary.get("total_raw_rows") or summary.get("source_units") or 0),
        "rows_new": int(summary.get("rows_new") or 0),
        "rows_changed": int(summary.get("rows_changed") or 0),
        "rows_skipped": int(summary.get("rows_skipped") or 0),
        "alerts": int(summary.get("alerts") or summary.get("new_slack_alerts") or 0),
        "patches": int(summary.get("patches") or summary.get("new_patches") or 0),
    }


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
) -> dict:
    as_of_date = parse_as_of(as_of)
    started = _now()
    run_id = str(uuid.uuid4())
    ensure_state_store(state_path)
    errors: list[str] = []
    build_rows: list[dict] = []
    summaries: dict[str, dict] = {}
    status = "success"
    alerts = 0
    patches = 0

    try:
        if not (raw_dir / "inbound_signups.csv").exists():
            generate_pack(raw_dir, seed=seed)
            load_raw_into_duckdb(raw_dir, db_path)
        feed = generate_day(raw_dir, as_of=as_of_date, seed=seed)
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
            summaries[name] = summary
            row = _build_row(name, summary)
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
        }
        if not quality["passed"]:
            raise RuntimeError("quality gates failed")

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
    except Exception as exc:  # noqa: BLE001
        status = "failed"
        errors.append(f"{type(exc).__name__}: {exc}")
        errors.append(traceback.format_exc())

    finished = _now()
    row = {
        "run_id": run_id,
        "as_of": as_of_date.isoformat(),
        "started_at": started,
        "finished_at": finished,
        "status": status,
        "dry_run": dry_run,
        "alerts": alerts,
        "patches": patches,
        "errors": "; ".join(errors[:1]),
        "summary": {
            "builds": summaries,
            "build_rows": build_rows,
            "errors": errors,
            "synthetic": True,
        },
    }
    record_daily_run(row, build_rows, state_path)
    return row


def format_run_summary(row: dict) -> str:
    summary = row.get("summary") or {}
    lines = [
        "Wardline daily run. Synthetic data only.",
        f"  run_id: {row['run_id']}",
        f"  as_of: {row['as_of']}",
        f"  status: {row['status']}",
        f"  dry_run: {row.get('dry_run', True)}",
        f"  alerts: {row.get('alerts', 0)}",
        f"  patches: {row.get('patches', 0)}",
    ]
    if row.get("errors"):
        lines.append(f"  errors: {row['errors']}")
    for build in summary.get("build_rows") or []:
        lines.append(
            f"  {build['build_name']}: in {build['rows_in']} new {build['rows_new']} "
            f"changed {build['rows_changed']} skipped {build['rows_skipped']} "
            f"alerts {build['alerts']} patches {build['patches']}"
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
    return "\n".join(lines)


def write_run_summary(row: dict, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(row, indent=2, default=str) + "\n", encoding="utf-8")
    return path
