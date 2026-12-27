"""CSM save-playbook Slack alert payloads."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

REQUIRED_ALERT_FIELDS = (
    "channel",
    "recipient",
    "canonical_account",
    "canonical_domain",
    "health_score",
    "csm_owner",
    "renewal_window",
    "true_arr_at_risk",
    "risk_drivers",
    "recommended_next_action",
)


def recommended_action(row: dict) -> str:
    drivers = str(row.get("risk_drivers") or "")
    if "open_setup_tickets>=" in drivers:
        return "CSM should clear the setup-ticket backlog with IT and confirm scanner access this week."
    if "scan_drop_ratio=" in drivers:
        return "CSM and AE should review the scan-coverage drop before the renewal conversation."
    if "onboarding_blocked" in drivers:
        return "Unblock onboarding with the customer IT owner and reset the go-live date."
    return "CSM should run a save-playbook check-in and confirm renewal risk."


def build_alerts(health: pd.DataFrame) -> list[dict]:
    alerts = []
    flagged = health[health["alert"] == True]  # noqa: E712
    for row in flagged.to_dict(orient="records"):
        renewal = row.get("renewal_date") or "unknown"
        days = row.get("days_to_renewal")
        window = f"{renewal} ({days} days)" if days != "" and days is not None else str(renewal)
        alerts.append(
            {
                "channel": "#cs-save-playbook",
                "recipient": row.get("csm") or "CS queue",
                "canonical_account": row.get("canonical_account_name"),
                "canonical_domain": row.get("canonical_domain"),
                "health_score": row.get("health_score"),
                "csm_owner": row.get("csm") or "CS queue",
                "renewal_window": window,
                "true_arr_at_risk": float(row.get("true_arr_at_risk") or 0),
                "true_arr": float(row.get("true_arr") or 0),
                "risk_drivers": row.get("risk_drivers") or "",
                "recommended_next_action": recommended_action(row),
                "text": (
                    f"[{row.get('health_score')}] {row.get('canonical_account_name')} · "
                    f"CSM {row.get('csm')} · True ARR at risk ${float(row.get('true_arr_at_risk') or 0):,.0f}"
                ),
            }
        )
    alerts.sort(key=lambda item: (-float(item["true_arr_at_risk"]), str(item["canonical_domain"])))
    return alerts


def write_alerts(path: Path, alerts: list[dict]) -> None:
    path.write_text(json.dumps(alerts, indent=2, sort_keys=True) + "\n")


def alert_is_valid(alert: dict) -> bool:
    for field in REQUIRED_ALERT_FIELDS:
        if field not in alert:
            return False
        if field == "true_arr_at_risk":
            try:
                float(alert[field])
            except (TypeError, ValueError):
                return False
            continue
        if not str(alert.get(field) or "").strip():
            return False
    return True
