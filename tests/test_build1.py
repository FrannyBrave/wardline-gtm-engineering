from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build1.domains import (
    build_alias_map,
    canonicalize_domain,
    resolve_canonical_domain,
)
from pipelines.build1.emails import is_personal_email, mock_verify_email
from pipelines.build1.enrich import waterfall_enrich_row
from pipelines.build1.filters import (
    assign_bdr_owners,
    collision_count,
    customer_canonical_domains,
)
from pipelines.build1.run import run_build1


def test_personal_email_filtering() -> None:
    assert is_personal_email("alex@gmail.com")
    assert is_personal_email("Alex.Lee@Yahoo.com")
    assert is_personal_email("pat@proton.me")
    assert not is_personal_email("ciso@acmehealth.com")
    assert not is_personal_email("vp.security@northstarpay.com")


def test_domain_canonicalization() -> None:
    assert canonicalize_domain("HTTPS://WWW.AcmeHealth.com/login") == "acmehealth.com"
    assert canonicalize_domain("www.acme-labs.io") == "acme-labs.io"
    assert canonicalize_domain("acmehealth.com.") == "acmehealth.com"
    assert canonicalize_domain("  NorthstarPay.com  ") == "northstarpay.com"


def test_duplicate_parent_subsidiary_collapsing() -> None:
    salesforce = pd.DataFrame(
        [
            {
                "domain": "acmehealth.com",
                "duplicate_of_domain": "",
                "account_type": "Customer",
                "account_name": "Acme Health",
                "is_duplicate_record": False,
            },
            {
                "domain": "https://www.acme-labs.io",
                "duplicate_of_domain": "acmehealth.com",
                "account_type": "Customer",
                "account_name": "Acme Labs",
                "is_duplicate_record": True,
            },
            {
                "domain": "riverbank.com",
                "duplicate_of_domain": "",
                "account_type": "Prospect",
                "account_name": "Riverbank",
                "is_duplicate_record": False,
            },
            {
                "domain": "riverbankfinancial.com",
                "duplicate_of_domain": "riverbank.com",
                "account_type": "Prospect",
                "account_name": "River Bank Financial",
                "is_duplicate_record": True,
            },
        ]
    )
    alias_map = build_alias_map(salesforce)
    assert resolve_canonical_domain("acme-labs.io", alias_map) == "acmehealth.com"
    assert resolve_canonical_domain("WWW.ACMEHEALTH.COM", alias_map) == "acmehealth.com"
    assert resolve_canonical_domain("riverbankfinancial.com", alias_map) == "riverbank.com"


def test_customer_suppression_uses_canonical_domain() -> None:
    salesforce = pd.DataFrame(
        [
            {
                "domain": "acmehealth.com",
                "duplicate_of_domain": "",
                "account_type": "Customer",
            },
            {
                "domain": "acme-labs.io",
                "duplicate_of_domain": "acmehealth.com",
                "account_type": "Customer",
            },
            {
                "domain": "riverbank.com",
                "duplicate_of_domain": "",
                "account_type": "Prospect",
            },
        ]
    )
    alias_map = build_alias_map(salesforce)
    customers = customer_canonical_domains(salesforce, alias_map)
    assert "acmehealth.com" in customers
    assert resolve_canonical_domain("acme-labs.io", alias_map) in customers
    assert resolve_canonical_domain("riverbank.com", alias_map) not in customers


def test_waterfall_fallback_tracks_provider() -> None:
    truth = {
        "acmehealth.com": {
            "cloud_provider": "AWS",
            "tech_team_size": 22,
            "industry": "Healthcare SaaS",
            "employee_count": 271,
            "account_name": "Acme Health",
        }
    }

    def fake_lookup(provider: str, domain: str, email: str, truth_map: dict) -> dict:
        if provider == "apollo":
            return {"title": "CISO"}
        if provider == "clearbit":
            return {"cloud_provider": "AWS", "industry": "Healthcare SaaS"}
        if provider == "zoominfo":
            return {"tech_team_size": 22, "cloud_provider": "GCP", "industry": "SaaS", "title": "VP of Security"}
        return {}

    row = {
        "email": "alex@acmehealth.com",
        "canonical_domain": "acmehealth.com",
        "title": "",
        "cloud_provider": "",
        "tech_team_size": None,
        "industry": "",
        "employee_count": None,
    }
    enriched = waterfall_enrich_row(row, truth, provider_lookup=fake_lookup)
    assert enriched["title"] == "CISO"
    assert enriched["title_source"] == "apollo"
    # Salesforce fills known firmographics before paid providers are called.
    assert enriched["cloud_provider"] == "AWS"
    assert enriched["cloud_provider_source"] == "salesforce"
    assert enriched["industry"] == "Healthcare SaaS"
    assert enriched["industry_source"] == "salesforce"
    assert enriched["tech_team_size"] == 22
    assert enriched["tech_team_size_source"] == "salesforce"
    assert enriched["employee_count"] == 271
    assert enriched["employee_count_source"] == "salesforce"

    missing_truth_row = {
        "email": "blair@unknownco.com",
        "canonical_domain": "unknownco.com",
        "title": "",
        "cloud_provider": "",
        "tech_team_size": None,
        "industry": "",
        "employee_count": 400,
    }
    fallback = waterfall_enrich_row(missing_truth_row, truth={}, provider_lookup=fake_lookup)
    assert fallback["title"] == "CISO"
    assert fallback["title_source"] == "apollo"
    assert fallback["cloud_provider"] == "AWS"
    assert fallback["cloud_provider_source"] == "clearbit"
    assert fallback["industry"] == "Healthcare SaaS"
    assert fallback["industry_source"] == "clearbit"
    assert fallback["tech_team_size"] == 22
    assert fallback["tech_team_size_source"] == "zoominfo"


def test_zero_multi_rep_collisions() -> None:
    contacts = pd.DataFrame(
        [
            {"canonical_domain": "riverbank.com", "list_owner": "Maya Chen", "email": "a@riverbank.com"},
            {"canonical_domain": "riverbank.com", "list_owner": "Owen Blake", "email": "b@riverbank.com"},
            {"canonical_domain": "riverbank.com", "list_owner": "Sofia Patel", "email": "c@riverbank.com"},
            {"canonical_domain": "stackwell.dev", "list_owner": "", "email": "d@stackwell.dev"},
            {"canonical_domain": "stackwell.dev", "list_owner": "Owen Blake", "email": "e@stackwell.dev"},
        ]
    )
    assigned = assign_bdr_owners(contacts)
    assert collision_count(assigned) == 0
    assert assigned.groupby("canonical_domain")["bdr_owner"].nunique().max() == 1
    riverbank_owners = set(assigned.loc[assigned["canonical_domain"] == "riverbank.com", "bdr_owner"])
    assert len(riverbank_owners) == 1


def test_mock_email_verification_blocks_bad_addresses() -> None:
    ok, status = mock_verify_email("not-an-email")
    assert not ok and status == "INVALID_EMAIL"
    ok, status = mock_verify_email("helpdesk@riverbank.com")
    assert not ok and status == "ROLE_ACCOUNT"


def test_build1_pipeline_on_shared_dataset(tmp_path: Path) -> None:
    raw_dir = Path(__file__).resolve().parents[1] / "data" / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"
    summary = run_build1(
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
        load_warehouse=True,
    )
    assert summary["total_raw_rows"] == 520
    assert summary["outbound_ready_buyers"] > 0
    assert summary["bdr_collisions"] == 0
    ready = pd.read_csv(processed_dir / "verified_security_buyers.csv")
    assert set(ready["title"]).issubset({"CISO", "VP of Security", "Head of Cloud Infrastructure"})
    assert ready["email"].str.contains("gmail.com|yahoo.com|aol.com").sum() == 0
    assert (processed_dir / "instantly_outbound_buyers.csv").exists()
    assert (processed_dir / "hubspot_outbound_buyers.csv").exists()
    rejections = pd.read_csv(processed_dir / "build1_rejection_suppression_log.csv")
    assert "PERSONAL_EMAIL" in set(rejections["reason_code"])
    assert "EXISTING_CUSTOMER" in set(rejections["reason_code"])
    decisions = pd.read_csv(processed_dir / "build1_row_decisions.csv")
    assert len(decisions) == 520
    log = pd.read_csv(processed_dir / "build1_enrichment_log.csv")
    assert not log.empty
    assert set(log.columns) == {"email", "canonical_domain", "field", "provider", "filled_at", "apollo_calls"}
    assert int(log["apollo_calls"].max()) == 0
