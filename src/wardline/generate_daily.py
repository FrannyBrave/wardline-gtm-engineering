"""Deterministic next-day synthetic feed. Day 0 is the Dec 22, 2026 snapshot."""

from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from wardline.config import AS_OF_DATE, DAILY_FEED_PATH, PLAN_ACV, RAW_DIR, SEED
from wardline.generator import generate_pack

DAY0_PARTNER = "partner_risk_weekly_2026-12-21.csv"
INBOUND_PER_DAY = 4
TICKETS_PER_DAY = 3
DRIFTS_PER_DAY = 2
PARTNER_FINDINGS_PER_DAY = 4
USAGE_CUSTOMERS_PER_DAY = 8


def day_seed(as_of: date, seed: int = SEED) -> int:
    return int(seed) * 1_000_000 + int(as_of.strftime("%Y%m%d"))


def partner_filename(as_of: date) -> str:
    if as_of <= AS_OF_DATE:
        return DAY0_PARTNER
    return f"partner_risk_{as_of.isoformat()}.csv"


def load_feed_log(raw_dir: Path = RAW_DIR) -> dict:
    path = raw_dir / "daily_feed.json"
    if not path.exists():
        return {"day0": AS_OF_DATE.isoformat(), "generated_days": [AS_OF_DATE.isoformat()], "days": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def write_feed_log(payload: dict, raw_dir: Path = RAW_DIR) -> None:
    path = raw_dir / "daily_feed.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def reset_daily_artifacts(raw_dir: Path = RAW_DIR) -> None:
    feed = raw_dir / "daily_feed.json"
    if feed.exists():
        feed.unlink()
    for path in raw_dir.glob("partner_risk_*.csv"):
        if path.name != DAY0_PARTNER:
            path.unlink()


def _ensure_day0(raw_dir: Path, seed: int) -> None:
    required = raw_dir / "inbound_signups.csv"
    if not required.exists():
        generate_pack(raw_dir, seed=seed)


def _next_inbound_id(inbound: pd.DataFrame) -> int:
    ids = inbound["signup_id"].astype(str).str.replace("INB-", "", regex=False)
    numbers = pd.to_numeric(ids, errors="coerce").dropna()
    return int(numbers.max()) + 1 if not numbers.empty else 1


def _next_ticket_id(tickets: pd.DataFrame) -> int:
    numbers = pd.to_numeric(tickets["ticket_id"], errors="coerce").dropna()
    return int(numbers.max()) + 1 if not numbers.empty else 20001


def _append_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    frame = pd.DataFrame(rows)
    header = not path.exists()
    frame.to_csv(path, mode="a", header=header, index=False)


def _write_partner_file(path: Path, companies: pd.DataFrame, as_of: date, rng: random.Random) -> int:
    sample = companies.sample(n=min(PARTNER_FINDINGS_PER_DAY, len(companies)), random_state=rng.randint(1, 10_000))
    findings = (
        "Public S3 bucket with snapshot exports",
        "Security group open to 0.0.0.0/0 on 22",
        "Unencrypted disk on prod VM",
        "Stale admin key older than 180 days",
    )
    with path.open("w", newline="") as fh:
        fh.write(f"Wardline partner daily findings,{as_of.isoformat()},,CONFIDENTIAL\n")
        fh.write("\n")
        fh.write("Company Name,Domain??,Risk,Severity (H/M/L),Found On,Cloud,Notes,,asset\n")
        for row in sample.itertuples(index=False):
            fh.write(
                ",".join(
                    [
                        str(row.canonical_name),
                        str(row.canonical_domain),
                        rng.choice(findings),
                        rng.choice(("H", "M", "High")),
                        as_of.isoformat(),
                        rng.choice(("AWS", "GCP", "Azure")),
                        "new today",
                        "",
                        rng.choice(("i-0abc", "vm-prod-1", "bucket-logs")),
                    ]
                )
                + "\n"
            )
    return int(len(sample))


def generate_day(
    raw_dir: Path = RAW_DIR,
    as_of: date | None = None,
    seed: int = SEED,
) -> dict:
    """Create day 0 if needed, then append one deterministic batch for as_of."""
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    as_of = as_of or AS_OF_DATE
    if as_of < AS_OF_DATE:
        raise ValueError(f"as-of date {as_of.isoformat()} is before day 0 {AS_OF_DATE.isoformat()}")

    _ensure_day0(raw_dir, seed)
    log = load_feed_log(raw_dir)
    generated = set(log.get("generated_days") or [])

    if as_of == AS_OF_DATE:
        generated.add(AS_OF_DATE.isoformat())
        log["generated_days"] = sorted(generated)
        log.setdefault("days", {})
        log["days"][AS_OF_DATE.isoformat()] = {
            "as_of": AS_OF_DATE.isoformat(),
            "day_index": 0,
            "new_inbound": 0,
            "usage_rows": 0,
            "partner_findings": 0,
            "stripe_salesforce_drifts": 0,
            "new_tickets": 0,
            "partner_file": DAY0_PARTNER,
            "synthetic": True,
        }
        write_feed_log(log, raw_dir)
        return log["days"][AS_OF_DATE.isoformat()]

    missing = []
    cursor = AS_OF_DATE + timedelta(days=1)
    while cursor <= as_of:
        if cursor.isoformat() not in generated:
            missing.append(cursor)
        cursor += timedelta(days=1)

    last_summary = log.get("days", {}).get(as_of.isoformat())
    for day in missing:
        last_summary = _generate_one_day(raw_dir, day, seed, log)
        generated.add(day.isoformat())
        log["generated_days"] = sorted(generated)
        write_feed_log(log, raw_dir)
    if last_summary is None:
        last_summary = log["days"][as_of.isoformat()]
    return last_summary


def _generate_one_day(raw_dir: Path, as_of: date, seed: int, log: dict) -> dict:
    rng = random.Random(day_seed(as_of, seed))
    companies = pd.read_csv(raw_dir / "_canonical_companies.csv")
    inbound = pd.read_csv(raw_dir / "inbound_signups.csv")
    usage = pd.read_csv(raw_dir / "snowflake_usage_daily.csv")
    tickets = pd.read_csv(raw_dir / "zendesk_tickets.csv")
    stripe_subs = pd.read_csv(raw_dir / "stripe_subscriptions.csv")
    billing = pd.read_csv(raw_dir / "salesforce_billing.csv")

    prospects = companies[companies["is_customer"].astype(str).str.lower().isin(["false", "0"])]
    customers = companies[companies["is_customer"].astype(str).str.lower().isin(["true", "1"])]
    if prospects.empty:
        prospects = companies

    inbound_rows = []
    next_inbound = _next_inbound_id(inbound)
    for offset in range(INBOUND_PER_DAY):
        company = prospects.iloc[(rng.randrange(len(prospects)))]
        inbound_rows.append(
            {
                "signup_id": f"INB-{next_inbound + offset:04d}",
                "created_at": f"{as_of.isoformat()} {8 + offset:02d}:15:00",
                "source": rng.choice(("free_cloud_security_check", "free_trial", "pricing_page")),
                "first_name": rng.choice(("Alex", "Blair", "Casey", "Drew")),
                "last_name": rng.choice(("Nguyen", "Patel", "Brooks", "Singh")),
                "email": f"lead.{as_of.strftime('%m%d')}.{offset}@{company.canonical_domain}",
                "job_title": rng.choice(("CISO", "VP of Security", "Head of Cloud Infrastructure")),
                "company_name": company.canonical_name,
                "company_domain": company.canonical_domain,
                "employee_count": 200 + offset * 10,
                "notes": "synthetic daily inbound",
            }
        )
    _append_csv(raw_dir / "inbound_signups.csv", inbound_rows)

    usage["usage_date"] = pd.to_datetime(usage["usage_date"])
    latest = usage.sort_values("usage_date").groupby("company_key", as_index=False).tail(1)
    chosen_keys = list(customers["company_key"].astype(str))
    rng.shuffle(chosen_keys)
    chosen_keys = chosen_keys[:USAGE_CUSTOMERS_PER_DAY]
    # Keep one Team expansion candidate moving so Build 2 can see a changed usage signal.
    team_keys = customers[customers["plan"].astype(str) == "Team"]["company_key"].astype(str).tolist()
    if team_keys and team_keys[0] not in chosen_keys:
        chosen_keys[0] = team_keys[rng.randrange(len(team_keys))]

    usage_rows = []
    latest_lookup = latest.set_index("company_key")
    for key in chosen_keys:
        if key not in latest_lookup.index:
            continue
        prev = latest_lookup.loc[key]
        servers = int(prev["connected_servers"])
        plan = str(prev["plan_tier"])
        if plan == "Team" and key == chosen_keys[0]:
            servers = 6
        scans = max(1, int(prev["daily_scans"]) + rng.randint(-4, 6))
        usage_rows.append(
            {
                "usage_date": as_of.isoformat(),
                "company_key": key,
                "account_name": prev["account_name"],
                "domain": prev["domain"],
                "plan_tier": plan,
                "connected_servers": servers,
                "daily_scans": scans,
                "slack_alerts": rng.randint(0, 4),
                "jira_alerts": rng.randint(0, 2),
                "renewal_date": prev.get("renewal_date", ""),
            }
        )
    _append_csv(raw_dir / "snowflake_usage_daily.csv", usage_rows)

    partner_path = raw_dir / partner_filename(as_of)
    partner_findings = _write_partner_file(partner_path, companies, as_of, rng)

    drift_count = 0
    stripe_keys = set(stripe_subs["company_key"].astype(str))
    billing_keys = billing["company_key"].astype(str).tolist()
    candidates = [key for key in billing_keys if key in stripe_keys]
    rng.shuffle(candidates)
    for key in candidates:
        if drift_count >= DRIFTS_PER_DAY:
            break
        stripe_row = stripe_subs[stripe_subs["company_key"].astype(str) == key].iloc[0]
        bill_row = billing[billing["company_key"].astype(str) == key].iloc[0]
        stripe_acv = float(stripe_row["annual_contract_value"])
        sf_acv = float(bill_row["sf_contract_value"])
        if abs(stripe_acv - sf_acv) > 0.01:
            continue
        new_plan = "Growth" if str(stripe_row["plan_tier"]) == "Team" else "Enterprise"
        new_acv = PLAN_ACV.get(new_plan, 85000)
        if new_plan == "Enterprise":
            new_acv = 85000
        stripe_subs.loc[stripe_subs["company_key"].astype(str) == key, "plan_tier"] = new_plan
        stripe_subs.loc[stripe_subs["company_key"].astype(str) == key, "annual_contract_value"] = new_acv
        stripe_subs.loc[stripe_subs["company_key"].astype(str) == key, "amount_cents"] = int(new_acv) * 100
        drift_count += 1
    if drift_count:
        stripe_subs.to_csv(raw_dir / "stripe_subscriptions.csv", index=False)

    ticket_rows = []
    next_ticket = _next_ticket_id(tickets)
    customer_rows = customers.sample(n=min(TICKETS_PER_DAY, len(customers)), random_state=rng.randint(1, 10_000))
    for offset, company in enumerate(customer_rows.itertuples(index=False)):
        ticket_rows.append(
            {
                "ticket_id": next_ticket + offset,
                "company_key": company.company_key,
                "account_name": company.canonical_name,
                "domain": company.canonical_domain,
                "ticket_type": "setup",
                "status": "open",
                "priority": "high",
                "subject": "Daily synthetic setup ticket",
                "created_at": as_of.isoformat(),
                "requester_email": f"it@{company.canonical_domain}",
            }
        )
    _append_csv(raw_dir / "zendesk_tickets.csv", ticket_rows)

    summary = {
        "as_of": as_of.isoformat(),
        "day_index": (as_of - AS_OF_DATE).days,
        "new_inbound": len(inbound_rows),
        "usage_rows": len(usage_rows),
        "partner_findings": partner_findings,
        "stripe_salesforce_drifts": drift_count,
        "new_tickets": len(ticket_rows),
        "partner_file": partner_path.name,
        "synthetic": True,
        "seed": day_seed(as_of, seed),
    }
    log.setdefault("days", {})
    log["days"][as_of.isoformat()] = summary
    return summary
