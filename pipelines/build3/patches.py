"""Deterministic dry-run CRM and billing sync patch payloads."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

from pipelines.build3.constants import (
    CATEGORY_DUPLICATE_ALIAS,
    CATEGORY_STAGE_DRIFT,
    REV_ACV_DRIFT,
    REV_TIER_MISMATCH,
    SF_TO_HS_STATUS,
    SOR_HUBSPOT,
    SOR_SALESFORCE,
    SOR_STRIPE_SELF_SERVE,
)

REQUIRED_PATCH_FIELDS = (
    "patch_id",
    "target_system",
    "object_type",
    "object_id",
    "canonical_domain",
    "field",
    "current_value",
    "proposed_value",
    "system_of_record",
    "reason",
    "dry_run",
)


def _patch_id(*parts: object) -> str:
    raw = "|".join("" if part is None else str(part) for part in parts)
    return "patch:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def build_patch_plan(crm: pd.DataFrame, revenue: pd.DataFrame) -> dict:
    patches: list[dict] = []

    stage_rows = crm[crm["category"] == CATEGORY_STAGE_DRIFT]
    for row in stage_rows.itertuples(index=False):
        proposed = SF_TO_HS_STATUS.get(str(row.salesforce_value), str(row.salesforce_value))
        patches.append(
            {
                "patch_id": _patch_id("hubspot", row.hubspot_id, "lifecycle_stage", proposed),
                "target_system": "hubspot",
                "object_type": "company",
                "object_id": row.hubspot_id,
                "canonical_domain": row.canonical_domain,
                "field": "lifecycle_stage",
                "current_value": row.hubspot_value,
                "proposed_value": proposed,
                "system_of_record": SOR_SALESFORCE,
                "reason": CATEGORY_STAGE_DRIFT,
                "dry_run": True,
                "overwrite_protection": "no_write_without_revops_approval",
            }
        )

    alias_rows = crm[(crm["category"] == CATEGORY_DUPLICATE_ALIAS) & (crm["record_type"] == "hubspot_company")]
    for row in alias_rows.itertuples(index=False):
        patches.append(
            {
                "patch_id": _patch_id("hubspot", row.hubspot_id, "domain", row.salesforce_value),
                "target_system": "hubspot",
                "object_type": "company",
                "object_id": row.hubspot_id,
                "canonical_domain": row.canonical_domain,
                "field": "domain",
                "current_value": row.hubspot_value,
                "proposed_value": row.salesforce_value,
                "system_of_record": SOR_SALESFORCE,
                "reason": CATEGORY_DUPLICATE_ALIAS,
                "dry_run": True,
                "overwrite_protection": "no_write_without_revops_approval",
            }
        )

    drift_rows = revenue[revenue["discrepancy_codes"].astype(str).str.contains(f"{REV_TIER_MISMATCH}|{REV_ACV_DRIFT}")]
    for row in drift_rows.itertuples(index=False):
        if str(row.stripe_plan_tier):
            patches.append(
                {
                    "patch_id": _patch_id("salesforce", row.company_key, "plan_tier", row.stripe_plan_tier),
                    "target_system": "salesforce",
                    "object_type": "account_billing",
                    "object_id": row.company_key,
                    "canonical_domain": row.canonical_domain,
                    "field": "plan_tier",
                    "current_value": row.sf_plan_tier,
                    "proposed_value": row.stripe_plan_tier,
                    "system_of_record": SOR_STRIPE_SELF_SERVE,
                    "reason": REV_TIER_MISMATCH,
                    "dry_run": True,
                    "overwrite_protection": "finance_review_required_stripe_self_serve_upgrade",
                }
            )
            patches.append(
                {
                    "patch_id": _patch_id("salesforce", row.company_key, "contract_value", row.stripe_acv),
                    "target_system": "salesforce",
                    "object_type": "account_billing",
                    "object_id": row.company_key,
                    "canonical_domain": row.canonical_domain,
                    "field": "contract_value",
                    "current_value": row.sf_acv,
                    "proposed_value": row.stripe_acv,
                    "system_of_record": SOR_STRIPE_SELF_SERVE,
                    "reason": REV_ACV_DRIFT,
                    "dry_run": True,
                    "overwrite_protection": "finance_review_required_stripe_self_serve_upgrade",
                }
            )

    patches.sort(key=lambda item: item["patch_id"])
    return {
        "dry_run": True,
        "system_of_record_rules": {
            "account_ownership": SOR_SALESFORCE,
            "opportunity_stage": SOR_SALESFORCE,
            "billing_manual_invoice": SOR_SALESFORCE,
            "billing_self_serve_upgrade": SOR_STRIPE_SELF_SERVE,
            "marketing_attribution": SOR_HUBSPOT,
            "engagement": SOR_HUBSPOT,
        },
        "patch_count": len(patches),
        "patches": patches,
    }


def write_patch_plan(path: Path, plan: dict) -> None:
    path.write_text(json.dumps(plan, indent=2, sort_keys=True) + "\n")


def patch_is_valid(patch: dict) -> bool:
    if not all(field in patch for field in REQUIRED_PATCH_FIELDS):
        return False
    if patch.get("dry_run") is not True:
        return False
    if not str(patch.get("patch_id") or "").startswith("patch:"):
        return False
    return True
