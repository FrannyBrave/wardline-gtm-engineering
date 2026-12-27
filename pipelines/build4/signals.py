"""Zendesk load and Snowflake usage-decay signals."""

from __future__ import annotations

import pandas as pd

from pipelines.build1.domains import resolve_canonical_domain
from pipelines.build4.constants import (
    BASELINE_DAYS,
    HIGH_FRICTION_SETUP_TICKETS,
    RECENT_DAYS,
    RENEWAL_WINDOW_MAX,
    RENEWAL_WINDOW_MIN,
    SCAN_DROP_RATIO,
)


def aggregate_zendesk(tickets: pd.DataFrame, alias_map: dict[str, str]) -> pd.DataFrame:
    df = tickets.copy()
    df["canonical_domain"] = df["domain"].map(lambda value: resolve_canonical_domain(value, alias_map))
    rows = []
    for domain, group in df.groupby("canonical_domain", sort=True):
        open_tickets = group[group["status"].astype(str).str.lower().isin(["open", "pending"])]
        open_setup = open_tickets[open_tickets["ticket_type"].astype(str).str.lower() == "setup"]
        rows.append(
            {
                "canonical_domain": domain,
                "company_key": group["company_key"].iloc[0],
                "total_tickets": int(len(group)),
                "open_tickets": int(len(open_tickets)),
                "open_setup_tickets": int(len(open_setup)),
                "high_friction": int(len(open_setup)) >= HIGH_FRICTION_SETUP_TICKETS,
            }
        )
    return pd.DataFrame(rows)


def analyze_usage(
    usage: pd.DataFrame,
    customers: pd.DataFrame,
    alias_map: dict[str, str],
    as_of: pd.Timestamp,
) -> pd.DataFrame:
    df = usage.copy()
    df["usage_date"] = pd.to_datetime(df["usage_date"])
    df["canonical_domain"] = df["domain"].map(lambda value: resolve_canonical_domain(value, alias_map))
    renewal = customers.copy()
    renewal["renewal_date"] = pd.to_datetime(renewal["renewal_date"], errors="coerce")
    renewal["canonical_domain"] = renewal["domain"].map(lambda value: resolve_canonical_domain(value, alias_map))
    renewal_by_domain = renewal.drop_duplicates("canonical_domain").set_index("canonical_domain")["renewal_date"].to_dict()

    rows = []
    for domain, group in df.groupby("canonical_domain", sort=True):
        group = group.sort_values("usage_date")
        recent = group[group["usage_date"] > as_of - pd.Timedelta(days=RECENT_DAYS)]
        baseline = group[group["usage_date"] <= as_of - pd.Timedelta(days=RECENT_DAYS)].tail(BASELINE_DAYS)
        recent_avg = float(recent["daily_scans"].mean()) if not recent.empty else 0.0
        baseline_avg = float(baseline["daily_scans"].mean()) if not baseline.empty else 0.0
        ratio = (recent_avg / baseline_avg) if baseline_avg else 1.0
        renewal_date = renewal_by_domain.get(domain)
        days_to_renewal = int((renewal_date - as_of).days) if pd.notna(renewal_date) else None
        scan_drop = ratio < SCAN_DROP_RATIO
        in_window = days_to_renewal is not None and RENEWAL_WINDOW_MIN <= days_to_renewal <= RENEWAL_WINDOW_MAX
        rows.append(
            {
                "canonical_domain": domain,
                "company_key": group["company_key"].iloc[0],
                "recent_avg_scans": round(recent_avg, 2),
                "baseline_avg_scans": round(baseline_avg, 2),
                "scan_ratio": round(ratio, 4),
                "scan_drop": scan_drop,
                "renewal_date": renewal_date.date().isoformat() if pd.notna(renewal_date) else "",
                "days_to_renewal": days_to_renewal if days_to_renewal is not None else "",
                "renewal_window_40_70": in_window,
                "early_warning": bool(scan_drop and in_window),
                "usage_decay": scan_drop,
            }
        )
    return pd.DataFrame(rows)
