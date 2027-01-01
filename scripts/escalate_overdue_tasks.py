#!/usr/bin/env python3
"""List open Wardline tasks that missed SLA and write manager escalation alerts."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import PROCESSED_DIR
from wardline.env import env_flag, env_value, load_env
from wardline.followup import (
    ESCALATION_ALERTS_NAME,
    build_escalation_alerts,
    parse_as_of,
    write_escalation_alerts,
)
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.salesforce_tasks import local_open_tasks


def _live_tasks() -> list[dict] | None:
    load_env()
    username = env_value("SALESFORCE_USERNAME")
    password = env_value("SALESFORCE_PASSWORD")
    if not username or not password:
        return None
    client = SalesforceClient(
        username,
        password,
        env_value("SALESFORCE_SECURITY_TOKEN"),
        domain=env_value("SALESFORCE_DOMAIN") or "login",
        allow_writes=env_flag("SALESFORCE_ALLOW_WRITES"),
    )
    try:
        client.login()
        records = client.list_open_wardline_tasks()
    finally:
        client.close()
    rows = []
    instance_url = getattr(client, "instance_url", "") or ""
    for record in records:
        task_id = str(record.get("Id") or "")
        rows.append(
            {
                "signal_id": record.get("Wardline_Signal_Key__c") or "",
                "signal_key": record.get("Wardline_Signal_Key__c") or "",
                "subject": record.get("Subject") or "",
                "activity_date": record.get("ActivityDate") or "",
                "status": record.get("Status") or "",
                "owner": record.get("OwnerId") or "",
                "salesforce_task_url": (
                    f"{instance_url.rstrip('/')}/lightning/r/Task/{task_id}/view" if task_id and instance_url else ""
                ),
            }
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Flag open Wardline tasks that missed SLA. Dry-run lists them.")
    parser.add_argument("--as-of", dest="as_of", default=None, help="Simulate today as YYYY-MM-DD")
    parser.add_argument("--apply", action="store_true", help="Read live Salesforce tasks if credentials are set")
    args = parser.parse_args(argv)
    as_of = parse_as_of(args.as_of)

    source = "dry_run"
    tasks = local_open_tasks()
    if args.apply:
        live = _live_tasks()
        if live is None:
            print("Salesforce credentials are not set. Staying offline.")
        else:
            tasks = live
            source = "salesforce"

    alerts = build_escalation_alerts(tasks, as_of=as_of)
    path = PROCESSED_DIR / ESCALATION_ALERTS_NAME
    write_escalation_alerts(path, alerts)
    print("Wardline SLA escalation. Synthetic data only.")
    print(f"  mode: {source if args.apply else 'dry_run'}")
    print(f"  as_of: {as_of.isoformat()}")
    print(f"  overdue: {len(alerts)}")
    for alert in alerts:
        print(f"  {alert['signal_id']}: {alert['subject']} -> {alert['channel']} ({alert['manager']})")
        print(f"    {alert['text']}")
    print(f"  alerts: {path}")
    if not args.apply:
        print("  note: dry-run default. Pass --apply to read live Salesforce tasks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
