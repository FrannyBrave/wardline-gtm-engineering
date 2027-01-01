"""Pipeline health alerts. Slack is optional. Secrets are never printed."""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx

from wardline.config import HEALTH_ALERTS_PATH, REPO_ROOT, STATE_DB_PATH
from wardline.env import env_value, load_env
from wardline.health import fail_level_checks, load_health_config, runbook_link
from wardline.state import append_alert_log, read_alert_state, upsert_alert_state

SlackPoster = Callable[[str, str, dict[str, str]], None]


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def slack_webhook_url() -> str:
    load_env()
    return env_value("SLACK_WEBHOOK_URL")


def slack_bot_token() -> str:
    load_env()
    return env_value("SLACK_BOT_TOKEN")


def slack_configured() -> bool:
    return bool(slack_webhook_url() or slack_bot_token())


def _redact(text: str) -> str:
    redacted = text
    for secret in (slack_webhook_url(), slack_bot_token()):
        if secret:
            redacted = redacted.replace(secret, "[redacted]")
    return redacted


def alerts_file_path(config: dict[str, Any] | None = None) -> Path:
    payload = config or load_health_config()
    raw = str(payload.get("alerts_file") or HEALTH_ALERTS_PATH)
    path = Path(raw)
    if not path.is_absolute():
        path = REPO_ROOT / path
    return path


def format_alert_text(
    *,
    kind: str,
    problems: list[dict[str, Any]],
    run_id: str,
    config: dict[str, Any],
) -> str:
    channel = str(config.get("slack_channel") or "#gtm-pipeline-health")
    if kind == "recovery":
        header = "Wardline pipeline recovered. Synthetic data only."
    else:
        header = "Wardline pipeline alert. Synthetic data only."
    lines = [header, f"Channel: {channel}", f"Run ID: {run_id or 'none'}"]
    for problem in problems:
        lines.append(f"{problem['title']}: {problem['detail']}")
        lines.append(f"Runbook: {problem['runbook']}")
    return "\n".join(lines)


def _problem(
    fingerprint: str,
    title: str,
    detail: str,
    anchor: str,
    config: dict[str, Any],
) -> dict[str, Any]:
    return {
        "fingerprint": fingerprint,
        "title": title,
        "detail": detail,
        "runbook": runbook_link(config, anchor),
        "anchor": anchor,
    }


def current_problems(
    *,
    run_row: dict[str, Any] | None,
    health_report: dict[str, Any],
    config: dict[str, Any],
) -> list[dict[str, Any]]:
    problems: list[dict[str, Any]] = []
    run_id = str((run_row or {}).get("run_id") or health_report.get("run_id") or "")
    if run_row and str(run_row.get("status") or "") == "failed":
        error = str(run_row.get("errors") or "daily run failed")
        problems.append(
            _problem(
                "run_failed",
                "Daily run failed",
                error,
                "a-failed-daily-run",
                config,
            )
        )
    for check in fail_level_checks(health_report):
        problems.append(
            _problem(
                f"check:{check['name']}",
                f"Health check failed: {check['name']}",
                str(check.get("detail") or check["name"]),
                str(check.get("runbook_anchor") or "a-failed-daily-run"),
                config,
            )
        )
    stale = health_report.get("staleness") or {}
    if stale.get("stale"):
        hours = int(float(stale.get("hours") or 26))
        since = stale.get("hours_since_success")
        detail = (
            "no successful run recorded"
            if since is None
            else f"last successful run was {float(since):.1f} hours ago"
        )
        problems.append(
            _problem(
                "no_successful_run_26h",
                f"No successful run in the last {hours} hours",
                detail,
                "a-data-freshness-alert",
                config,
            )
        )
    del run_id
    return problems


def _open_fingerprints(state_path: Path) -> dict[str, dict[str, Any]]:
    frame = read_alert_state(state_path)
    if frame.empty:
        return {}
    open_rows = frame[frame["status"].astype(str) == "open"]
    return {str(row["fingerprint"]): row for row in open_rows.to_dict(orient="records")}


def post_slack_webhook(text: str, channel: str, headers: dict[str, str], transport: httpx.BaseTransport | None = None) -> None:
    url = slack_webhook_url()
    if not url:
        raise RuntimeError("Slack webhook URL is not set")
    payload = {"text": text, "channel": channel}
    with httpx.Client(transport=transport, timeout=10.0) as client:
        response = client.post(url, json=payload, headers=headers)
        response.raise_for_status()


def post_slack_bot(text: str, channel: str, headers: dict[str, str], transport: httpx.BaseTransport | None = None) -> None:
    token = slack_bot_token()
    if not token:
        raise RuntimeError("Slack bot token is not set")
    payload = {"text": text, "channel": channel}
    auth = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    auth.update(headers)
    with httpx.Client(transport=transport, timeout=10.0) as client:
        response = client.post("https://slack.com/api/chat.postMessage", json=payload, headers=auth)
        response.raise_for_status()
        body = response.json()
        if not body.get("ok", False):
            raise RuntimeError("Slack bot post failed")


def deliver_alert(
    text: str,
    *,
    config: dict[str, Any],
    alerts_path: Path,
    poster: SlackPoster | None = None,
    transport: httpx.BaseTransport | None = None,
) -> str:
    channel = str(config.get("slack_channel") or "#gtm-pipeline-health")
    safe_text = _redact(text)
    if poster is not None:
        poster(safe_text, channel, {})
        return "slack"
    if slack_webhook_url():
        post_slack_webhook(safe_text, channel, {}, transport=transport)
        return "slack"
    if slack_bot_token():
        post_slack_bot(safe_text, channel, {}, transport=transport)
        return "slack"
    alerts_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "sent_at": _now().isoformat(),
        "channel": channel,
        "destination": "local",
        "text": safe_text,
        "synthetic": True,
    }
    with alerts_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record) + "\n")
    return "local"


def process_alerts(
    *,
    run_row: dict[str, Any] | None,
    health_report: dict[str, Any],
    state_path: Path = STATE_DB_PATH,
    config: dict[str, Any] | None = None,
    alerts_path: Path | None = None,
    poster: SlackPoster | None = None,
    transport: httpx.BaseTransport | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    payload = config or load_health_config()
    path = Path(alerts_path or alerts_file_path(payload))
    checked_at = now or _now()
    run_id = str((run_row or {}).get("run_id") or health_report.get("run_id") or "")
    problems = current_problems(run_row=run_row, health_report=health_report, config=payload)
    current = {item["fingerprint"]: item for item in problems}
    open_state = _open_fingerprints(state_path)
    new_problems = [item for fingerprint, item in current.items() if fingerprint not in open_state]
    recovered = [
        {
            "fingerprint": fingerprint,
            "title": f"Recovered: {fingerprint}",
            "detail": str(row.get("detail") or fingerprint),
            "runbook": runbook_link(payload, "how-to-check-the-last-run"),
        }
        for fingerprint, row in open_state.items()
        if fingerprint not in current
    ]

    sent: list[dict[str, Any]] = []
    destination = "none"

    if new_problems:
        text = format_alert_text(kind="alert", problems=new_problems, run_id=run_id, config=payload)
        destination = deliver_alert(
            text, config=payload, alerts_path=path, poster=poster, transport=transport
        )
        sent.append({"kind": "alert", "text": text, "destination": destination, "fingerprints": [item["fingerprint"] for item in new_problems]})
        for item in new_problems:
            upsert_alert_state(
                {
                    "fingerprint": item["fingerprint"],
                    "status": "open",
                    "first_seen_at": checked_at,
                    "last_seen_at": checked_at,
                    "last_alerted_at": checked_at,
                    "run_id": run_id,
                    "detail": item["detail"],
                },
                state_path,
            )
            append_alert_log(
                {
                    "alert_id": str(uuid.uuid4()),
                    "sent_at": checked_at,
                    "fingerprint": item["fingerprint"],
                    "kind": "alert",
                    "channel": payload.get("slack_channel") or "",
                    "destination": destination,
                    "text": text,
                    "run_id": run_id,
                },
                state_path,
            )

    still_open = [fingerprint for fingerprint in current if fingerprint in open_state]
    for fingerprint in still_open:
        item = current[fingerprint]
        previous = open_state[fingerprint]
        upsert_alert_state(
            {
                "fingerprint": fingerprint,
                "status": "open",
                "first_seen_at": previous.get("first_seen_at") or checked_at,
                "last_seen_at": checked_at,
                "last_alerted_at": previous.get("last_alerted_at"),
                "run_id": run_id,
                "detail": item["detail"],
            },
            state_path,
        )

    if recovered:
        text = format_alert_text(kind="recovery", problems=recovered, run_id=run_id, config=payload)
        destination = deliver_alert(
            text, config=payload, alerts_path=path, poster=poster, transport=transport
        )
        sent.append({"kind": "recovery", "text": text, "destination": destination, "fingerprints": [item["fingerprint"] for item in recovered]})
        for item in recovered:
            previous = open_state[item["fingerprint"]]
            upsert_alert_state(
                {
                    "fingerprint": item["fingerprint"],
                    "status": "resolved",
                    "first_seen_at": previous.get("first_seen_at") or checked_at,
                    "last_seen_at": checked_at,
                    "last_alerted_at": checked_at,
                    "run_id": run_id,
                    "detail": item["detail"],
                },
                state_path,
            )
            append_alert_log(
                {
                    "alert_id": str(uuid.uuid4()),
                    "sent_at": checked_at,
                    "fingerprint": item["fingerprint"],
                    "kind": "recovery",
                    "channel": payload.get("slack_channel") or "",
                    "destination": destination,
                    "text": text,
                    "run_id": run_id,
                },
                state_path,
            )

    return {
        "sent": sent,
        "new_problems": [item["fingerprint"] for item in new_problems],
        "deduped": still_open,
        "recovered": [item["fingerprint"] for item in recovered],
        "destination": destination if sent else ("local" if not slack_configured() and poster is None else "none"),
        "alerts_file": str(path),
        "slack_configured": bool(poster is not None or slack_configured()),
    }
