"""Run health checks and alerts after a daily pipeline run."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from wardline.alerts import process_alerts
from wardline.config import (
    HEALTH_REPORT_PATH,
    HEALTH_SUMMARY_PATH,
    PROCESSED_DIR,
    RAW_DIR,
    STATE_DB_PATH,
)
from wardline.health import (
    format_health_report,
    health_summary_markdown,
    load_health_config,
    run_health_checks,
    write_health_report,
)
from wardline.state import record_health_checks


def monitor_run(
    run_row: dict[str, Any],
    *,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path | None = None,
    state_path: Path = STATE_DB_PATH,
    now: datetime | None = None,
    report_path: Path | None = None,
    summary_path: Path | None = None,
    alerts_path: Path | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = config or load_health_config()
    report = run_health_checks(
        as_of=run_row.get("as_of"),
        now=now,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        db_path=db_path,
        state_path=state_path,
        run_row=run_row,
        config=payload,
    )
    record_health_checks(str(run_row.get("run_id") or ""), report["checks"], state_path)
    alerts = process_alerts(
        run_row=run_row,
        health_report=report,
        state_path=state_path,
        config=payload,
        alerts_path=alerts_path,
        now=now,
    )
    report["alerts"] = alerts
    report_file = Path(report_path or (processed_dir / HEALTH_REPORT_PATH.name))
    summary_file = Path(summary_path or (processed_dir / HEALTH_SUMMARY_PATH.name))
    write_health_report(report, report_file)
    markdown = health_summary_markdown(report, payload)
    summary_file.parent.mkdir(parents=True, exist_ok=True)
    summary_file.write_text(markdown, encoding="utf-8")
    github_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if github_summary:
        with Path(github_summary).open("a", encoding="utf-8") as handle:
            handle.write(markdown)
            for item in alerts.get("sent") or []:
                handle.write("\n```\n")
                handle.write(str(item.get("text") or ""))
                handle.write("\n```\n")
    report["report_path"] = str(report_file)
    report["summary_path"] = str(summary_file)
    report["formatted"] = format_health_report(report, payload)
    return report


def health_exit_code(run_row: dict[str, Any], report: dict[str, Any]) -> int:
    if str(run_row.get("status") or "") != "success":
        return 1
    if int(report.get("fail_count") or 0) > 0:
        return 1
    if (report.get("staleness") or {}).get("stale"):
        return 1
    return 0
