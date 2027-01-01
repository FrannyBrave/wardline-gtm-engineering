"""Any-day health checks. Day 0 quality gates still use the fixed synthetic totals."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

from wardline.config import (
    AS_OF_DATE,
    HEALTH_CHECKS_PATH,
    PROCESSED_DIR,
    RAW_DIR,
    STATE_DB_PATH,
)
from wardline.followup import overdue_tasks, parse_as_of, read_followup_tasks
from wardline.state import last_successful_run, trailing_row_counts
from wardline.sync_log import read_sync_log

DEFAULT_CONFIG: dict[str, Any] = {
    "slack_channel": "#gtm-pipeline-health",
    "runbook_url": "https://github.com/FrannyBrave/wardline-gtm-engineering/blob/main/docs/runbook.md",
    "alerts_file": "data/processed/health_alerts.jsonl",
    "staleness_hours": 26,
    "checks": {
        "data_freshness": {
            "severity": "fail",
            "last_success_warn_hours": 20,
            "last_success_fail_hours": 26,
            "source_warn_days": 1,
            "source_fail_days": 2,
            "runbook_anchor": "a-data-freshness-alert",
        },
        "row_count_anomaly": {
            "severity": "fail",
            "warn_pct": 25,
            "fail_pct": 50,
            "trailing_runs": 7,
            "min_history": 2,
            "runbook_anchor": "a-failed-daily-run",
        },
        "crm_match_rate": {
            "severity": "fail",
            "warn_below": 0.90,
            "fail_below": 0.70,
            "runbook_anchor": "a-salesforce-or-hubspot-sync-failure",
        },
        "stale_approval_count": {
            "severity": "fail",
            "warn_above": 0,
            "fail_above": 5,
            "runbook_anchor": "a-stale-approval",
        },
        "overdue_followup_count": {
            "severity": "fail",
            "warn_above": 0,
            "fail_above": 500,
            "runbook_anchor": "overdue-follow-up-tasks",
        },
        "sync_failure_rate": {
            "severity": "fail",
            "warn_above": 0.05,
            "fail_above": 0.20,
            "runbook_anchor": "a-salesforce-or-hubspot-sync-failure",
        },
    },
}

CHECK_ORDER = (
    "data_freshness",
    "row_count_anomaly",
    "crm_match_rate",
    "stale_approval_count",
    "overdue_followup_count",
    "sync_failure_rate",
)

SYNC_FAILURE_RESULTS = frozenset({"failed", "mismatch"})


def load_health_config(path: Path | None = None) -> dict[str, Any]:
    config_path = Path(path or HEALTH_CHECKS_PATH)
    payload = json.loads(json.dumps(DEFAULT_CONFIG))
    if not config_path.exists():
        return payload
    loaded = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    payload.update({key: value for key, value in loaded.items() if key != "checks"})
    checks = payload.setdefault("checks", {})
    for name, values in (loaded.get("checks") or {}).items():
        current = dict(checks.get(name) or {})
        current.update(values or {})
        checks[name] = current
    return payload


def runbook_link(config: dict[str, Any], anchor: str) -> str:
    base = str(config.get("runbook_url") or DEFAULT_CONFIG["runbook_url"]).rstrip("/")
    if not anchor:
        return base
    return f"{base}#{anchor}"


def _now(value: datetime | None = None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc).replace(tzinfo=None)
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _as_datetime(value: object) -> datetime | None:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo else value
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day)
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    if isinstance(parsed, pd.Timestamp):
        return parsed.to_pydatetime().replace(tzinfo=None)
    return None


def _status_high(actual: float, warn_at: float, fail_at: float) -> str:
    if actual >= fail_at:
        return "fail"
    if actual >= warn_at:
        return "warn"
    return "pass"


def _status_low(actual: float, warn_below: float, fail_below: float) -> str:
    if actual < fail_below:
        return "fail"
    if actual < warn_below:
        return "warn"
    return "pass"


def _check(
    name: str,
    status: str,
    actual: object,
    detail: str,
    spec: dict[str, Any],
    warn_threshold: object,
    fail_threshold: object,
) -> dict[str, Any]:
    return {
        "name": name,
        "status": status,
        "severity": spec.get("severity") or "fail",
        "actual": actual,
        "warn_threshold": warn_threshold,
        "fail_threshold": fail_threshold,
        "detail": detail,
        "runbook_anchor": spec.get("runbook_anchor") or "",
    }


def newest_source_record(raw_dir: Path = RAW_DIR) -> date | None:
    dates: list[date] = []
    inbound_path = raw_dir / "inbound_signups.csv"
    if inbound_path.exists():
        inbound = pd.read_csv(inbound_path)
        if not inbound.empty and "created_at" in inbound.columns:
            parsed = pd.to_datetime(inbound["created_at"], errors="coerce").max()
            if pd.notna(parsed):
                dates.append(parsed.date())
    usage_path = raw_dir / "snowflake_usage_daily.csv"
    if usage_path.exists():
        usage = pd.read_csv(usage_path)
        if not usage.empty and "usage_date" in usage.columns:
            parsed = pd.to_datetime(usage["usage_date"], errors="coerce").max()
            if pd.notna(parsed):
                dates.append(parsed.date())
    tickets_path = raw_dir / "zendesk_tickets.csv"
    if tickets_path.exists():
        tickets = pd.read_csv(tickets_path)
        if not tickets.empty and "created_at" in tickets.columns:
            parsed = pd.to_datetime(tickets["created_at"], errors="coerce").max()
            if pd.notna(parsed):
                dates.append(parsed.date())
    for path in sorted(raw_dir.glob("partner_risk_*.csv")):
        stamp = path.stem.split("_")[-1]
        try:
            dates.append(date.fromisoformat(stamp))
        except ValueError:
            continue
    return max(dates) if dates else None


def crm_match_rate(processed_dir: Path = PROCESSED_DIR) -> float | None:
    path = processed_dir / "build3_crm_reconciliation.csv"
    if not path.exists():
        return None
    frame = pd.read_csv(path)
    if frame.empty:
        return 0.0
    companies = frame[frame["record_type"].astype(str).isin(["account", "salesforce_account", "hubspot_company"])]
    if companies.empty:
        companies = frame
    matched = companies["record_type"].astype(str) == "account"
    return float(matched.sum()) / float(len(companies))


def stale_approval_count(db_path: Path | None = None) -> int:
    from wardline.demo import stale_patches

    try:
        stale = stale_patches(db_path) if db_path is not None else stale_patches()
    except Exception:  # noqa: BLE001
        return 0
    return int(len(stale))


def overdue_followup_count(processed_dir: Path = PROCESSED_DIR, as_of: date | None = None) -> int:
    tasks = read_followup_tasks(processed_dir)
    return len(overdue_tasks(tasks, as_of=as_of or AS_OF_DATE))


def sync_failure_rate(db_path: Path | None = None, state_path: Path = STATE_DB_PATH) -> tuple[float, int, int]:
    try:
        log = read_sync_log(db_path or state_path)
    except Exception:  # noqa: BLE001
        return 0.0, 0, 0
    if log.empty:
        return 0.0, 0, 0
    total = int(len(log))
    failed = int(log["result"].astype(str).isin(SYNC_FAILURE_RESULTS).sum())
    return (failed / total) if total else 0.0, failed, total


def evaluate_data_freshness(
    *,
    spec: dict[str, Any],
    now: datetime,
    as_of: date,
    last_success_at: datetime | None,
    newest_source: date | None,
) -> dict[str, Any]:
    warn_hours = float(spec.get("last_success_warn_hours") or 20)
    fail_hours = float(spec.get("last_success_fail_hours") or 26)
    warn_days = float(spec.get("source_warn_days") or 1)
    fail_days = float(spec.get("source_fail_days") or 2)
    if last_success_at is None:
        success_hours = fail_hours
        success_status = "fail"
        success_detail = "no successful run recorded"
    else:
        success_hours = max(0.0, (now - last_success_at).total_seconds() / 3600.0)
        success_status = _status_high(success_hours, warn_hours, fail_hours)
        success_detail = f"last successful run {success_hours:.1f} hours ago"
    if newest_source is None:
        source_age = fail_days
        source_status = "fail"
        source_detail = "no source record date found"
    else:
        source_age = float((as_of - newest_source).days)
        if source_age < 0:
            source_age = 0.0
        source_status = _status_high(source_age, warn_days, fail_days)
        source_detail = f"newest source record {newest_source.isoformat()} is {int(source_age)} day(s) before as-of"
    rank = {"pass": 0, "warn": 1, "fail": 2}
    status = success_status if rank[success_status] >= rank[source_status] else source_status
    actual = {
        "last_success_hours": round(success_hours, 2),
        "source_age_days": source_age,
    }
    return _check(
        "data_freshness",
        status,
        actual,
        f"{success_detail}. {source_detail}.",
        spec,
        {"last_success_hours": warn_hours, "source_age_days": warn_days},
        {"last_success_hours": fail_hours, "source_age_days": fail_days},
    )


def evaluate_row_count_anomaly(
    *,
    spec: dict[str, Any],
    current_rows: int,
    trailing: list[int],
) -> dict[str, Any]:
    warn_pct = float(spec.get("warn_pct") or 25)
    fail_pct = float(spec.get("fail_pct") or 50)
    min_history = int(spec.get("min_history") or 2)
    if len(trailing) < min_history:
        return _check(
            "row_count_anomaly",
            "pass",
            {"rows_in": current_rows, "trailing_average": None, "pct_change": 0},
            f"not enough history yet ({len(trailing)} prior successful runs)",
            spec,
            warn_pct,
            fail_pct,
        )
    average = sum(trailing) / len(trailing)
    if average <= 0:
        pct = 0.0 if current_rows == 0 else 100.0
    else:
        pct = abs(current_rows - average) / average * 100.0
    status = _status_high(pct, warn_pct, fail_pct)
    return _check(
        "row_count_anomaly",
        status,
        {"rows_in": current_rows, "trailing_average": round(average, 2), "pct_change": round(pct, 2)},
        f"rows in {current_rows} versus trailing average {average:.1f} ({pct:.1f}% change)",
        spec,
        warn_pct,
        fail_pct,
    )


def evaluate_crm_match_rate(*, spec: dict[str, Any], rate: float | None) -> dict[str, Any]:
    warn_below = float(spec.get("warn_below") or 0.90)
    fail_below = float(spec.get("fail_below") or 0.70)
    if rate is None:
        return _check(
            "crm_match_rate",
            "fail",
            None,
            "CRM reconciliation file is missing",
            spec,
            warn_below,
            fail_below,
        )
    status = _status_low(rate, warn_below, fail_below)
    return _check(
        "crm_match_rate",
        status,
        round(rate, 4),
        f"CRM match rate {rate:.1%}",
        spec,
        warn_below,
        fail_below,
    )


def evaluate_count_check(
    *,
    name: str,
    spec: dict[str, Any],
    count: int,
    noun: str,
) -> dict[str, Any]:
    warn_above = float(spec.get("warn_above") or 0)
    fail_above = float(spec.get("fail_above") or 1)
    status = "pass"
    if count >= fail_above:
        status = "fail"
    elif count > warn_above:
        status = "warn"
    return _check(
        name,
        status,
        count,
        f"{count} {noun}",
        spec,
        warn_above,
        fail_above,
    )


def evaluate_sync_failure_rate(
    *,
    spec: dict[str, Any],
    rate: float,
    failed: int,
    total: int,
) -> dict[str, Any]:
    warn_above = float(spec.get("warn_above") or 0.05)
    fail_above = float(spec.get("fail_above") or 0.20)
    status = _status_high(rate, warn_above, fail_above) if total else "pass"
    if total == 0:
        detail = "no CRM sync rows yet"
    else:
        detail = f"{failed} failed of {total} sync rows ({rate:.1%})"
    return _check(
        "sync_failure_rate",
        status,
        round(rate, 4),
        detail,
        spec,
        warn_above,
        fail_above,
    )


def evaluate_health_checks(
    metrics: dict[str, Any],
    config: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    payload = config or load_health_config()
    checks = payload.get("checks") or {}
    results = [
        evaluate_data_freshness(
            spec=checks["data_freshness"],
            now=metrics["now"],
            as_of=metrics["as_of"],
            last_success_at=metrics.get("last_success_at"),
            newest_source=metrics.get("newest_source"),
        ),
        evaluate_row_count_anomaly(
            spec=checks["row_count_anomaly"],
            current_rows=int(metrics.get("rows_in") or 0),
            trailing=list(metrics.get("trailing_rows") or []),
        ),
        evaluate_crm_match_rate(spec=checks["crm_match_rate"], rate=metrics.get("crm_match_rate")),
        evaluate_count_check(
            name="stale_approval_count",
            spec=checks["stale_approval_count"],
            count=int(metrics.get("stale_approval_count") or 0),
            noun="stale approvals",
        ),
        evaluate_count_check(
            name="overdue_followup_count",
            spec=checks["overdue_followup_count"],
            count=int(metrics.get("overdue_followup_count") or 0),
            noun="overdue follow-up tasks",
        ),
        evaluate_sync_failure_rate(
            spec=checks["sync_failure_rate"],
            rate=float(metrics.get("sync_failure_rate") or 0),
            failed=int(metrics.get("sync_failed") or 0),
            total=int(metrics.get("sync_total") or 0),
        ),
    ]
    return results


def collect_health_metrics(
    *,
    as_of: date | str | None = None,
    now: datetime | None = None,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path | None = None,
    state_path: Path = STATE_DB_PATH,
    run_row: dict | None = None,
    config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = config or load_health_config()
    as_of_date = parse_as_of(as_of)
    checked_at = _now(now)
    last = last_successful_run(state_path)
    last_success_at = _as_datetime((last or {}).get("finished_at")) if last else None
    trailing_limit = int(((payload.get("checks") or {}).get("row_count_anomaly") or {}).get("trailing_runs") or 7)
    exclude = str((run_row or {}).get("run_id") or "")
    trailing = trailing_row_counts(state_path, limit=trailing_limit, exclude_run_id=exclude)
    rows_in = int((run_row or {}).get("rows_in") or 0)
    if not rows_in and run_row:
        rows_in = int(sum(int(item.get("rows_in") or 0) for item in (run_row.get("summary") or {}).get("build_rows") or []))
    rate, failed, total = sync_failure_rate(db_path=db_path, state_path=state_path)
    return {
        "now": checked_at,
        "as_of": as_of_date,
        "last_success_at": last_success_at,
        "newest_source": newest_source_record(raw_dir),
        "rows_in": rows_in,
        "trailing_rows": trailing,
        "crm_match_rate": crm_match_rate(processed_dir),
        "stale_approval_count": stale_approval_count(db_path),
        "overdue_followup_count": overdue_followup_count(processed_dir, as_of_date),
        "sync_failure_rate": rate,
        "sync_failed": failed,
        "sync_total": total,
    }


def run_health_checks(
    *,
    as_of: date | str | None = None,
    now: datetime | None = None,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path | None = None,
    state_path: Path = STATE_DB_PATH,
    run_row: dict | None = None,
    config: dict[str, Any] | None = None,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    payload = config or load_health_config()
    collected = metrics or collect_health_metrics(
        as_of=as_of,
        now=now,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        db_path=db_path,
        state_path=state_path,
        run_row=run_row,
        config=payload,
    )
    checks = evaluate_health_checks(collected, payload)
    failed = [check for check in checks if check["status"] == "fail"]
    warned = [check for check in checks if check["status"] == "warn"]
    last = last_successful_run(state_path)
    last_success_at = collected.get("last_success_at")
    staleness_hours = float(payload.get("staleness_hours") or 26)
    hours_since_success = None
    stale = False
    if last_success_at is None:
        stale = True
        hours_since_success = None
    else:
        hours_since_success = max(0.0, (collected["now"] - last_success_at).total_seconds() / 3600.0)
        stale = hours_since_success >= staleness_hours
    return {
        "synthetic": True,
        "as_of": collected["as_of"].isoformat() if isinstance(collected["as_of"], date) else str(collected["as_of"]),
        "checked_at": collected["now"].isoformat(),
        "passed": not failed,
        "fail_count": len(failed),
        "warn_count": len(warned),
        "checks": checks,
        "staleness": {
            "hours": staleness_hours,
            "hours_since_success": hours_since_success,
            "stale": stale,
            "last_success_run_id": (last or {}).get("run_id") or "",
        },
        "run_id": (run_row or {}).get("run_id") or "",
    }


def fail_level_checks(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [check for check in report.get("checks") or [] if check.get("status") == "fail"]


def format_health_report(report: dict[str, Any], config: dict[str, Any] | None = None) -> str:
    payload = config or load_health_config()
    lines = [
        "Wardline system health. Synthetic data only.",
        f"  as_of: {report.get('as_of')}",
        f"  run_id: {report.get('run_id') or ''}",
        f"  result: {'fail' if report.get('fail_count') else 'pass'}",
    ]
    stale = report.get("staleness") or {}
    if stale.get("stale"):
        lines.append(f"  staleness: no successful run in the last {int(float(stale.get('hours') or 26))} hours")
    for check in report.get("checks") or []:
        link = runbook_link(payload, str(check.get("runbook_anchor") or ""))
        lines.append(
            f"  {str(check['status']).upper()}  {check['name']}: {check.get('detail')}  {link}"
        )
    return "\n".join(lines)


def health_summary_markdown(report: dict[str, Any], config: dict[str, Any] | None = None) -> str:
    payload = config or load_health_config()
    lines = [
        "## Wardline system health",
        "",
        "Synthetic data only.",
        "",
        f"Run ID: `{report.get('run_id') or ''}`",
        f"As of: {report.get('as_of')}",
        f"Fail checks: {report.get('fail_count', 0)}",
        f"Warn checks: {report.get('warn_count', 0)}",
        "",
        "| Check | Result | Detail | Runbook |",
        "| --- | --- | --- | --- |",
    ]
    for check in report.get("checks") or []:
        link = runbook_link(payload, str(check.get("runbook_anchor") or ""))
        lines.append(
            f"| {check['name']} | {check['status']} | {check.get('detail')} | {link} |"
        )
    stale = report.get("staleness") or {}
    lines.extend(
        [
            "",
            f"No successful run in {stale.get('hours', 26)} hours: {'yes' if stale.get('stale') else 'no'}",
        ]
    )
    return "\n".join(lines) + "\n"


def write_health_report(report: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
    return path
