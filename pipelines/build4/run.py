"""Build 4 orchestrator: parse onboarding, score health, and emit save alerts."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build1.domains import resolve_canonical_domain
from pipelines.build3.identity import load_alias_map, primary_salesforce_accounts
from pipelines.build4.alerts import alert_is_valid, build_alerts, write_alerts
from pipelines.build4.constants import AS_OF_DATE, EXPECTED_TABS
from pipelines.build4.ingest import load_sources
from pipelines.build4.marcus import build_name_index, parse_marcus_workbook
from pipelines.build4.score import score_customers
from pipelines.build4.signals import aggregate_zendesk, analyze_usage
from pipelines.build4.warehouse import load_build4_into_duckdb
from datetime import date

from wardline.config import AS_OF_DATE as CONFIG_AS_OF
from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.incremental import delta_counts, fingerprint
from wardline.state import (
    classify_keys,
    known_ids,
    record_processed_keys,
    remember_ids,
    resolve_state_path,
    set_watermark,
)


def run_build4(
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    load_warehouse: bool = True,
    incremental: bool = False,
    as_of: date | None = None,
    state_path: Path | None = None,
) -> dict:
    as_of = as_of or CONFIG_AS_OF
    state_path = resolve_state_path(state_path or db_path)
    sources = load_sources(db_path, raw_dir, processed_dir, reference_dir)
    source_keys: dict[str, str] = {}
    tickets = sources["zendesk_tickets"]
    for row in tickets.to_dict(orient="records"):
        source_keys[f"ticket:{row.get('ticket_id')}"] = fingerprint(
            [row.get("status"), row.get("ticket_type"), row.get("company_key")]
        )
    usage = sources["snowflake_usage_daily"]
    if not usage.empty:
        latest = usage.sort_values("usage_date").groupby("company_key", as_index=False).tail(1)
        for row in latest.to_dict(orient="records"):
            source_keys[f"usage:{row.get('company_key')}"] = fingerprint(
                [row.get("usage_date"), row.get("daily_scans"), row.get("connected_servers")]
            )
    classified = classify_keys("build4", source_keys, state_path) if incremental else {
        "new": list(source_keys),
        "changed": [],
        "skipped": [],
    }
    already_alerted = known_ids("state.churn_alerts", "alert_key", state_path) if incremental else set()
    salesforce = sources["salesforce_accounts"]
    alias_map = load_alias_map(salesforce, sources["domain_aliases"])
    name_index = build_name_index(salesforce, alias_map)
    primary = primary_salesforce_accounts(salesforce)
    customers = primary[primary["account_type"].astype(str).str.lower() == "customer"].copy()

    onboarding, marcus_stats = parse_marcus_workbook(
        raw_dir / "marcus_implementation_tracker.xlsx",
        alias_map,
        name_index,
    )
    name_by_domain = {
        resolve_canonical_domain(row.domain, alias_map): row.account_name for row in primary.itertuples(index=False)
    }
    if not onboarding.empty:
        onboarding["canonical_account_name"] = onboarding["canonical_domain"].map(name_by_domain).fillna(onboarding["account_name"])
        onboarding = onboarding.sort_values(["source_tab", "source_row"]).reset_index(drop=True)

    zendesk = aggregate_zendesk(sources["zendesk_tickets"], alias_map)
    usage = analyze_usage(
        sources["snowflake_usage_daily"],
        customers,
        alias_map,
        pd.Timestamp(AS_OF_DATE),
    )
    health = score_customers(customers, onboarding, zendesk, usage, sources["revenue"], alias_map)
    alerts = build_alerts(health)

    processed_dir.mkdir(parents=True, exist_ok=True)
    onboarding.to_csv(processed_dir / "build4_onboarding_normalized.csv", index=False)
    health.to_csv(processed_dir / "build4_customer_health.csv", index=False)
    new_alerts = alerts
    if incremental:
        new_alerts = []
        for alert in alerts:
            key = f"{alert.get('canonical_domain')}|{alert.get('health_score')}"
            if key not in already_alerted:
                new_alerts.append(alert)
        if not classified["new"] and not classified["changed"]:
            new_alerts = []
        remember_ids(
            "state.churn_alerts",
            "alert_key",
            [f"{alert.get('canonical_domain')}|{alert.get('health_score')}" for alert in alerts],
            as_of.isoformat(),
            state_path=state_path,
        )
        record_processed_keys("build4", source_keys, as_of.isoformat(), state_path)
        set_watermark("build4", as_of.isoformat(), state_path)
    write_alerts(processed_dir / "build4_churn_alerts.json", alerts)

    if load_warehouse:
        load_build4_into_duckdb(processed_dir, db_path)

    revenue = sources["revenue"]
    true_arr_lookup = revenue.set_index("company_key")["recommended_acv"].astype(float).to_dict()
    arr_mismatch = 0
    for row in health.itertuples(index=False):
        expected = float(true_arr_lookup.get(row.company_key, 0))
        if abs(float(row.true_arr) - expected) > 0.01:
            arr_mismatch += 1
        if row.health_score == "Red" and abs(float(row.true_arr_at_risk) - expected) > 0.01:
            arr_mismatch += 1
        if row.health_score != "Red" and float(row.true_arr_at_risk) != 0:
            arr_mismatch += 1

    red = health[health["health_score"] == "Red"]
    top_red = (
        red.sort_values(["true_arr_at_risk", "canonical_domain"], ascending=[False, True])
        .head(8)[["canonical_account_name", "canonical_domain", "true_arr", "true_arr_at_risk", "risk_drivers", "csm", "renewal_date"]]
        .to_dict(orient="records")
    )

    summary = {
        "tabs_parsed": marcus_stats["tabs_parsed"],
        "expected_tabs_present": marcus_stats["expected_tabs_present"],
        "tab_names": marcus_stats["tab_names"],
        "marcus_customer_rows": marcus_stats["customer_rows"],
        "marcus_blank_rows": marcus_stats["blank_rows"],
        "marcus_mapped_rows": marcus_stats["mapped_customer_rows"],
        "marcus_unmapped_rows": marcus_stats["unmapped_customer_rows"],
        "onboarding_rows": int(len(onboarding)),
        "paying_customers_scored": int(len(health)),
        "health_breakdown": health["health_score"].value_counts().to_dict() if not health.empty else {},
        "high_friction_accounts": int(health["high_friction"].sum()) if not health.empty else 0,
        "usage_decay_accounts": int(health["usage_decay"].sum()) if not health.empty else 0,
        "renewal_window_accounts": int(health["renewal_window_40_70"].sum()) if not health.empty else 0,
        "early_warning_accounts": int(health["early_warning"].sum()) if not health.empty else 0,
        "true_arr_at_risk": float(health["true_arr_at_risk"].sum()) if not health.empty else 0.0,
        "true_arr_total": float(health["true_arr"].sum()) if not health.empty else 0.0,
        "arr_mismatches": arr_mismatch,
        "alerts": int(len(new_alerts) if incremental else len(alerts)),
        "new_alerts": int(len(new_alerts) if incremental else len(alerts)),
        "invalid_alerts": int(sum(1 for alert in alerts if not alert_is_valid(alert))),
        **delta_counts(classified, len(source_keys)),
        "patches": 0,
        "top_at_risk_accounts": top_red,
        "expected_tab_count": len(EXPECTED_TABS),
    }
    return summary


def print_summary(summary: dict) -> None:
    print("Build 4: onboarding tracker and churn early-warning")
    print("\nMarcus tracker")
    print(f"  Tabs parsed:            {summary['tabs_parsed']} / {summary['expected_tab_count']}")
    print(f"  Customer rows parsed:   {summary['marcus_customer_rows']}")
    print(f"  Blank rows accounted:   {summary['marcus_blank_rows']}")
    print(f"  Mapped customer rows:   {summary['marcus_mapped_rows']}")
    print(f"  Unmapped customer rows: {summary['marcus_unmapped_rows']}")
    print(f"  Onboarding output rows: {summary['onboarding_rows']}")
    print("\nCustomer health")
    print(f"  Paying customers scored: {summary['paying_customers_scored']}")
    for key, count in sorted(summary["health_breakdown"].items()):
        print(f"  {key}: {count}")
    print(f"  High-friction 20+ setup: {summary['high_friction_accounts']}")
    print(f"  Usage decay accounts:    {summary['usage_decay_accounts']}")
    print(f"  Renewal window 40-70d:   {summary['renewal_window_accounts']}")
    print(f"  Early-warning (window + drop): {summary['early_warning_accounts']}")
    print(f"  True ARR total:          ${summary['true_arr_total']:,.0f}")
    print(f"  True ARR at Risk:        ${summary['true_arr_at_risk']:,.0f}")
    print(f"  ARR mismatches vs Build 3: {summary['arr_mismatches']}")
    print("\nTop at-risk accounts")
    for row in summary["top_at_risk_accounts"]:
        print(
            f"  {row['canonical_account_name']} ({row['canonical_domain']}): "
            f"${float(row['true_arr_at_risk']):,.0f} · CSM {row['csm']} · "
            f"renewal {row['renewal_date']} · {row['risk_drivers']}"
        )
    print("\nAlerts")
    print(f"  Save-playbook alerts: {summary['alerts']}")
    print(f"  Invalid alerts:       {summary['invalid_alerts']}")
