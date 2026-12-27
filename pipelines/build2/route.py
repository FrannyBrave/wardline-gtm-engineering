"""Score, dedupe, and route Build 2 signals with deterministic IDs."""

from __future__ import annotations

import hashlib
from datetime import timedelta

import pandas as pd

from pipelines.build1.domains import email_domain
from pipelines.build1.emails import is_personal_email, normalize_email
from pipelines.build2.constants import (
    AS_OF,
    BDR_OWNERS,
    BUYING_INBOUND_SOURCES,
    DEST_ACCOUNT_SAVE,
    DEST_EXPANSION,
    DEST_NET_NEW,
    DEST_NURTURE,
    DEST_OPEN_OPP,
    HIGH_SEVERITY,
    ICP_BUYER_TITLES,
    LOW_SEVERITY,
    MEDIUM_SEVERITY,
    NON_BUYER_PATTERNS,
    NURTURE_INBOUND_SOURCES,
    P1,
    P2,
    P3,
    REASON_EXISTING_CUSTOMER_INBOUND,
    REASON_LOW_SIGNAL,
    REASON_NON_BUYER,
    REASON_NON_ICP,
    REASON_NO_USAGE_TRIGGER,
    REASON_PARTNER_HEADER,
    REASON_PERSONAL_EMAIL,
    REASON_ROUTED,
    REASON_UNMATCHABLE,
    ROUTE_AE,
    ROUTE_BDR,
    ROUTE_CSM_AE,
    ROUTE_NURTURE,
    SLA_HOURS,
)
from pipelines.build2.resolve import resolve_domain


def make_signal_id(*parts: object) -> str:
    raw = "|".join("" if part is None else str(part) for part in parts)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]
    prefix = str(parts[0]) if parts else "sig"
    return f"{prefix}:{digest}"


def sla_deadline(priority: str) -> str:
    hours = SLA_HOURS[priority]
    return (AS_OF + timedelta(hours=hours)).isoformat()


def _title_key(title: object) -> str:
    if title is None or (isinstance(title, float) and pd.isna(title)):
        return ""
    return " ".join(str(title).strip().lower().split())


def is_icp_buyer(title: object) -> bool:
    return _title_key(title) in ICP_BUYER_TITLES


def is_non_buyer(title: object) -> bool:
    key = _title_key(title)
    return bool(key) and any(pattern in key for pattern in NON_BUYER_PATTERNS)


def normalize_severity(value: object) -> str:
    text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip().lower()
    if text in HIGH_SEVERITY:
        return "high"
    if text in MEDIUM_SEVERITY:
        return "medium"
    if text in LOW_SEVERITY:
        return "low"
    return "unknown"


def normalize_cloud(value: object, fallback: str = "") -> str:
    text = "" if value is None or (isinstance(value, float) and pd.isna(value)) else str(value).strip()
    if not text:
        return fallback
    lowered = text.lower()
    if lowered == "aws":
        return "AWS"
    if lowered == "gcp":
        return "GCP"
    if lowered == "azure":
        return "Azure"
    return fallback or text


def prospect_owner(account: dict, canonical_domain: str) -> tuple[str, str]:
    if account.get("account_status") == "open_opportunity" and account.get("owner_ae"):
        return str(account["owner_ae"]), ROUTE_AE
    if account.get("bdr_owner"):
        return str(account["bdr_owner"]), ROUTE_BDR
    if account.get("owner_ae") and account.get("account_status") == "open_opportunity":
        return str(account["owner_ae"]), ROUTE_AE
    digest = int(hashlib.md5(canonical_domain.encode("utf-8")).hexdigest(), 16)
    return BDR_OWNERS[digest % len(BDR_OWNERS)], ROUTE_BDR


def customer_owner(account: dict) -> str:
    csm = str(account.get("csm") or "").strip()
    ae = str(account.get("owner_ae") or "").strip()
    if csm and ae:
        return f"{csm} / {ae}"
    return csm or ae or "CS queue"


def suppression_row(signal: dict, reason: str, detail: str) -> dict:
    return {
        "signal_id": signal.get("signal_id", ""),
        "source_system": signal.get("source_system", ""),
        "source_row_id": signal.get("source_row_id", ""),
        "canonical_domain": signal.get("canonical_domain", ""),
        "canonical_account_name": signal.get("canonical_account_name", ""),
        "account_status": signal.get("account_status", ""),
        "signal_type": signal.get("signal_type", ""),
        "reason_code": reason,
        "reason_detail": detail,
        "email": signal.get("email", ""),
        "raw_domain": signal.get("raw_domain", ""),
        "company_name": signal.get("company_name", ""),
    }


def route_inbound_row(row: dict, directory: dict, alias_map: dict, name_index: dict) -> tuple[dict | None, dict | None]:
    email = normalize_email(row.get("email"))
    raw_domain = row.get("company_domain") or email_domain(email)
    canonical = resolve_domain(raw_domain, row.get("company_name"), alias_map, name_index)
    account = directory.get(canonical, {})
    signal = {
        "signal_id": make_signal_id("inbound", row.get("signup_id")),
        "source_system": "inbound",
        "source_row_id": str(row.get("signup_id")),
        "signal_type": str(row.get("source") or ""),
        "email": email,
        "raw_domain": raw_domain,
        "canonical_domain": canonical,
        "canonical_account_name": account.get("canonical_account_name") or row.get("company_name") or "",
        "account_status": account.get("account_status") or ("unmatched" if not canonical else "net_new_prospect"),
        "company_name": row.get("company_name") or "",
        "title": row.get("job_title") or "",
        "cloud_provider": account.get("cloud_provider") or "",
        "icp_tier": account.get("icp_tier") or "unknown",
        "plan_tier": account.get("plan_tier") or "",
    }
    if is_personal_email(email):
        return None, suppression_row(signal, REASON_PERSONAL_EMAIL, "Inbound used a personal mailbox")
    if not canonical or canonical not in directory:
        return None, suppression_row(signal, REASON_UNMATCHABLE, "Could not resolve inbound company to a Salesforce account")
    if account.get("account_status") == "paying_customer":
        return None, suppression_row(
            signal,
            REASON_EXISTING_CUSTOMER_INBOUND,
            "Existing customer inbound is not sent to cold BDR outbound",
        )
    if is_non_buyer(row.get("job_title")):
        return None, suppression_row(signal, REASON_NON_BUYER, f"Non-buyer title: {row.get('job_title')}")
    if account.get("icp_tier") == "non_ICP":
        return None, suppression_row(signal, REASON_NON_ICP, "Account failed ICP firmographics")

    source = str(row.get("source") or "")
    owner, owner_role = prospect_owner(account, canonical)
    if source in BUYING_INBOUND_SOURCES:
        priority = P1 if is_icp_buyer(row.get("job_title")) or source == "free_cloud_security_check" else P2
        destination = DEST_OPEN_OPP if account.get("account_status") == "open_opportunity" else DEST_NET_NEW
        next_step = (
            "Call the trial or security-check contact today and book a working session."
            if priority == P1
            else "Follow up within 24 hours and confirm cloud scope."
        )
    elif source in NURTURE_INBOUND_SOURCES:
        priority = P3
        destination = DEST_NURTURE
        owner_role = ROUTE_NURTURE
        next_step = "Log the nurture touch and keep the account on the weekly digest."
    else:
        return None, suppression_row(signal, REASON_LOW_SIGNAL, f"Inbound source {source} is not a buying signal")

    signal.update(
        {
            "priority": priority,
            "owner": owner,
            "owner_role": owner_role,
            "routing_destination": destination,
            "sla_deadline": sla_deadline(priority),
            "recommended_next_step": next_step,
            "reason_code": REASON_ROUTED,
        }
    )
    return signal, None


def route_partner_row(row: dict, directory: dict, alias_map: dict, name_index: dict) -> tuple[dict | None, dict | None]:
    canonical = resolve_domain(row.get("raw_domain"), row.get("company_name"), alias_map, name_index)
    account = directory.get(canonical, {})
    severity = normalize_severity(row.get("severity_raw"))
    cloud = normalize_cloud(row.get("cloud_raw"), account.get("cloud_provider") or "")
    signal = {
        "signal_id": make_signal_id("partner", row.get("source_row_id"), row.get("company_name"), row.get("risk")),
        "source_system": "partner_risk",
        "source_row_id": row.get("source_row_id"),
        "signal_type": "partner_risk_finding",
        "email": "",
        "raw_domain": row.get("raw_domain") or "",
        "canonical_domain": canonical,
        "canonical_account_name": account.get("canonical_account_name") or row.get("company_name") or "",
        "account_status": account.get("account_status") or "unmatched",
        "company_name": row.get("company_name") or "",
        "title": "",
        "cloud_provider": cloud,
        "icp_tier": account.get("icp_tier") or "unknown",
        "plan_tier": account.get("plan_tier") or "",
        "severity": severity,
        "risk": row.get("risk") or "",
    }
    if not canonical or canonical not in directory:
        return None, suppression_row(signal, REASON_UNMATCHABLE, "Partner finding could not be matched to an account")
    if severity == "low":
        return None, suppression_row(signal, REASON_LOW_SIGNAL, "Low-severity partner finding logged only")
    if account.get("account_status") != "paying_customer" and account.get("icp_tier") == "non_ICP":
        return None, suppression_row(signal, REASON_NON_ICP, "Partner finding is on a non-ICP prospect")

    if account.get("account_status") == "paying_customer":
        priority = P1 if severity == "high" else P2
        destination = DEST_ACCOUNT_SAVE
        owner = customer_owner(account)
        owner_role = ROUTE_CSM_AE
        next_step = "Open an account-save review with the CSM and AE; do not send to cold outbound."
    else:
        owner, owner_role = prospect_owner(account, canonical)
        destination = DEST_OPEN_OPP if account.get("account_status") == "open_opportunity" else DEST_NET_NEW
        priority = P1 if severity == "high" else P2
        next_step = "Share the partner finding with the assigned owner and offer a cloud security check."

    signal.update(
        {
            "priority": priority,
            "owner": owner,
            "owner_role": owner_role,
            "routing_destination": destination,
            "sla_deadline": sla_deadline(priority),
            "recommended_next_step": next_step,
            "reason_code": REASON_ROUTED,
        }
    )
    return signal, None


def route_usage_row(row: dict, directory: dict, alias_map: dict, name_index: dict) -> tuple[list[dict], list[dict]]:
    canonical = resolve_domain(row.get("raw_domain"), row.get("account_name"), alias_map, name_index)
    account = directory.get(canonical, {})
    routed: list[dict] = []
    suppressed: list[dict] = []
    base = {
        "source_system": "snowflake",
        "source_row_id": row.get("source_row_id"),
        "email": "",
        "raw_domain": row.get("raw_domain") or "",
        "canonical_domain": canonical,
        "canonical_account_name": account.get("canonical_account_name") or row.get("account_name") or "",
        "account_status": account.get("account_status") or "unmatched",
        "company_name": row.get("account_name") or "",
        "title": "",
        "cloud_provider": account.get("cloud_provider") or "",
        "icp_tier": account.get("icp_tier") or "unknown",
        "plan_tier": row.get("plan_tier") or account.get("plan_tier") or "",
        "connected_servers": row.get("connected_servers"),
        "avg_daily_scans_7d": row.get("avg_daily_scans_7d"),
    }
    if not canonical or canonical not in directory:
        signal = {**base, "signal_id": make_signal_id("snowflake", row.get("company_key"), "unmatched"), "signal_type": "usage_evaluation"}
        suppressed.append(suppression_row(signal, REASON_UNMATCHABLE, "Usage row could not be matched to Salesforce"))
        return routed, suppressed

    if row.get("sixth_server_trigger"):
        signal = {
            **base,
            "signal_id": make_signal_id("snowflake", canonical, "expansion_sixth_server"),
            "signal_type": "expansion_sixth_server",
            "priority": P1,
            "owner": customer_owner(account),
            "owner_role": ROUTE_CSM_AE,
            "routing_destination": DEST_EXPANSION,
            "sla_deadline": sla_deadline(P1),
            "recommended_next_step": "AE and CSM should open a Team-to-Growth expansion conversation today.",
            "reason_code": REASON_ROUTED,
        }
        routed.append(signal)
    if row.get("high_usage_spike"):
        signal = {
            **base,
            "signal_id": make_signal_id("snowflake", canonical, "high_usage_spike"),
            "signal_type": "high_usage_spike",
            "priority": P2,
            "owner": customer_owner(account),
            "owner_role": ROUTE_CSM_AE,
            "routing_destination": DEST_EXPANSION,
            "sla_deadline": sla_deadline(P2),
            "recommended_next_step": "Review sustained high scan volume with the CSM and AE for expansion or coverage risk.",
            "reason_code": REASON_ROUTED,
        }
        routed.append(signal)
    if not routed:
        signal = {
            **base,
            "signal_id": make_signal_id("snowflake", canonical, "no_trigger"),
            "signal_type": "usage_evaluation",
        }
        suppressed.append(
            suppression_row(signal, REASON_NO_USAGE_TRIGGER, "Paying account did not hit expansion or high-usage thresholds")
        )
    return routed, suppressed


def enforce_owner_collisions(routed: pd.DataFrame) -> pd.DataFrame:
    """Keep one owner per canonical account within each routing lane."""
    if routed.empty:
        return routed
    out = routed.copy()
    for (domain, destination), group in out.groupby(["canonical_domain", "routing_destination"], sort=True):
        owners = [owner for owner in group["owner"].astype(str) if owner]
        if not owners:
            continue
        chosen = sorted(pd.Series(owners).value_counts().index.tolist())[0]
        # Prefer the modal owner; alphabetical break keeps the choice deterministic.
        counts = pd.Series(owners).value_counts()
        top = counts.max()
        chosen = sorted(counts[counts == top].index.tolist())[0]
        mask = (out["canonical_domain"] == domain) & (out["routing_destination"] == destination)
        out.loc[mask, "owner"] = chosen
    return out


def owner_collision_count(routed: pd.DataFrame) -> int:
    if routed.empty:
        return 0
    nunique = routed.groupby(["canonical_domain", "routing_destination"])["owner"].nunique()
    return int((nunique > 1).sum())
