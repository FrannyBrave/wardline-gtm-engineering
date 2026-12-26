"""Confirm Milestone 0 row counts and baked-in source flaws."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from wardline.config import (
    LAST_MONTH_END,
    LAST_MONTH_START,
    N_HUBSPOT_QUALIFIED_LAST_MONTH,
    N_SALESFORCE_DEMOS_LAST_MONTH,
    PERSONAL_EMAIL_DOMAINS,
    WRONG_PERSONA_TITLES,
)

PERSONAL_SET = set(PERSONAL_EMAIL_DOMAINS)
WRONG_SET = {t.lower() for t in WRONG_PERSONA_TITLES}
BUYER_HINTS = ("ciso", "vp of security", "head of cloud infrastructure")


def _read(raw_dir: Path, name: str) -> pd.DataFrame:
    return pd.read_csv(raw_dir / name)


def _email_domain(email: str) -> str:
    email = str(email or "")
    return email.split("@")[-1].lower() if "@" in email else ""


def _is_personal(email: str) -> bool:
    return _email_domain(email) in PERSONAL_SET


def _blank(value) -> bool:
    if pd.isna(value):
        return True
    return str(value).strip() == ""


def collect_row_counts(raw_dir: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    for path in sorted(raw_dir.iterdir()):
        if path.suffix.lower() == ".csv":
            if path.name.startswith("marcus_") or path.name.startswith("partner_"):
                counts[path.name] = sum(1 for _ in path.open()) 
            else:
                counts[path.name] = len(pd.read_csv(path))
        elif path.suffix.lower() == ".xlsx":
            wb = load_workbook(path, read_only=True)
            counts[path.name] = len(wb.sheetnames)
            wb.close()
    return counts


def check_flaws(raw_dir: Path) -> dict[str, dict]:
    results: dict[str, dict] = {}

    sf = _read(raw_dir, "salesforce_accounts.csv")
    missing_mask = sf["cloud_provider"].map(_blank) | sf["tech_team_size"].map(_blank) | sf["industry"].map(_blank)
    missing_share = float(missing_mask.mean())
    customers = int((sf["account_type"] == "Customer").sum())
    prospects = int((sf["account_type"] == "Prospect").sum())
    domains = set(sf["domain"].astype(str))
    results["salesforce_missing_fields"] = {
        "ok": 0.30 <= missing_share <= 0.40
        and sf["cloud_provider"].map(_blank).any()
        and sf["tech_team_size"].map(_blank).any()
        and sf["industry"].map(_blank).any()
        and customers >= 160,
        "detail": {
            "accounts": len(sf),
            "customer_rows": customers,
            "prospect_rows": prospects,
            "missing_any_share": round(missing_share, 3),
            "missing_cloud": int(sf["cloud_provider"].map(_blank).sum()),
            "missing_tech_team_size": int(sf["tech_team_size"].map(_blank).sum()),
            "missing_industry": int(sf["industry"].map(_blank).sum()),
        },
    }
    results["salesforce_duplicate_accounts"] = {
        "ok": "acmehealth.com" in domains
        and "acme-labs.io" in domains
        and int(sf["is_duplicate_record"].astype(str).str.lower().isin(["true", "1"]).sum()) >= 12,
        "detail": {
            "acmehealth.com": "acmehealth.com" in domains,
            "acme-labs.io": "acme-labs.io" in domains,
            "duplicate_rows": int(sf["is_duplicate_record"].astype(str).str.lower().isin(["true", "1"]).sum()),
        },
    }

    apollo_files = sorted(raw_dir.glob("apollo_export_*.csv"))
    apollo = pd.concat([pd.read_csv(p) for p in apollo_files], ignore_index=True)
    inbound = _read(raw_dir, "inbound_signups.csv")
    canonical = _read(raw_dir, "_canonical_companies.csv")
    customer_domains = set(canonical.loc[canonical["is_customer"].astype(str).str.lower().isin(["true", "1"]), "canonical_domain"])
    customer_domains |= set(
        canonical.loc[canonical["is_customer"].astype(str).str.lower().isin(["true", "1"]), "alias_domain"].dropna().astype(str)
    ) - {""}

    def dirty_share(df: pd.DataFrame, email_col: str, title_col: str) -> float:
        personal = df[email_col].map(_is_personal)
        blank_title = df[title_col].map(_blank)
        return float((personal | blank_title).mean())

    apollo_dirty = dirty_share(apollo, "Email", "Title")
    inbound_dirty = dirty_share(inbound, "email", "job_title")
    apollo_titles = set(apollo["Title"].fillna("").astype(str).str.lower())
    inbound_titles = set(inbound["job_title"].fillna("").astype(str).str.lower())
    apollo_wrong = bool(apollo_titles & WRONG_SET)
    inbound_wrong = bool(inbound_titles & WRONG_SET)
    apollo_buyers = any(any(h in t for h in BUYER_HINTS) for t in apollo_titles)
    inbound_buyers = any(any(h in t for h in BUYER_HINTS) for t in inbound_titles)
    apollo_customer_hits = apollo["Website"].astype(str).isin(customer_domains).sum()
    inbound_customer_hits = inbound["company_domain"].astype(str).isin(customer_domains).sum()
    results["apollo_and_inbound_messiness"] = {
        "ok": 0.20 <= apollo_dirty <= 0.32
        and 0.20 <= inbound_dirty <= 0.32
        and apollo_wrong
        and inbound_wrong
        and apollo_buyers
        and inbound_buyers
        and apollo_customer_hits > 0
        and inbound_customer_hits > 0,
        "detail": {
            "apollo_rows": len(apollo),
            "apollo_dirty_share": round(apollo_dirty, 3),
            "inbound_rows": len(inbound),
            "inbound_dirty_share": round(inbound_dirty, 3),
            "apollo_wrong_personas": apollo_wrong,
            "inbound_wrong_personas": inbound_wrong,
            "apollo_real_buyers": apollo_buyers,
            "inbound_real_buyers": inbound_buyers,
            "apollo_existing_customer_rows": int(apollo_customer_hits),
            "inbound_existing_customer_rows": int(inbound_customer_hits),
        },
    }

    hs_contacts = _read(raw_dir, "hubspot_contacts.csv")
    hs_contacts["created_date"] = pd.to_datetime(hs_contacts["created_date"])
    qualified = hs_contacts[
        (hs_contacts["lead_status"] == "Qualified")
        & (hs_contacts["created_date"] >= pd.Timestamp(LAST_MONTH_START))
        & (hs_contacts["created_date"] <= pd.Timestamp(LAST_MONTH_END))
    ]
    opps = _read(raw_dir, "salesforce_opportunities.csv")
    demo_stages = {"Demo Scheduled", "Demo Completed", "Demo Held"}
    opps["demo_date"] = pd.to_datetime(opps["demo_date"], errors="coerce")
    demos = opps[
        opps["stage"].isin(demo_stages)
        & (opps["demo_date"] >= pd.Timestamp(LAST_MONTH_START))
        & (opps["demo_date"] <= pd.Timestamp(LAST_MONTH_END))
    ]
    conflicts = _read(raw_dir, "crm_sync_conflicts.csv")
    results["hubspot_salesforce_conflicts"] = {
        "ok": len(qualified) == N_HUBSPOT_QUALIFIED_LAST_MONTH
        and len(demos) == N_SALESFORCE_DEMOS_LAST_MONTH
        and len(conflicts) >= 20,
        "detail": {
            "hubspot_qualified_leads_last_month": int(len(qualified)),
            "salesforce_demos_last_month": int(len(demos)),
            "status_conflict_rows": int(len(conflicts)),
        },
    }

    billing = _read(raw_dir, "salesforce_billing.csv")
    stripe_subs = _read(raw_dir, "stripe_subscriptions.csv")
    merged = billing.merge(stripe_subs, on="company_key", how="left")
    in_both = merged[merged["plan_tier"].notna()]
    disagree = in_both[
        (in_both["sf_plan_tier"].astype(str) != in_both["plan_tier"].astype(str))
        | (in_both["sf_contract_value"].astype(float) != in_both["annual_contract_value"].astype(float))
    ]
    enterprise = billing[billing["sf_plan_tier"] == "Enterprise"]
    enterprise_in_stripe = enterprise["company_key"].isin(set(stripe_subs["company_key"])).sum()
    disagree_share = float(len(disagree) / max(len(billing), 1))
    results["stripe_salesforce_drift"] = {
        "ok": 0.15 <= disagree_share <= 0.25 and int(enterprise_in_stripe) == 0 and len(enterprise) > 0,
        "detail": {
            "paying_accounts": int(len(billing)),
            "accounts_in_stripe": int(len(in_both)),
            "plan_or_acv_disagreements": int(len(disagree)),
            "disagreement_share_of_paying_accounts": round(disagree_share, 3),
            "enterprise_accounts": int(len(enterprise)),
            "enterprise_accounts_in_stripe": int(enterprise_in_stripe),
        },
    }

    usage = _read(raw_dir, "snowflake_usage_daily.csv")
    usage["usage_date"] = pd.to_datetime(usage["usage_date"])
    at_risk_keys = set(canonical.loc[canonical["at_risk"].astype(str).str.lower().isin(["true", "1"]), "company_key"])
    expansion_keys = set(
        canonical.loc[canonical["expansion_trigger"].astype(str).str.lower().isin(["true", "1"]), "company_key"]
    )
    drop_ok = True
    drop_examples = []
    for key in sorted(at_risk_keys):
        series = usage[usage["company_key"] == key].sort_values("usage_date")
        if series.empty:
            drop_ok = False
            continue
        early = series.iloc[:30]["daily_scans"].mean()
        late = series.iloc[-30:]["daily_scans"].mean()
        drop_examples.append({"company_key": key, "early_avg_scans": round(float(early), 1), "late_avg_scans": round(float(late), 1)})
        if late > early * 0.6:
            drop_ok = False
    expansion_ok = False
    expansion_max = {}
    for key in sorted(expansion_keys):
        series = usage[usage["company_key"] == key]
        max_servers = int(series["connected_servers"].max()) if not series.empty else 0
        expansion_max[key] = max_servers
        if max_servers >= 6 and (series["plan_tier"] == "Team").all():
            expansion_ok = True
    results["snowflake_usage_signals"] = {
        "ok": drop_ok
        and expansion_ok
        and {"daily_scans", "connected_servers"}.issubset(usage.columns)
        and len(at_risk_keys) >= 1,
        "detail": {
            "usage_rows": int(len(usage)),
            "at_risk_accounts": len(at_risk_keys),
            "scan_drop_examples": drop_examples[:3],
            "team_expansion_max_servers": expansion_max,
        },
    }

    tickets = _read(raw_dir, "zendesk_tickets.csv")
    open_setup = tickets[(tickets["ticket_type"] == "setup") & (tickets["status"] == "open")]
    open_setup_counts = open_setup.groupby("company_key").size()
    piled = open_setup_counts[open_setup_counts >= 20]
    results["zendesk_setup_backlog"] = {
        "ok": set(tickets["ticket_type"]) >= {"setup", "support"} and len(piled) >= 1,
        "detail": {
            "ticket_rows": int(len(tickets)),
            "setup_tickets": int((tickets["ticket_type"] == "setup").sum()),
            "support_tickets": int((tickets["ticket_type"] == "support").sum()),
            "accounts_with_20plus_open_setup": int(len(piled)),
            "max_open_setup_on_one_account": int(open_setup_counts.max()) if len(open_setup_counts) else 0,
        },
    }

    xlsx = raw_dir / "marcus_implementation_tracker.xlsx"
    csv_path = raw_dir / "marcus_implementation_tracker.csv"
    wb = load_workbook(xlsx)
    sheet_count = len(wb.sheetnames)
    headers = []
    blank_rows = 0
    messy_dates = False
    health_notes = False
    date_tokens = ("waiting on it", "tbd", "10/4")
    health_tokens = ("red", "yellow", "yelow", "green", "g")
    for sheet in wb.sheetnames:
        ws = wb[sheet]
        header_row = [str(c.value).strip() if c.value is not None else "" for c in ws[3]]
        headers.append(tuple(header_row))
        for row in ws.iter_rows(min_row=4, values_only=True):
            values = ["" if v is None else str(v) for v in row]
            if all(v.strip() == "" for v in values):
                blank_rows += 1
            joined = " ".join(values).lower()
            if any(tok in joined for tok in date_tokens):
                messy_dates = True
            if any(tok in joined for tok in health_tokens):
                health_notes = True
    wb.close()
    csv_text = csv_path.read_text().lower()
    inconsistent_headers = len(set(headers)) >= 8
    results["marcus_implementation_tracker"] = {
        "ok": sheet_count == 14
        and blank_rows >= 5
        and messy_dates
        and health_notes
        and inconsistent_headers
        and "waiting on it" in csv_text
        and "tbd" in csv_text
        and "10/4" in csv_text,
        "detail": {
            "xlsx_tabs": sheet_count,
            "blank_rows": blank_rows,
            "distinct_header_rows": len(set(headers)),
            "messy_dates_present": messy_dates,
            "health_notes_present": health_notes,
        },
    }

    partner = raw_dir / "partner_risk_weekly_2026-12-21.csv"
    partner_text = partner.read_text()
    partner_lines = partner_text.splitlines()
    results["partner_weekly_risk_csv"] = {
        "ok": partner.exists()
        and "account_id" not in partner_text.lower()
        and "Domain??" in partner_text
        and "Severity (H/M/L)" in partner_text
        and len(partner_lines) >= 20,
        "detail": {
            "file": partner.name,
            "lines": len(partner_lines),
            "has_clean_account_id_schema": "account_id" in partner_text.lower(),
            "messy_headers": "Domain??" in partner_text,
        },
    }

    return results


def summarize(raw_dir: Path) -> dict:
    counts = collect_row_counts(raw_dir)
    flaws = check_flaws(raw_dir)
    normalized = {}
    for name, result in flaws.items():
        normalized[name] = {
            "ok": bool(result["ok"]),
            "detail": result["detail"],
        }
    return {
        "row_counts": counts,
        "flaws": normalized,
        "all_flaws_present": all(item["ok"] for item in normalized.values()),
    }


def _json_default(value):
    if hasattr(value, "item"):
        return value.item()
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def write_summary(raw_dir: Path, dest: Path | None = None) -> dict:
    summary = summarize(raw_dir)
    dest = dest or (raw_dir / "milestone0_validation.json")
    dest.write_text(json.dumps(summary, indent=2, default=_json_default) + "\n")
    return summary
