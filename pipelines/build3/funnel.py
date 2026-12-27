"""Marketing-to-sales funnel audit across HubSpot and Salesforce."""

from __future__ import annotations

import pandas as pd

from pipelines.build3.constants import (
    DEMO_STAGES,
    FUNNEL_CONTACT_NOT_QUALIFIED,
    FUNNEL_HS_DEAL_MAPPED,
    FUNNEL_HS_DEAL_UNMAPPED,
    FUNNEL_QUALIFIED_DEMO,
    FUNNEL_QUALIFIED_NO_DEMO,
    FUNNEL_QUALIFIED_NO_OPP,
    FUNNEL_SF_DEMO,
    FUNNEL_SF_OPP_NO_HS_DEAL,
    FUNNEL_SF_OPP_OTHER,
    FUNNEL_UNMAPPED_COMPANY,
)
from pipelines.build3.identity import canonical_domain, primary_salesforce_accounts
from wardline.config import LAST_MONTH_END, LAST_MONTH_START


def audit_funnel(
    hubspot_contacts: pd.DataFrame,
    hubspot_deals: pd.DataFrame,
    salesforce_opportunities: pd.DataFrame,
    salesforce_accounts: pd.DataFrame,
    alias_map: dict[str, str],
) -> pd.DataFrame:
    primary = primary_salesforce_accounts(salesforce_accounts)
    domain_by_key = {
        str(row.company_key): canonical_domain(row.domain, alias_map) for row in primary.itertuples(index=False)
    }
    opps = salesforce_opportunities.copy()
    opps["demo_date"] = pd.to_datetime(opps["demo_date"], errors="coerce")
    demo_keys = set(
        opps.loc[
            opps["stage"].isin(DEMO_STAGES)
            & (opps["demo_date"] >= pd.Timestamp(LAST_MONTH_START))
            & (opps["demo_date"] <= pd.Timestamp(LAST_MONTH_END)),
            "company_key",
        ].astype(str)
    )
    opp_keys = set(opps["company_key"].astype(str))
    deal_keys = set(hubspot_deals["company_key"].astype(str))

    rows: list[dict] = []
    contacts = hubspot_contacts.copy()
    contacts["created_date"] = pd.to_datetime(contacts["created_date"], errors="coerce")
    for row in contacts.itertuples(index=False):
        key = str(row.company_key)
        canonical = domain_by_key.get(key, "")
        qualified_last_month = (
            str(row.lead_status) == "Qualified"
            and pd.notna(row.created_date)
            and pd.Timestamp(LAST_MONTH_START) <= row.created_date <= pd.Timestamp(LAST_MONTH_END)
        )
        if not canonical:
            reason = FUNNEL_UNMAPPED_COMPANY
            stage = "unmapped"
        elif not qualified_last_month:
            reason = FUNNEL_CONTACT_NOT_QUALIFIED
            stage = str(row.lead_status)
        elif key in demo_keys:
            reason = FUNNEL_QUALIFIED_DEMO
            stage = "salesforce_demo"
        elif key in opp_keys:
            reason = FUNNEL_QUALIFIED_NO_DEMO
            stage = "salesforce_opportunity_without_demo"
        else:
            reason = FUNNEL_QUALIFIED_NO_OPP
            stage = "hubspot_qualified_only"
        rows.append(
            {
                "audit_id": f"contact:{row.hs_contact_id}",
                "record_type": "hubspot_contact",
                "source_id": row.hs_contact_id,
                "company_key": key,
                "canonical_domain": canonical,
                "funnel_stage": stage,
                "reason_code": reason,
                "lead_status": row.lead_status,
                "lifecycle_stage": row.lifecycle_stage,
                "original_source": row.original_source,
                "amount": "",
                "notes": "HubSpot qualified lead" if qualified_last_month else "HubSpot contact outside last-month qualified set",
            }
        )

    for row in hubspot_deals.itertuples(index=False):
        key = str(row.company_key)
        canonical = domain_by_key.get(key, "")
        if not canonical:
            reason = FUNNEL_UNMAPPED_COMPANY
        elif key in opp_keys:
            reason = FUNNEL_HS_DEAL_MAPPED
        else:
            reason = FUNNEL_HS_DEAL_UNMAPPED
        rows.append(
            {
                "audit_id": f"hs-deal:{row.hs_deal_id}",
                "record_type": "hubspot_deal",
                "source_id": row.hs_deal_id,
                "company_key": key,
                "canonical_domain": canonical,
                "funnel_stage": row.deal_stage,
                "reason_code": reason,
                "lead_status": "",
                "lifecycle_stage": "",
                "original_source": "",
                "amount": row.amount,
                "notes": "HubSpot deal audited against Salesforce opportunities",
            }
        )

    for row in opps.itertuples(index=False):
        key = str(row.company_key)
        canonical = domain_by_key.get(key, "")
        is_demo = str(row.stage) in DEMO_STAGES
        if not canonical:
            reason = FUNNEL_UNMAPPED_COMPANY
        elif is_demo:
            reason = FUNNEL_SF_DEMO
        elif key not in deal_keys:
            reason = FUNNEL_SF_OPP_NO_HS_DEAL
        else:
            reason = FUNNEL_SF_OPP_OTHER
        rows.append(
            {
                "audit_id": f"sf-opp:{row.opportunity_id}",
                "record_type": "salesforce_opportunity",
                "source_id": row.opportunity_id,
                "company_key": key,
                "canonical_domain": canonical,
                "funnel_stage": row.stage,
                "reason_code": reason,
                "lead_status": "",
                "lifecycle_stage": "",
                "original_source": row.lead_source,
                "amount": row.amount,
                "notes": "Salesforce opportunity audited against HubSpot qualified leads and deals",
            }
        )

    out = pd.DataFrame(rows)
    return out.sort_values(["record_type", "audit_id"]).reset_index(drop=True)


def funnel_totals(audit: pd.DataFrame) -> dict[str, int]:
    contacts = audit[audit["record_type"] == "hubspot_contact"]
    qualified = contacts[contacts["reason_code"].isin([FUNNEL_QUALIFIED_DEMO, FUNNEL_QUALIFIED_NO_DEMO, FUNNEL_QUALIFIED_NO_OPP])]
    demos = audit[(audit["record_type"] == "salesforce_opportunity") & (audit["reason_code"] == FUNNEL_SF_DEMO)]
    return {
        "hubspot_contacts": int(len(contacts)),
        "hubspot_qualified_leads": int(len(qualified)),
        "qualified_mapped_to_demo": int((qualified["reason_code"] == FUNNEL_QUALIFIED_DEMO).sum()),
        "qualified_without_demo": int((qualified["reason_code"] != FUNNEL_QUALIFIED_DEMO).sum()),
        "salesforce_opportunities": int((audit["record_type"] == "salesforce_opportunity").sum()),
        "salesforce_demos": int(len(demos)),
        "hubspot_deals": int((audit["record_type"] == "hubspot_deal").sum()),
        "audit_rows": int(len(audit)),
    }
