"""Build mock Slack alert payloads from routed signals."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

REQUIRED_ALERT_FIELDS = (
    "channel",
    "recipient",
    "priority",
    "canonical_account",
    "canonical_domain",
    "signal_type",
    "cloud_provider",
    "icp_tier",
    "sla_deadline",
    "recommended_next_step",
)

CHANNEL_BY_DESTINATION = {
    "expansion_alert": "#cs-expansion",
    "account_save_alert": "#cs-account-save",
    "net_new_routing": "#gtm-speed-to-lead",
    "open_opportunity_routing": "#sales-open-opps",
    "nurture_log": "#gtm-nurture-log",
}


def slack_payload(signal: dict, task: dict | None = None) -> dict:
    destination = str(signal.get("routing_destination") or "")
    task_url = str((task or {}).get("salesforce_task_url") or "").strip()
    text = (
        f"[{signal.get('priority')}] {signal.get('canonical_account_name')} · "
        f"{signal.get('signal_type')} · owner {signal.get('owner')} · "
        f"SLA {signal.get('sla_deadline')}"
    )
    if task_url:
        text = f"{text} · task {task_url}"
    payload = {
        "signal_id": signal.get("signal_id"),
        "channel": CHANNEL_BY_DESTINATION.get(destination, "#gtm-speed-to-lead"),
        "recipient": signal.get("owner"),
        "priority": signal.get("priority"),
        "canonical_account": signal.get("canonical_account_name"),
        "canonical_domain": signal.get("canonical_domain"),
        "signal_type": signal.get("signal_type"),
        "cloud_provider": signal.get("cloud_provider") or "unknown",
        "icp_tier": signal.get("icp_tier"),
        "sla_deadline": signal.get("sla_deadline"),
        "recommended_next_step": signal.get("recommended_next_step"),
        "account_status": signal.get("account_status"),
        "routing_destination": destination,
        "text": text,
    }
    if task_url:
        payload["salesforce_task_url"] = task_url
    return payload


def build_slack_alerts(routed: pd.DataFrame, tasks: pd.DataFrame | None = None) -> list[dict]:
    if routed.empty:
        return []
    lookup = {}
    if tasks is not None and not tasks.empty:
        for row in tasks.to_dict(orient="records"):
            lookup[str(row.get("signal_id") or "")] = row
    alerts = [
        slack_payload(row, lookup.get(str(row.get("signal_id") or "")))
        for row in routed.to_dict(orient="records")
    ]
    alerts.sort(key=lambda item: (str(item["priority"]), str(item["canonical_domain"]), str(item["signal_id"])))
    return alerts


def write_slack_alerts(path: Path, alerts: list[dict]) -> None:
    path.write_text(json.dumps(alerts, indent=2) + "\n")


def alert_is_valid(alert: dict) -> bool:
    return all(str(alert.get(field) or "").strip() for field in REQUIRED_ALERT_FIELDS)
