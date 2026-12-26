"""Write Instantly, HubSpot, and audit outputs."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

INSTANTLY_COLUMNS = [
    "email",
    "first_name",
    "last_name",
    "company_name",
    "website",
    "title",
    "bdr_owner",
    "icp_score",
    "cloud_provider",
    "industry",
    "employee_count",
    "canonical_domain",
]

HUBSPOT_COLUMNS = [
    "Email",
    "First Name",
    "Last Name",
    "Company Name",
    "Company Domain Name",
    "Job Title",
    "Industry",
    "Number of Employees",
    "Cloud Provider",
    "Tech Team Size",
    "Lead Status",
    "BDR Owner",
    "ICP Score",
    "Email Verification",
]


def instantly_frame(ready: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame(
        {
            "email": ready["email"],
            "first_name": ready["first_name"],
            "last_name": ready["last_name"],
            "company_name": ready["canonical_account_name"].where(
                ready["canonical_account_name"].astype(str).str.len() > 0, ready["company_name"]
            ),
            "website": ready["canonical_domain"],
            "title": ready["title"],
            "bdr_owner": ready["bdr_owner"],
            "icp_score": ready["icp_score"],
            "cloud_provider": ready["cloud_provider"],
            "industry": ready["industry"],
            "employee_count": ready["employee_count"],
            "canonical_domain": ready["canonical_domain"],
        }
    )
    return out[INSTANTLY_COLUMNS]


def hubspot_frame(ready: pd.DataFrame) -> pd.DataFrame:
    company = ready["canonical_account_name"].where(
        ready["canonical_account_name"].astype(str).str.len() > 0, ready["company_name"]
    )
    out = pd.DataFrame(
        {
            "Email": ready["email"],
            "First Name": ready["first_name"],
            "Last Name": ready["last_name"],
            "Company Name": company,
            "Company Domain Name": ready["canonical_domain"],
            "Job Title": ready["title"],
            "Industry": ready["industry"],
            "Number of Employees": ready["employee_count"],
            "Cloud Provider": ready["cloud_provider"],
            "Tech Team Size": ready["tech_team_size"],
            "Lead Status": "Verified Buyer",
            "BDR Owner": ready["bdr_owner"],
            "ICP Score": ready["icp_score"],
            "Email Verification": ready["email_verification"],
        }
    )
    return out[HUBSPOT_COLUMNS]


def write_outputs(
    processed_dir: Path,
    ready: pd.DataFrame,
    decisions: pd.DataFrame,
    summary: dict,
) -> dict[str, Path]:
    processed_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "instantly": processed_dir / "instantly_outbound_buyers.csv",
        "hubspot": processed_dir / "hubspot_outbound_buyers.csv",
        "ready": processed_dir / "verified_security_buyers.csv",
        "rejections": processed_dir / "build1_rejection_suppression_log.csv",
        "decisions": processed_dir / "build1_row_decisions.csv",
        "summary": processed_dir / "build1_funnel_summary.json",
    }
    if ready.empty:
        pd.DataFrame(columns=INSTANTLY_COLUMNS).to_csv(paths["instantly"], index=False)
        pd.DataFrame(columns=HUBSPOT_COLUMNS).to_csv(paths["hubspot"], index=False)
        ready.to_csv(paths["ready"], index=False)
    else:
        instantly_frame(ready).to_csv(paths["instantly"], index=False)
        hubspot_frame(ready).to_csv(paths["hubspot"], index=False)
        ready.to_csv(paths["ready"], index=False)
    rejections = decisions[decisions["disposition"] != "keep"].copy()
    rejections.to_csv(paths["rejections"], index=False)
    decisions.to_csv(paths["decisions"], index=False)
    paths["summary"].write_text(pd.Series(summary).to_json(indent=2) + "\n")
    return paths
