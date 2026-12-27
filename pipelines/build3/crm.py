"""HubSpot vs Salesforce CRM reconciliation."""

from __future__ import annotations

import pandas as pd

from pipelines.build3.constants import (
    CATEGORY_DUPLICATE_ALIAS,
    CATEGORY_IN_SYNC,
    CATEGORY_MISSING_HUBSPOT,
    CATEGORY_MISSING_SALESFORCE,
    CATEGORY_OWNER_MISMATCH,
    CATEGORY_STAGE_DRIFT,
    CATEGORY_SYNC_CONFLICT,
    HS_TO_SF_STATUS,
    SOR_HUBSPOT,
    SOR_SALESFORCE,
)
from pipelines.build3.identity import canonical_domain, primary_salesforce_accounts


def _blank(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def reconcile_crm(
    salesforce_accounts: pd.DataFrame,
    hubspot_companies: pd.DataFrame,
    conflicts: pd.DataFrame,
    alias_map: dict[str, str],
) -> pd.DataFrame:
    rows: list[dict] = []
    primary = primary_salesforce_accounts(salesforce_accounts)
    hs = hubspot_companies.copy()
    hs["canonical_domain"] = hs["domain"].map(lambda value: canonical_domain(value, alias_map))
    primary = primary.copy()
    primary["canonical_domain"] = primary["domain"].map(lambda value: canonical_domain(value, alias_map))

    hs_by_key = {str(row.company_key): row for row in hs.itertuples(index=False)}
    sf_by_key = {str(row.company_key): row for row in primary.itertuples(index=False)}

    for row in salesforce_accounts.itertuples(index=False):
        is_dup = str(getattr(row, "is_duplicate_record", False)).lower() in {"true", "1"}
        if not is_dup:
            continue
        rows.append(
            {
                "record_id": f"sf-alias:{row.account_id}",
                "record_type": "salesforce_account",
                "company_key": row.company_key,
                "canonical_domain": canonical_domain(row.domain, alias_map),
                "salesforce_id": row.account_id,
                "hubspot_id": "",
                "category": CATEGORY_DUPLICATE_ALIAS,
                "salesforce_value": f"{row.account_name}|{row.domain}",
                "hubspot_value": "",
                "system_of_record": SOR_SALESFORCE,
                "recommended_action": "Keep the Salesforce primary account and map the alias domain; do not create a second HubSpot company.",
                "accounted_conflict_id": "",
            }
        )

    for row in hs.itertuples(index=False):
        raw_domain = canonical_domain(row.domain, {})
        resolved = canonical_domain(row.domain, alias_map)
        if raw_domain and resolved and raw_domain != resolved:
            rows.append(
                {
                    "record_id": f"hs-alias:{row.hs_company_id}",
                    "record_type": "hubspot_company",
                    "company_key": row.company_key,
                    "canonical_domain": resolved,
                    "salesforce_id": "",
                    "hubspot_id": row.hs_company_id,
                    "category": CATEGORY_DUPLICATE_ALIAS,
                    "salesforce_value": resolved,
                    "hubspot_value": raw_domain,
                    "system_of_record": SOR_SALESFORCE,
                    "recommended_action": "Rewrite the HubSpot company domain to the Salesforce canonical domain.",
                    "accounted_conflict_id": "",
                }
            )

    all_keys = sorted(set(sf_by_key) | set(hs_by_key))
    for key in all_keys:
        sf_row = sf_by_key.get(key)
        hs_row = hs_by_key.get(key)
        canonical = ""
        if sf_row is not None:
            canonical = canonical_domain(sf_row.domain, alias_map)
        elif hs_row is not None:
            canonical = canonical_domain(hs_row.domain, alias_map)

        if sf_row is None:
            rows.append(
                {
                    "record_id": f"missing-sf:{key}",
                    "record_type": "account",
                    "company_key": key,
                    "canonical_domain": canonical,
                    "salesforce_id": "",
                    "hubspot_id": getattr(hs_row, "hs_company_id", ""),
                    "category": CATEGORY_MISSING_SALESFORCE,
                    "salesforce_value": "",
                    "hubspot_value": _blank(getattr(hs_row, "lifecycle_stage", "")),
                    "system_of_record": SOR_SALESFORCE,
                    "recommended_action": "Create the missing Salesforce account from the HubSpot company after RevOps review.",
                    "accounted_conflict_id": "",
                }
            )
            continue
        if hs_row is None:
            rows.append(
                {
                    "record_id": f"missing-hs:{key}",
                    "record_type": "account",
                    "company_key": key,
                    "canonical_domain": canonical,
                    "salesforce_id": sf_row.account_id,
                    "hubspot_id": "",
                    "category": CATEGORY_MISSING_HUBSPOT,
                    "salesforce_value": _blank(sf_row.account_status),
                    "hubspot_value": "",
                    "system_of_record": SOR_HUBSPOT,
                    "recommended_action": "Create the missing HubSpot company from the Salesforce account after Marketing review.",
                    "accounted_conflict_id": "",
                }
            )
            continue

        sf_status = _blank(sf_row.account_status)
        hs_status = _blank(hs_row.lifecycle_stage)
        mapped_hs = HS_TO_SF_STATUS.get(hs_status, hs_status)
        sf_owner = _blank(sf_row.owner_ae)
        hs_owner = _blank(hs_row.owner)
        issues = 0

        if mapped_hs != sf_status:
            issues += 1
            rows.append(
                {
                    "record_id": f"stage:{key}",
                    "record_type": "account",
                    "company_key": key,
                    "canonical_domain": canonical,
                    "salesforce_id": sf_row.account_id,
                    "hubspot_id": hs_row.hs_company_id,
                    "category": CATEGORY_STAGE_DRIFT,
                    "salesforce_value": sf_status,
                    "hubspot_value": hs_status,
                    "system_of_record": SOR_SALESFORCE,
                    "recommended_action": "Salesforce wins on opportunity/account stage. Dry-run update HubSpot lifecycle to the mapped Salesforce status.",
                    "accounted_conflict_id": "",
                }
            )
        if sf_owner and hs_owner and sf_owner != hs_owner:
            issues += 1
            rows.append(
                {
                    "record_id": f"owner:{key}",
                    "record_type": "account",
                    "company_key": key,
                    "canonical_domain": canonical,
                    "salesforce_id": sf_row.account_id,
                    "hubspot_id": hs_row.hs_company_id,
                    "category": CATEGORY_OWNER_MISMATCH,
                    "salesforce_value": sf_owner,
                    "hubspot_value": hs_owner,
                    "system_of_record": SOR_SALESFORCE,
                    "recommended_action": "Salesforce wins on account ownership. Keep the HubSpot BDR as marketing owner; do not overwrite the Salesforce AE.",
                    "accounted_conflict_id": "",
                }
            )
        if issues == 0:
            rows.append(
                {
                    "record_id": f"in-sync:{key}",
                    "record_type": "account",
                    "company_key": key,
                    "canonical_domain": canonical,
                    "salesforce_id": sf_row.account_id,
                    "hubspot_id": hs_row.hs_company_id,
                    "category": CATEGORY_IN_SYNC,
                    "salesforce_value": sf_status,
                    "hubspot_value": hs_status,
                    "system_of_record": SOR_SALESFORCE,
                    "recommended_action": "No CRM stage or owner patch required.",
                    "accounted_conflict_id": "",
                }
            )

    for idx, row in conflicts.iterrows():
        conflict_id = f"conflict:{row.get('salesforce_account_id')}:{row.get('hubspot_company_id')}"
        rows.append(
            {
                "record_id": conflict_id,
                "record_type": "crm_sync_conflict",
                "company_key": row.get("company_key"),
                "canonical_domain": "",
                "salesforce_id": row.get("salesforce_account_id"),
                "hubspot_id": row.get("hubspot_company_id"),
                "category": CATEGORY_SYNC_CONFLICT,
                "salesforce_value": _blank(row.get("salesforce_status")),
                "hubspot_value": _blank(row.get("hubspot_status")),
                "system_of_record": SOR_SALESFORCE,
                "recommended_action": "Resolve the overwrite conflict with Salesforce as stage system of record. HubSpot remains system of record for attribution.",
                "accounted_conflict_id": conflict_id,
            }
        )

    # Fill canonical domains on conflict rows from Salesforce when possible.
    domain_by_key = {
        str(row.company_key): canonical_domain(row.domain, alias_map) for row in primary.itertuples(index=False)
    }
    out = pd.DataFrame(rows)
    if not out.empty:
        missing_domain = out["canonical_domain"].astype(str).str.len() == 0
        out.loc[missing_domain, "canonical_domain"] = out.loc[missing_domain, "company_key"].map(domain_by_key).fillna("")
        out = out.sort_values(["category", "company_key", "record_id"]).reset_index(drop=True)
    return out
