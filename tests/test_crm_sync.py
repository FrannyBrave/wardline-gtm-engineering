from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

from wardline.demo import record_approval
from wardline.hubspot_sync import LIFECYCLE_MAP, planned_hubspot_upserts, sync_approved_hubspot_patches, sync_build1_to_hubspot
from wardline.integrations.salesforce.client import SalesforceClient
from wardline.salesforce_sync import approved_salesforce_patches, sync_approved_salesforce_patches
from wardline.sync_log import read_sync_log

REPO = Path(__file__).resolve().parents[1]


class FakeHubSpot:
    def __init__(self) -> None:
        self.writes_enabled = True
        self.companies: dict[str, dict] = {}
        self.contacts: dict[str, dict] = {}
        self.creates = 0

    def close(self) -> None:
        return None

    def find_company_by_domain(self, domain: str):
        return self.companies.get(domain)

    def find_contact_by_email(self, email: str):
        return self.contacts.get(email)

    def upsert_company(self, domain: str, properties: dict):
        existing = self.companies.get(domain)
        if existing:
            existing["properties"].update(properties)
            return existing, "updated"
        self.creates += 1
        record = {"id": f"co-{len(self.companies)+1}", "properties": dict(properties)}
        self.companies[domain] = record
        return record, "created"

    def upsert_contact(self, email: str, properties: dict):
        existing = self.contacts.get(email)
        if existing:
            existing["properties"].update(properties)
            return existing, "updated"
        self.creates += 1
        record = {"id": f"ct-{len(self.contacts)+1}", "properties": dict(properties)}
        self.contacts[email] = record
        return record, "created"

    def associate_contact_to_company(self, contact_id: str, company_id: str) -> None:
        return None

    def get_company(self, company_id: str, properties=None):
        for record in self.companies.values():
            if record["id"] == company_id:
                return record
        raise AssertionError(company_id)

    def get_contact(self, contact_id: str, properties=None):
        for record in self.contacts.values():
            if record["id"] == contact_id:
                return record
        raise AssertionError(contact_id)

    def update_company(self, company_id: str, properties: dict):
        for record in self.companies.values():
            if record["id"] == company_id:
                record["properties"].update(properties)
                return record
        raise AssertionError(company_id)


class FakeSalesforce:
    def __init__(self) -> None:
        self.writes_enabled = True
        self.accounts: dict[str, dict] = {}
        self.logins = 0
        self.reads = 0
        self.writes = 0
        self.fail_keys: set[str] = set()
        self.last_write_fields: dict[str, dict] = {}

    def close(self) -> None:
        return None

    def login(self) -> None:
        self.logins += 1

    def _fail_if_needed(self, company_key: str) -> None:
        if company_key in self.fail_keys:
            from wardline.integrations.salesforce.errors import SalesforceError

            raise SalesforceError("temporary Salesforce error", status_code=503)

    def upsert_account(self, company_key: str, fields: dict):
        current = self.accounts.get(company_key, {"Id": f"001{company_key}", "Company_Key__c": company_key})
        current.update(fields)
        self.accounts[company_key] = current
        return current

    def get_account_by_company_key(self, company_key: str):
        self.reads += 1
        self._fail_if_needed(company_key)
        found = self.accounts.get(company_key)
        return dict(found) if found else None

    def get_account(self, account_id: str):
        self.reads += 1
        for record in self.accounts.values():
            if str(record.get("Id")) == str(account_id):
                self._fail_if_needed(str(record.get("Company_Key__c") or ""))
                return dict(record)
        raise AssertionError(account_id)

    def update_account(self, account_id: str, fields: dict) -> None:
        self.writes += 1
        for company_key, record in self.accounts.items():
            if str(record.get("Id")) == str(account_id):
                self._fail_if_needed(company_key)
                record.update(fields)
                self.last_write_fields[company_key] = dict(fields)
                return
        raise AssertionError(account_id)


SF_FIELDS = {"plan_tier": "Plan_Tier__c", "contract_value": "Contract_Value__c"}


def seed_salesforce_account(fake: FakeSalesforce, patch, value=None) -> None:
    company_key = str(patch["object_id"])
    field = SF_FIELDS[str(patch["field"])]
    current = fake.accounts.get(
        company_key,
        {
            "Id": f"001{company_key}",
            "Company_Key__c": company_key,
            "Name": company_key,
            "Website": str(patch["canonical_domain"]),
        },
    )
    current[field] = patch["before_value"] if value is None else value
    fake.accounts[company_key] = current


def _copy_db(tmp_path: Path) -> Path:
    dest = tmp_path / "wardline.duckdb"
    shutil.copy(REPO / "data" / "wardline.duckdb", dest)
    import duckdb

    con = duckdb.connect(str(dest))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute("DROP TABLE IF EXISTS demo.crm_patch_approvals")
        con.execute("DROP TABLE IF EXISTS demo.crm_sync_log")
    finally:
        con.close()
    return dest


def test_hubspot_dry_run_does_not_write(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("HUBSPOT_ACCESS_TOKEN", raising=False)
    db_path = _copy_db(tmp_path)
    fake = FakeHubSpot()
    summary = sync_build1_to_hubspot(apply=False, db_path=db_path, client=fake)
    assert summary["mode"] == "dry_run"
    assert summary["contacts"] == 216
    assert summary["companies"] == 96
    assert fake.creates == 0
    assert read_sync_log(db_path).empty


def test_hubspot_upsert_is_idempotent_and_logs_readback(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    fake = FakeHubSpot()
    first = sync_build1_to_hubspot(apply=True, db_path=db_path, client=fake)
    second = sync_build1_to_hubspot(apply=True, db_path=db_path, client=fake)
    assert first["written"] == 312
    assert first["matched"] == 312
    assert second["written"] == 312
    assert fake.creates == 312
    assert len(fake.companies) == 96
    assert len(fake.contacts) == 216
    log = read_sync_log(db_path)
    assert len(log) == 624
    assert set(log["result"]) == {"matched"}


def test_salesforce_dry_run_and_unapproved_patches_do_not_write(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    fake = FakeSalesforce()
    dry = sync_approved_salesforce_patches(apply=False, db_path=db_path, client=fake)
    live = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake)
    assert dry["mode"] == "dry_run"
    assert live["approved_patches"] == 0
    assert live["written"] == 0
    assert fake.accounts == {}


def test_salesforce_writes_only_approved_patches_and_reads_back(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patches = approved_salesforce_patches(db_path)
    assert patches.empty
    from wardline.demo import patch_plan

    plan = patch_plan(db_path)
    salesforce_patches = plan[plan["target_system"] == "salesforce"]
    sf = salesforce_patches.iloc[0]
    rejected = salesforce_patches[salesforce_patches["object_id"] != sf["object_id"]].iloc[0]
    record_approval(str(sf["patch_id"]), "approved", db_path)
    record_approval(str(rejected["patch_id"]), "rejected", db_path)

    fake = FakeSalesforce()
    seed_salesforce_account(fake, sf)
    summary = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake)
    assert summary["approved_patches"] == 1
    assert summary["written"] == 1
    assert summary["matched"] == 1
    assert str(sf["object_id"]) in fake.accounts
    assert str(rejected["object_id"]) not in fake.accounts
    written_fields = fake.last_write_fields[str(sf["object_id"])]
    assert set(written_fields) == {SF_FIELDS[str(sf["field"])]}
    log = read_sync_log(db_path)
    assert len(log) == 1
    assert log.iloc[0]["result"] == "matched"
    assert str(sf["patch_id"]) in str(log.iloc[0]["detail"])


def test_hubspot_patch_sync_requires_approval(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    from wardline.demo import patch_plan

    plan = patch_plan(db_path)
    hs = plan[plan["target_system"] == "hubspot"].iloc[0]
    fake = FakeHubSpot()
    fake.companies[str(hs["canonical_domain"])] = {
        "id": "co-1",
        "properties": {"domain": str(hs["canonical_domain"]), "lifecyclestage": str(hs["before_value"])},
    }
    skipped = sync_approved_hubspot_patches(apply=True, db_path=db_path, client=fake)
    assert skipped["written"] == 0
    record_approval(str(hs["patch_id"]), "approved", db_path)
    applied = sync_approved_hubspot_patches(apply=True, db_path=db_path, client=fake)
    assert applied["written"] == 1
    assert applied["matched"] == 1


def test_planned_hubspot_upserts_use_stable_keys() -> None:
    export = pd.read_csv(REPO / "data" / "processed" / "hubspot_outbound_buyers.csv")
    plan = planned_hubspot_upserts(export)
    assert len(plan["contacts"]) == 216
    assert len({row["email"] for row in plan["contacts"]}) == 216
    assert len({row["domain"] for row in plan["companies"]}) == 96
    assert all("wardline_industry" in row for row in plan["companies"])
    assert LIFECYCLE_MAP["mql"] == "marketingqualifiedlead"
    assert LIFECYCLE_MAP["sql"] == "salesqualifiedlead"


def test_salesforce_client_refuses_writes_by_default() -> None:
    client = SalesforceClient("user", "pass", "token", allow_writes=False)
    try:
        from wardline.integrations.salesforce.errors import SalesforceWritesDisabledError
        import pytest

        with pytest.raises(SalesforceWritesDisabledError):
            client.update_account("001", {"Plan_Tier__c": "Growth"})
    finally:
        client.close()


