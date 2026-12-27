"""Stripe vs Salesforce billing and ARR reconciliation."""

from __future__ import annotations

import pandas as pd

from pipelines.build3.constants import (
    REV_ACV_DRIFT,
    REV_EXPECTED_MANUAL,
    REV_IN_SYNC,
    REV_MISSING_SUBSCRIPTION,
    REV_STRIPE_ONLY,
    REV_TIER_MISMATCH,
    REV_UNPAID_INVOICE,
    SOR_SALESFORCE,
    SOR_STRIPE_SELF_SERVE,
)
from pipelines.build3.identity import canonical_domain


def _num(value: object) -> float:
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return 0.0
    return float(value)


def reconcile_revenue(
    billing: pd.DataFrame,
    stripe_customers: pd.DataFrame,
    stripe_subscriptions: pd.DataFrame,
    stripe_invoices: pd.DataFrame,
    alias_map: dict[str, str],
) -> pd.DataFrame:
    subs = stripe_subscriptions.copy()
    invoices = stripe_invoices.copy()
    customers = stripe_customers.copy()
    invoice_status = (
        invoices.groupby("company_key")["status"].apply(lambda values: ",".join(sorted(set(map(str, values))))).to_dict()
        if not invoices.empty
        else {}
    )
    unpaid_keys = set(invoices.loc[invoices["status"].astype(str).str.lower() != "paid", "company_key"].astype(str)) if not invoices.empty else set()

    rows: list[dict] = []
    billing_keys = set(billing["company_key"].astype(str))
    for row in billing.itertuples(index=False):
        key = str(row.company_key)
        sub = subs[subs["company_key"].astype(str) == key]
        in_stripe = not sub.empty
        sf_tier = str(row.sf_plan_tier)
        sf_acv = _num(row.sf_contract_value)
        stripe_tier = str(sub.iloc[0]["plan_tier"]) if in_stripe else ""
        stripe_acv = _num(sub.iloc[0]["annual_contract_value"]) if in_stripe else 0.0
        billing_source = str(row.billing_source)
        codes: list[str] = []

        if sf_tier == "Team" and not in_stripe:
            codes.append(REV_MISSING_SUBSCRIPTION)
        elif sf_tier in {"Growth", "Enterprise"} and not in_stripe:
            codes.append(REV_EXPECTED_MANUAL)
        if in_stripe and stripe_tier != sf_tier:
            codes.append(REV_TIER_MISMATCH)
        if in_stripe and stripe_acv != sf_acv:
            codes.append(REV_ACV_DRIFT)
        if key in unpaid_keys:
            codes.append(REV_UNPAID_INVOICE)
        if not codes:
            codes.append(REV_IN_SYNC)

        if in_stripe:
            recommended_acv = stripe_acv
            recommended_source = SOR_STRIPE_SELF_SERVE
            billing_motion = "self_serve_or_stripe_upgrade"
        else:
            recommended_acv = sf_acv
            recommended_source = SOR_SALESFORCE
            billing_motion = "manual_invoice"

        dollar_variance = (stripe_acv - sf_acv) if in_stripe else 0.0
        rows.append(
            {
                "company_key": key,
                "account_name": row.account_name,
                "canonical_domain": canonical_domain(row.domain, alias_map),
                "billing_motion": billing_motion,
                "billing_source": billing_source,
                "sf_plan_tier": sf_tier,
                "stripe_plan_tier": stripe_tier,
                "sf_acv": sf_acv,
                "stripe_acv": stripe_acv if in_stripe else "",
                "recommended_acv": recommended_acv,
                "recommended_source": recommended_source,
                "dollar_variance": dollar_variance,
                "tier_mismatch": REV_TIER_MISMATCH in codes,
                "missing_subscription": REV_MISSING_SUBSCRIPTION in codes,
                "invoice_status": invoice_status.get(key, "no_stripe_invoice"),
                "discrepancy_codes": "|".join(codes),
                "in_stripe": in_stripe,
            }
        )

    stripe_only = customers[~customers["company_key"].astype(str).isin(billing_keys)]
    for row in stripe_only.itertuples(index=False):
        key = str(row.company_key)
        sub = subs[subs["company_key"].astype(str) == key]
        stripe_acv = _num(sub.iloc[0]["annual_contract_value"]) if not sub.empty else 0.0
        rows.append(
            {
                "company_key": key,
                "account_name": row.name,
                "canonical_domain": canonical_domain(row.domain, alias_map),
                "billing_motion": "stripe_only",
                "billing_source": "stripe",
                "sf_plan_tier": "",
                "stripe_plan_tier": str(sub.iloc[0]["plan_tier"]) if not sub.empty else "",
                "sf_acv": 0.0,
                "stripe_acv": stripe_acv,
                "recommended_acv": stripe_acv,
                "recommended_source": SOR_STRIPE_SELF_SERVE,
                "dollar_variance": stripe_acv,
                "tier_mismatch": True,
                "missing_subscription": False,
                "invoice_status": invoice_status.get(key, "no_stripe_invoice"),
                "discrepancy_codes": REV_STRIPE_ONLY,
                "in_stripe": True,
            }
        )

    out = pd.DataFrame(rows)
    return out.sort_values(["company_key"]).reset_index(drop=True)


def revenue_totals(revenue: pd.DataFrame) -> dict[str, float | int]:
    drifted = revenue[revenue["dollar_variance"].astype(float) != 0]
    return {
        "billing_accounts": int(len(revenue)),
        "salesforce_arr": float(revenue["sf_acv"].astype(float).sum()),
        "stripe_arr": float(pd.to_numeric(revenue["stripe_acv"], errors="coerce").fillna(0).sum()),
        "trustworthy_arr": float(revenue["recommended_acv"].astype(float).sum()),
        "total_arr_drift": float(revenue["dollar_variance"].astype(float).sum()),
        "tier_mismatch_accounts": int(revenue["tier_mismatch"].astype(str).str.lower().isin(["true", "1"]).sum()),
        "drifted_accounts": int(len(drifted)),
        "missing_subscriptions": int(revenue["missing_subscription"].astype(str).str.lower().isin(["true", "1"]).sum()),
        "unpaid_invoices": int(revenue["discrepancy_codes"].astype(str).str.contains(REV_UNPAID_INVOICE).sum()),
    }
