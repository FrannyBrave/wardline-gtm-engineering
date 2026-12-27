from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd

from pipelines.build3.constants import CATEGORY_SYNC_CONFLICT, FUNNEL_QUALIFIED_DEMO, FUNNEL_QUALIFIED_NO_DEMO, FUNNEL_QUALIFIED_NO_OPP
from pipelines.build3.patches import patch_is_valid
from pipelines.build3.revenue import reconcile_revenue, revenue_totals
from pipelines.build3.run import run_build3

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
PROCESSED = REPO / "data" / "processed"
REFERENCE = REPO / "data" / "reference"
DB = REPO / "data" / "wardline.duckdb"

PROTECTED_FILES = [
    *(RAW.glob("*")),
    PROCESSED / "verified_security_buyers.csv",
    PROCESSED / "instantly_outbound_buyers.csv",
    PROCESSED / "hubspot_outbound_buyers.csv",
    PROCESSED / "build1_rejection_suppression_log.csv",
    PROCESSED / "build1_row_decisions.csv",
    PROCESSED / "build1_funnel_summary.json",
    PROCESSED / "build2_routed_signals.csv",
    PROCESSED / "build2_slack_alerts.json",
    PROCESSED / "build2_suppression_log.csv",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _protected_hashes() -> dict[str, str]:
    return {str(path.relative_to(REPO)): _sha256(path) for path in PROTECTED_FILES if path.is_file()}


def _run_isolated(tmp_path: Path) -> tuple[dict, Path]:
    processed = tmp_path / "processed"
    processed.mkdir()
    db_copy = tmp_path / "wardline.duckdb"
    shutil.copy(DB, db_copy)
    summary = run_build3(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=db_copy,
        load_warehouse=True,
    )
    return summary, processed


def test_stripe_salesforce_tier_and_dollar_variance() -> None:
    billing = pd.read_csv(RAW / "salesforce_billing.csv")
    customers = pd.read_csv(RAW / "stripe_customers.csv")
    subs = pd.read_csv(RAW / "stripe_subscriptions.csv")
    invoices = pd.read_csv(RAW / "stripe_invoices.csv")
    revenue = reconcile_revenue(billing, customers, subs, invoices, {})
    totals = revenue_totals(revenue)
    both = billing.merge(subs, on="company_key")
    expected_mismatches = int((both["sf_plan_tier"] != both["plan_tier"]).sum())
    expected_drift = float((both["annual_contract_value"] - both["sf_contract_value"]).sum())
    assert totals["tier_mismatch_accounts"] == expected_mismatches
    assert totals["total_arr_drift"] == expected_drift
    assert totals["billing_accounts"] == len(billing)
    drifted = revenue[revenue["dollar_variance"].astype(float) != 0]
    assert (drifted["stripe_acv"].astype(float) != drifted["sf_acv"].astype(float)).all()


def test_build3_accounts_for_conflicts_and_billing(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    assert summary["conflicts_unaccounted"] == 0
    assert summary["conflicts_accounted"] == summary["conflicts_source"] == 202
    assert summary["billing_accounts_unaccounted"] == 0
    assert summary["billing_accounts_accounted"] == 160
    crm = pd.read_csv(processed / "build3_crm_reconciliation.csv")
    assert (crm["category"] == CATEGORY_SYNC_CONFLICT).sum() == 202
    revenue = pd.read_csv(processed / "build3_revenue_reconciliation.csv")
    assert set(pd.read_csv(RAW / "salesforce_billing.csv")["company_key"]) == set(revenue["company_key"])


def test_funnel_audit_totals(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    funnel = pd.read_csv(processed / "build3_funnel_audit.csv")
    contacts = pd.read_csv(RAW / "hubspot_contacts.csv")
    deals = pd.read_csv(RAW / "hubspot_deals.csv")
    opps = pd.read_csv(RAW / "salesforce_opportunities.csv")
    assert summary["funnel_contacts_accounted"] == len(contacts)
    assert summary["funnel_deals_accounted"] == len(deals)
    assert summary["funnel_opps_accounted"] == len(opps)
    assert summary["funnel"]["hubspot_qualified_leads"] == 340
    assert summary["funnel"]["salesforce_demos"] == 65
    qualified = funnel[funnel["reason_code"].isin([FUNNEL_QUALIFIED_DEMO, FUNNEL_QUALIFIED_NO_DEMO, FUNNEL_QUALIFIED_NO_OPP])]
    assert len(qualified) == 340
    assert len(funnel) == len(contacts) + len(deals) + len(opps)


def test_build3_idempotent_rerun(tmp_path: Path) -> None:
    summary1, processed = _run_isolated(tmp_path)
    names = (
        "build3_crm_reconciliation.csv",
        "build3_revenue_reconciliation.csv",
        "build3_funnel_audit.csv",
        "build3_sync_patch_plan.json",
    )
    hashes1 = {name: _sha256(processed / name) for name in names}
    summary2 = run_build3(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=tmp_path / "wardline.duckdb",
        load_warehouse=True,
    )
    hashes2 = {name: _sha256(processed / name) for name in names}
    assert hashes1 == hashes2
    assert summary1["patch_count"] == summary2["patch_count"]
    assert summary1["revenue"]["trustworthy_arr"] == summary2["revenue"]["trustworthy_arr"]


def test_patch_payloads_are_valid_and_dry_run(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    plan = json.loads((processed / "build3_sync_patch_plan.json").read_text())
    assert plan["dry_run"] is True
    assert plan["patch_count"] == len(plan["patches"])
    assert plan["patches"]
    ids = [patch["patch_id"] for patch in plan["patches"]]
    assert len(ids) == len(set(ids))
    for patch in plan["patches"]:
        assert patch_is_valid(patch)
        assert patch["dry_run"] is True
    assert summary["invalid_patches"] == 0


def test_build3_does_not_edit_raw_or_prior_builds(tmp_path: Path) -> None:
    before = _protected_hashes()
    _run_isolated(tmp_path)
    after = _protected_hashes()
    assert before == after
