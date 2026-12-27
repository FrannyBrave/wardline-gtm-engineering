"""Join onboarding, support, usage, and True ARR into customer health scores."""

from __future__ import annotations

import pandas as pd

from pipelines.build1.domains import resolve_canonical_domain
from pipelines.build4.constants import HEALTH_GREEN, HEALTH_RED, HEALTH_YELLOW


def _worst_health(values: list[str]) -> str:
    order = {HEALTH_RED: 3, HEALTH_YELLOW: 2, HEALTH_GREEN: 1}
    ranked = [value for value in values if value in order]
    if not ranked:
        return ""
    return max(ranked, key=lambda item: order[item])


def score_customers(
    customers: pd.DataFrame,
    onboarding: pd.DataFrame,
    zendesk: pd.DataFrame,
    usage: pd.DataFrame,
    revenue: pd.DataFrame,
    alias_map: dict[str, str],
) -> pd.DataFrame:
    cust = customers.copy()
    cust["canonical_domain"] = cust["domain"].map(lambda value: resolve_canonical_domain(value, alias_map))
    onboard_customers = onboarding[onboarding["row_kind"] == "customer"] if not onboarding.empty else onboarding

    rows = []
    zendesk_by = zendesk.set_index("canonical_domain").to_dict(orient="index") if not zendesk.empty else {}
    usage_by = usage.set_index("canonical_domain").to_dict(orient="index") if not usage.empty else {}
    revenue_by = revenue.set_index("company_key").to_dict(orient="index") if not revenue.empty else {}

    for row in cust.itertuples(index=False):
        domain = row.canonical_domain
        key = str(row.company_key)
        onboard = onboard_customers[onboard_customers["canonical_domain"] == domain] if not onboard_customers.empty else onboard_customers
        marcus_health = _worst_health(onboard["health_normalized"].astype(str).tolist()) if not onboard.empty else ""
        blockers = sorted({reason for reason in onboard["blocker_reason"].astype(str) if reason}) if not onboard.empty else []
        statuses = sorted({status for status in onboard["status_normalized"].astype(str) if status and status != "unknown"}) if not onboard.empty else []
        go_lives = [value for value in onboard["target_go_live"].astype(str) if value] if not onboard.empty else []

        zd = zendesk_by.get(domain, {})
        ug = usage_by.get(domain, {})
        rev = revenue_by.get(key, {})
        true_arr = float(rev.get("recommended_acv") or 0)
        sf_arr = float(rev.get("sf_acv") or row.contract_value or 0)

        drivers: list[str] = []
        if zd.get("high_friction"):
            drivers.append(f"open_setup_tickets>={zd.get('open_setup_tickets')}")
        elif int(zd.get("open_setup_tickets") or 0) > 0:
            drivers.append(f"open_setup_tickets={zd.get('open_setup_tickets')}")
        if ug.get("usage_decay"):
            drivers.append(f"scan_drop_ratio={ug.get('scan_ratio')}")
        if ug.get("early_warning"):
            drivers.append("renewal_window_40_70_with_scan_drop")
        if ug.get("renewal_window_40_70"):
            drivers.append("renewal_in_40_70_days")
        if marcus_health == HEALTH_RED:
            drivers.append("marcus_health_red")
        elif marcus_health == HEALTH_YELLOW:
            drivers.append("marcus_health_yellow")
        if any(status == "blocked" for status in statuses) or any("waiting" in reason for reason in blockers):
            drivers.append("onboarding_blocked")

        if zd.get("high_friction") or ug.get("usage_decay") or marcus_health == HEALTH_RED:
            health = HEALTH_RED
        elif (
            int(zd.get("open_setup_tickets") or 0) > 0
            or marcus_health == HEALTH_YELLOW
            or ug.get("renewal_window_40_70")
            or "onboarding_blocked" in drivers
        ):
            health = HEALTH_YELLOW
        else:
            health = HEALTH_GREEN

        arr_at_risk = true_arr if health == HEALTH_RED else 0.0
        high_priority_yellow = health == HEALTH_YELLOW and (
            bool(ug.get("renewal_window_40_70")) or "onboarding_blocked" in drivers or int(zd.get("open_tickets") or 0) >= 3
        )

        rows.append(
            {
                "company_key": key,
                "canonical_domain": domain,
                "canonical_account_name": row.account_name,
                "plan_tier": row.plan_tier,
                "csm": row.csm,
                "owner_ae": row.owner_ae,
                "renewal_date": ug.get("renewal_date") or (str(row.renewal_date) if pd.notna(row.renewal_date) else ""),
                "days_to_renewal": ug.get("days_to_renewal", ""),
                "health_score": health,
                "marcus_health": marcus_health,
                "onboarding_status": "|".join(statuses),
                "blocker_reasons": "|".join(blockers),
                "target_go_live": go_lives[0] if go_lives else "",
                "open_tickets": int(zd.get("open_tickets") or 0),
                "open_setup_tickets": int(zd.get("open_setup_tickets") or 0),
                "high_friction": bool(zd.get("high_friction")),
                "recent_avg_scans": ug.get("recent_avg_scans", ""),
                "baseline_avg_scans": ug.get("baseline_avg_scans", ""),
                "scan_ratio": ug.get("scan_ratio", ""),
                "usage_decay": bool(ug.get("usage_decay")),
                "renewal_window_40_70": bool(ug.get("renewal_window_40_70")),
                "early_warning": bool(ug.get("early_warning")),
                "true_arr": true_arr,
                "salesforce_arr": sf_arr,
                "true_arr_at_risk": arr_at_risk,
                "risk_drivers": "|".join(drivers),
                "high_priority_yellow": high_priority_yellow,
                "alert": health == HEALTH_RED or high_priority_yellow,
            }
        )

    out = pd.DataFrame(rows)
    return out.sort_values(["health_score", "true_arr_at_risk", "canonical_domain"], ascending=[True, False, True]).reset_index(drop=True)
