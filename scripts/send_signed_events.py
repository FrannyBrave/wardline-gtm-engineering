#!/usr/bin/env python3
"""Send signed sample Build 2 events to the local webhook service."""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.env import load_env
from wardline.webhook import SIGNATURE_HEADER, TIMESTAMP_HEADER, sign_payload, webhook_secret

SAMPLE_EVENTS = (
    {
        "idempotency_key": "sample-signup-riverbank",
        "event_type": "signup",
        "source": "free_trial",
        "email": "alex.chen@riverbank.com",
        "job_title": "CISO",
        "company_name": "Riverbank",
        "company_domain": "riverbank.com",
    },
    {
        "idempotency_key": "sample-usage-cinder",
        "event_type": "product_usage",
        "company_name": "Cinder Labs",
        "company_domain": "cinder.com",
        "plan_tier": "Team",
        "connected_servers": 6,
        "daily_scans": 120,
    },
    {
        "idempotency_key": "sample-pricing-oakline",
        "event_type": "pricing_page_visit",
        "email": "blair.nguyen@oakline.com",
        "job_title": "VP of Security",
        "company_name": "Oakline",
        "company_domain": "oakline.com",
    },
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send signed sample webhook events.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8080")
    args = parser.parse_args(argv)

    load_env()
    secret = webhook_secret()
    if not secret:
        print("WEBHOOK_HMAC_SECRET is empty. Set it in .env before sending events.")
        return 1

    for event in SAMPLE_EVENTS:
        body = json.dumps(event, separators=(",", ":")).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = sign_payload(secret, timestamp, body)
        response = httpx.post(
            f"{args.base_url.rstrip('/')}/webhooks/build2",
            content=body,
            headers={
                "Content-Type": "application/json",
                SIGNATURE_HEADER: signature,
                TIMESTAMP_HEADER: timestamp,
            },
            timeout=10.0,
        )
        print(f"{event['idempotency_key']}: {response.status_code} {response.text}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
