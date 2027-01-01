"""Build 3 orchestrator: CRM, funnel, and revenue reconciliation."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build3.crm import reconcile_crm
from pipelines.build3.funnel import audit_funnel, funnel_totals
from pipelines.build3.identity import load_alias_map
from pipelines.build3.ingest import load_sources
from pipelines.build3.patches import build_patch_plan, patch_is_valid, write_patch_plan
from pipelines.build3.revenue import reconcile_revenue, revenue_totals
from pipelines.build3.warehouse import load_build3_into_duckdb
from datetime import date

from wardline.config import AS_OF_DATE, DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.demo import latest_approvals
from wardline.incremental import delta_counts, fingerprint
from wardline.state import (
    classify_keys,
    known_ids,
    record_processed_keys,
    remember_ids,
    resolve_state_path,
    set_watermark,
)
from wardline.sync_log import read_sync_log


def run_build3(
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    load_warehouse: bool = True,
    incremental: bool = False,
    as_of: date | None = None,
    state_path: Path | None = None,
) -> dict:
    as_of = as_of or AS_OF_DATE
    state_path = resolve_state_path(state_path or db_path)
    sources = load_sources(db_path, raw_dir, reference_dir)
    source_keys: dict[str, str] = {}
    for row in sources["salesforce_billing"].to_dict(orient="records"):
        source_keys[f"billing:{row.get('company_key')}"] = fingerprint(
            [row.get("sf_plan_tier"), row.get("sf_contract_value")]
        )
    for row in sources["stripe_subscriptions"].to_dict(orient="records"):
        source_keys[f"stripe:{row.get('company_key')}"] = fingerprint(
            [row.get("plan_tier"), row.get("annual_contract_value")]
        )
    for row in sources["crm_sync_conflicts"].to_dict(orient="records"):
        source_keys[f"conflict:{row.get('salesforce_account_id')}:{row.get('hubspot_company_id')}"] = fingerprint(
            [row.get("salesforce_status"), row.get("hubspot_status"), row.get("conflict")]
        )
    classified = classify_keys("build3", source_keys, state_path) if incremental else {
        "new": list(source_keys),
        "changed": [],
        "skipped": [],
    }
    alias_map = load_alias_map(sources["salesforce_accounts"], sources["domain_aliases"])

    crm = reconcile_crm(
        sources["salesforce_accounts"],
        sources["hubspot_companies"],
        sources["crm_sync_conflicts"],
        alias_map,
    )
    funnel = audit_funnel(
        sources["hubspot_contacts"],
        sources["hubspot_deals"],
        sources["salesforce_opportunities"],
        sources["salesforce_accounts"],
        alias_map,
    )
    revenue = reconcile_revenue(
        sources["salesforce_billing"],
        sources["stripe_customers"],
        sources["stripe_subscriptions"],
        sources["stripe_invoices"],
        alias_map,
    )
    plan = build_patch_plan(crm, revenue)

    processed_dir.mkdir(parents=True, exist_ok=True)
    crm.to_csv(processed_dir / "build3_crm_reconciliation.csv", index=False)
    revenue.to_csv(processed_dir / "build3_revenue_reconciliation.csv", index=False)
    funnel.to_csv(processed_dir / "build3_funnel_audit.csv", index=False)
    already_proposed = known_ids("state.proposed_patches", "patch_id", state_path) if incremental else set()
    decided = set()
    if incremental:
        approvals = latest_approvals(state_path)
        if not approvals.empty:
            decided = set(
                approvals.loc[approvals["latest_decision"].isin(["approved", "rejected"]), "patch_id"].astype(str)
            )
        log = read_sync_log(state_path)
        if not log.empty and "patch_id" in log.columns:
            applied = log[log["result"].astype(str).isin(["matched", "mismatch", "skipped_applied"])]
            decided |= set(applied["patch_id"].astype(str))
    new_patches = [
        patch
        for patch in plan["patches"]
        if str(patch.get("patch_id")) not in already_proposed and str(patch.get("patch_id")) not in decided
    ]
    if incremental and not classified["new"] and not classified["changed"]:
        new_patches = []
    write_patch_plan(processed_dir / "build3_sync_patch_plan.json", plan)
    if incremental:
        remember_ids(
            "state.proposed_patches",
            "patch_id",
            [str(patch.get("patch_id")) for patch in plan["patches"]],
            as_of.isoformat(),
            state_path=state_path,
        )
        record_processed_keys("build3", source_keys, as_of.isoformat(), state_path)
        set_watermark("build3", as_of.isoformat(), state_path)

    if load_warehouse:
        load_build3_into_duckdb(processed_dir, db_path)

    conflict_ids = {
        f"conflict:{row.salesforce_account_id}:{row.hubspot_company_id}"
        for row in sources["crm_sync_conflicts"].itertuples(index=False)
    }
    accounted_conflicts = set(crm.loc[crm["category"] == "CRM_SYNC_CONFLICT", "accounted_conflict_id"].astype(str))
    billing_keys = set(sources["salesforce_billing"]["company_key"].astype(str))
    revenue_keys = set(revenue["company_key"].astype(str))
    funnel_contact_ids = set(
        funnel.loc[funnel["record_type"] == "hubspot_contact", "source_id"].astype(str)
    )
    funnel_deal_ids = set(funnel.loc[funnel["record_type"] == "hubspot_deal", "source_id"].astype(str))
    funnel_opp_ids = set(
        funnel.loc[funnel["record_type"] == "salesforce_opportunity", "source_id"].astype(str)
    )

    totals = revenue_totals(revenue)
    funnel_counts = funnel_totals(funnel)
    drifted = revenue[revenue["dollar_variance"].astype(float) != 0].copy()
    drifted["abs_variance"] = drifted["dollar_variance"].astype(float).abs()
    top_drift = (
        drifted.sort_values(["abs_variance", "company_key"], ascending=[False, True])
        .head(8)[["company_key", "account_name", "sf_plan_tier", "stripe_plan_tier", "sf_acv", "stripe_acv", "dollar_variance"]]
        .to_dict(orient="records")
    )

    summary = {
        "crm_rows": int(len(crm)),
        "crm_categories": crm["category"].value_counts().to_dict() if not crm.empty else {},
        "conflicts_source": int(len(sources["crm_sync_conflicts"])),
        "conflicts_accounted": int(len(conflict_ids & accounted_conflicts)),
        "conflicts_unaccounted": int(len(conflict_ids - accounted_conflicts)),
        "salesforce_accounts": int(len(sources["salesforce_accounts"])),
        "hubspot_companies": int(len(sources["hubspot_companies"])),
        "billing_accounts_source": int(len(billing_keys)),
        "billing_accounts_accounted": int(len(billing_keys & revenue_keys)),
        "billing_accounts_unaccounted": int(len(billing_keys - revenue_keys)),
        "funnel": funnel_counts,
        "funnel_contacts_accounted": int(len(set(sources["hubspot_contacts"]["hs_contact_id"].astype(str)) & funnel_contact_ids)),
        "funnel_deals_accounted": int(len(set(sources["hubspot_deals"]["hs_deal_id"].astype(str)) & funnel_deal_ids)),
        "funnel_opps_accounted": int(
            len(set(sources["salesforce_opportunities"]["opportunity_id"].astype(str)) & funnel_opp_ids)
        ),
        "revenue": totals,
        "top_drifted_accounts": top_drift,
        "patch_count": int(plan["patch_count"]),
        "invalid_patches": int(sum(1 for patch in plan["patches"] if not patch_is_valid(patch))),
        "dry_run": bool(plan["dry_run"]),
        **delta_counts(classified, len(source_keys)),
        "alerts": 0,
        "patches": int(len(new_patches) if incremental else plan["patch_count"]),
        "new_patches": int(len(new_patches) if incremental else plan["patch_count"]),
    }
    return summary


def print_summary(summary: dict) -> None:
    print("Build 3: CRM and revenue reconciliation")
    print("\nCRM conflicts categorized")
    for key, count in sorted(summary["crm_categories"].items(), key=lambda item: (-item[1], item[0])):
        print(f"  {key}: {count}")
    print(f"  Source sync conflicts accounted: {summary['conflicts_accounted']} / {summary['conflicts_source']}")
    print(f"  Billing accounts accounted:      {summary['billing_accounts_accounted']} / {summary['billing_accounts_source']}")

    revenue = summary["revenue"]
    print("\nRevenue / ARR")
    print(f"  Salesforce ARR:     ${revenue['salesforce_arr']:,.0f}")
    print(f"  Stripe ARR:         ${revenue['stripe_arr']:,.0f}")
    print(f"  Trustworthy ARR:    ${revenue['trustworthy_arr']:,.0f}")
    print(f"  Total ARR drift:    ${revenue['total_arr_drift']:,.0f}")
    print(f"  Tier mismatches:    {revenue['tier_mismatch_accounts']}")
    print(f"  Drifted accounts:   {revenue['drifted_accounts']}")
    print(f"  Missing Team subs:  {revenue['missing_subscriptions']}")
    print(f"  Unpaid invoices:    {revenue['unpaid_invoices']}")
    print("\nTop drifted accounts")
    for row in summary["top_drifted_accounts"]:
        print(
            f"  {row['account_name']} ({row['company_key']}): "
            f"SF {row['sf_plan_tier']} ${float(row['sf_acv']):,.0f} vs "
            f"Stripe {row['stripe_plan_tier']} ${float(row['stripe_acv']):,.0f} "
            f"variance ${float(row['dollar_variance']):,.0f}"
        )

    funnel = summary["funnel"]
    print("\nFunnel audit")
    print(f"  HubSpot contacts:              {funnel['hubspot_contacts']}")
    print(f"  HubSpot qualified leads:       {funnel['hubspot_qualified_leads']}")
    print(f"  Qualified mapped to SF demo:   {funnel['qualified_mapped_to_demo']}")
    print(f"  Qualified without SF demo:     {funnel['qualified_without_demo']}")
    print(f"  Salesforce demos:              {funnel['salesforce_demos']}")
    print(f"  Salesforce opportunities:      {funnel['salesforce_opportunities']}")
    print(f"  HubSpot deals:                 {funnel['hubspot_deals']}")
    print(f"  Funnel audit rows:             {funnel['audit_rows']}")
    print(
        "  Lead-to-demo disconnect: Marketing counted "
        f"{funnel['hubspot_qualified_leads']} qualified HubSpot leads; "
        f"Sales counted {funnel['salesforce_demos']} Salesforce demos."
    )

    print("\nDry-run patches")
    print(f"  Patch count:     {summary['patch_count']}")
    print(f"  Invalid patches: {summary['invalid_patches']}")
    print(f"  Dry run only:    {summary['dry_run']}")
