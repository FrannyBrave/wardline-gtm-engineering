from __future__ import annotations

import json
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from wardline.alerts import process_alerts
from wardline.config import AS_OF_DATE, REFERENCE_DIR
from wardline.daily_run import run_daily
from wardline.generator import generate_pack
from wardline.health import (
    evaluate_crm_match_rate,
    evaluate_data_freshness,
    evaluate_health_checks,
    evaluate_row_count_anomaly,
    evaluate_sync_failure_rate,
    load_health_config,
    run_health_checks,
)
from wardline.load_duckdb import load_raw_into_duckdb
from wardline.monitor import health_exit_code
from wardline.state import read_daily_runs, read_health_checks, record_daily_run

REPO = Path(__file__).resolve().parents[1]


def _workspace(tmp_path: Path) -> dict[str, Path]:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"
    state_path = tmp_path / "state" / "wardline_state.duckdb"
    raw_dir.mkdir()
    processed_dir.mkdir()
    reference_dir.mkdir()
    for path in REFERENCE_DIR.glob("*"):
        if path.is_file():
            shutil.copy(path, reference_dir / path.name)
    generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)
    return {
        "raw_dir": raw_dir,
        "processed_dir": processed_dir,
        "reference_dir": reference_dir,
        "db_path": db_path,
        "state_path": state_path,
    }


def _metrics(**overrides):
    base = {
        "now": datetime(2027, 1, 1, 12, 0, 0),
        "as_of": date(2026, 12, 22),
        "last_success_at": datetime(2027, 1, 1, 11, 0, 0),
        "newest_source": date(2026, 12, 22),
        "rows_in": 2200,
        "trailing_rows": [2180, 2190, 2210],
        "crm_match_rate": 0.96,
        "stale_approval_count": 0,
        "overdue_followup_count": 0,
        "sync_failure_rate": 0.0,
        "sync_failed": 0,
        "sync_total": 0,
    }
    base.update(overrides)
    return base


def _status(report_or_checks, name: str) -> str:
    checks = report_or_checks["checks"] if isinstance(report_or_checks, dict) else report_or_checks
    match = [check for check in checks if check["name"] == name]
    assert match, name
    return match[0]["status"]


def test_health_config_has_thresholds_and_severity() -> None:
    config = load_health_config()
    assert config["slack_channel"]
    for name in (
        "data_freshness",
        "row_count_anomaly",
        "crm_match_rate",
        "stale_approval_count",
        "overdue_followup_count",
        "sync_failure_rate",
    ):
        spec = config["checks"][name]
        assert spec["severity"] in {"warn", "fail"}
        assert spec["runbook_anchor"]


def test_data_freshness_pass_warn_fail() -> None:
    spec = load_health_config()["checks"]["data_freshness"]
    now = datetime(2027, 1, 1, 12, 0, 0)
    as_of = date(2026, 12, 22)
    passed = evaluate_data_freshness(
        spec=spec, now=now, as_of=as_of, last_success_at=now - timedelta(hours=2), newest_source=as_of
    )
    warned = evaluate_data_freshness(
        spec=spec, now=now, as_of=as_of, last_success_at=now - timedelta(hours=21), newest_source=as_of
    )
    failed = evaluate_data_freshness(
        spec=spec, now=now, as_of=as_of, last_success_at=now - timedelta(hours=27), newest_source=as_of
    )
    assert passed["status"] == "pass"
    assert warned["status"] == "warn"
    assert failed["status"] == "fail"


def test_row_count_anomaly_pass_warn_fail() -> None:
    spec = load_health_config()["checks"]["row_count_anomaly"]
    trailing = [100, 100, 100]
    assert evaluate_row_count_anomaly(spec=spec, current_rows=105, trailing=trailing)["status"] == "pass"
    assert evaluate_row_count_anomaly(spec=spec, current_rows=130, trailing=trailing)["status"] == "warn"
    assert evaluate_row_count_anomaly(spec=spec, current_rows=160, trailing=trailing)["status"] == "fail"


def test_crm_match_rate_pass_warn_fail() -> None:
    spec = load_health_config()["checks"]["crm_match_rate"]
    assert evaluate_crm_match_rate(spec=spec, rate=0.96)["status"] == "pass"
    assert evaluate_crm_match_rate(spec=spec, rate=0.80)["status"] == "warn"
    assert evaluate_crm_match_rate(spec=spec, rate=0.50)["status"] == "fail"


def test_stale_approval_count_pass_warn_fail() -> None:
    checks = evaluate_health_checks(_metrics(stale_approval_count=0))
    assert _status(checks, "stale_approval_count") == "pass"
    checks = evaluate_health_checks(_metrics(stale_approval_count=1))
    assert _status(checks, "stale_approval_count") == "warn"
    checks = evaluate_health_checks(_metrics(stale_approval_count=5))
    assert _status(checks, "stale_approval_count") == "fail"


def test_overdue_followup_count_pass_warn_fail() -> None:
    checks = evaluate_health_checks(_metrics(overdue_followup_count=0))
    assert _status(checks, "overdue_followup_count") == "pass"
    checks = evaluate_health_checks(_metrics(overdue_followup_count=3))
    assert _status(checks, "overdue_followup_count") == "warn"
    checks = evaluate_health_checks(_metrics(overdue_followup_count=500))
    assert _status(checks, "overdue_followup_count") == "fail"


def test_sync_failure_rate_pass_warn_fail() -> None:
    spec = load_health_config()["checks"]["sync_failure_rate"]
    assert evaluate_sync_failure_rate(spec=spec, rate=0.0, failed=0, total=10)["status"] == "pass"
    assert evaluate_sync_failure_rate(spec=spec, rate=0.10, failed=1, total=10)["status"] == "warn"
    assert evaluate_sync_failure_rate(spec=spec, rate=0.25, failed=1, total=4)["status"] == "fail"


def test_alert_dedupe_and_recovery(tmp_path: Path) -> None:
    state_path = tmp_path / "wardline_state.duckdb"
    alerts_path = tmp_path / "alerts.jsonl"
    config = load_health_config()
    failed_report = {
        "run_id": "run-1",
        "checks": [
            {
                "name": "sync_failure_rate",
                "status": "fail",
                "detail": "sync failed",
                "runbook_anchor": "a-salesforce-or-hubspot-sync-failure",
            }
        ],
        "staleness": {"stale": False, "hours": 26},
    }
    first = process_alerts(
        run_row={"run_id": "run-1", "status": "success"},
        health_report=failed_report,
        state_path=state_path,
        config=config,
        alerts_path=alerts_path,
    )
    second = process_alerts(
        run_row={"run_id": "run-2", "status": "success"},
        health_report=failed_report,
        state_path=state_path,
        config=config,
        alerts_path=alerts_path,
    )
    recovered_report = {
        "run_id": "run-3",
        "checks": [
            {
                "name": "sync_failure_rate",
                "status": "pass",
                "detail": "sync ok",
                "runbook_anchor": "a-salesforce-or-hubspot-sync-failure",
            }
        ],
        "staleness": {"stale": False, "hours": 26},
    }
    third = process_alerts(
        run_row={"run_id": "run-3", "status": "success"},
        health_report=recovered_report,
        state_path=state_path,
        config=config,
        alerts_path=alerts_path,
    )
    assert first["new_problems"] == ["check:sync_failure_rate"]
    assert second["new_problems"] == []
    assert second["deduped"] == ["check:sync_failure_rate"]
    assert third["recovered"] == ["check:sync_failure_rate"]
    lines = alerts_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    assert "pipeline alert" in json.loads(lines[0])["text"]
    assert "pipeline recovered" in json.loads(lines[1])["text"]


def test_no_slack_config_writes_local_file(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "")
    monkeypatch.setenv("SLACK_BOT_TOKEN", "")
    alerts_path = tmp_path / "local_alerts.jsonl"
    result = process_alerts(
        run_row={"run_id": "run-local", "status": "failed", "errors": "missing day file"},
        health_report={"run_id": "run-local", "checks": [], "staleness": {"stale": False}},
        state_path=tmp_path / "wardline_state.duckdb",
        alerts_path=alerts_path,
    )
    assert result["slack_configured"] is False
    assert result["destination"] == "local"
    payload = json.loads(alerts_path.read_text(encoding="utf-8").splitlines()[0])
    assert payload["destination"] == "local"
    assert "run-local" in payload["text"]
    assert "docs/runbook.md" in payload["text"]
    assert "SLACK_WEBHOOK" not in payload["text"]


def test_twenty_six_hour_staleness_alert(tmp_path: Path) -> None:
    state_path = tmp_path / "wardline_state.duckdb"
    old = datetime(2026, 12, 30, 8, 0, 0)
    record_daily_run(
        {
            "run_id": "old-success",
            "as_of": "2026-12-22",
            "started_at": old,
            "finished_at": old,
            "status": "success",
            "dry_run": True,
            "alerts": 0,
            "patches": 0,
            "errors": "",
            "summary": {},
        },
        [],
        state_path,
    )
    report = run_health_checks(
        as_of=AS_OF_DATE,
        now=datetime(2027, 1, 1, 12, 0, 0),
        raw_dir=tmp_path,
        processed_dir=tmp_path,
        state_path=state_path,
        metrics=_metrics(
            now=datetime(2027, 1, 1, 12, 0, 0),
            last_success_at=old,
            newest_source=date(2026, 12, 22),
        ),
    )
    assert report["staleness"]["stale"] is True
    alerts_path = tmp_path / "alerts.jsonl"
    result = process_alerts(
        run_row={"run_id": "check-1", "status": "success"},
        health_report=report,
        state_path=state_path,
        alerts_path=alerts_path,
        now=datetime(2027, 1, 1, 12, 0, 0),
    )
    assert "no_successful_run_26h" in result["new_problems"]
    text = alerts_path.read_text(encoding="utf-8")
    assert "26 hours" in text
    assert "a-data-freshness-alert" in text


def test_workflow_fails_on_fail_level_check() -> None:
    path = REPO / ".github" / "workflows" / "daily-run.yml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    steps = payload["jobs"]["daily"]["steps"]
    run_steps = [step.get("run", "") for step in steps]
    assert any("scripts/run_daily.py" in run for run in run_steps)
    daily_step = next(step for step in steps if "scripts/run_daily.py" in str(step.get("run", "")))
    assert daily_step.get("continue-on-error") is not True
    row = {"status": "success"}
    report = {"fail_count": 1, "staleness": {"stale": False}}
    assert health_exit_code(row, report) == 1
    assert health_exit_code({"status": "success"}, {"fail_count": 0, "staleness": {"stale": False}}) == 0


def test_simulated_failure_produces_alert_with_runbook_link(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    row = run_daily(
        AS_OF_DATE,
        dry_run=True,
        raw_dir=paths["raw_dir"],
        processed_dir=paths["processed_dir"],
        reference_dir=paths["reference_dir"],
        db_path=paths["db_path"],
        state_path=paths["state_path"],
        simulate_failure="missing-day-file",
    )
    assert row["status"] == "failed"
    assert row["exit_code"] == 1
    alerts = (row.get("health") or {}).get("alerts") or {}
    sent = alerts.get("sent") or []
    assert sent
    text = sent[0]["text"]
    assert row["run_id"] in text
    assert "docs/runbook.md" in text
    assert "a-failed-daily-run" in text
    history = read_daily_runs(paths["state_path"])
    assert history.iloc[-1]["status"] == "failed"
    assert float(history.iloc[-1]["duration_seconds"]) >= 0
    checks = read_health_checks(paths["state_path"], run_id=row["run_id"])
    assert not checks.empty
    restored = paths["raw_dir"] / "partner_risk_weekly_2026-12-21.csv"
    assert restored.exists()


def test_successful_daily_run_records_health(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    row = run_daily(
        AS_OF_DATE,
        dry_run=True,
        raw_dir=paths["raw_dir"],
        processed_dir=paths["processed_dir"],
        reference_dir=paths["reference_dir"],
        db_path=paths["db_path"],
        state_path=paths["state_path"],
    )
    assert row["status"] == "success", row.get("errors")
    assert row["health"]["fail_count"] == 0, row["health"]
    history = read_daily_runs(paths["state_path"])
    assert int(history.iloc[-1]["rows_in"]) > 0
