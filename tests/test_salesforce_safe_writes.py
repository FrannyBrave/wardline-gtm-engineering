from __future__ import annotations

import shutil
from pathlib import Path

from tests.test_crm_sync import FakeSalesforce, seed_salesforce_account
from wardline.demo import approval_log, patch_plan, record_approval, stale_patches
from wardline.salesforce_rollback import rollback_salesforce_writes
from wardline.salesforce_sync import sync_approved_salesforce_patches
from wardline.sandbox_demo import DEFAULT_MAX_WRITES
from wardline.sync_log import read_sync_log

REPO = Path(__file__).resolve().parents[1]


class SilentSalesforce(FakeSalesforce):
    def login(self) -> None:
        raise AssertionError("dry-run must not call Salesforce")

    def get_account_by_company_key(self, company_key: str):
        raise AssertionError("dry-run must not call Salesforce")

    def get_account(self, account_id: str):
        raise AssertionError("dry-run must not call Salesforce")

    def update_account(self, account_id: str, fields: dict) -> None:
        raise AssertionError("dry-run must not call Salesforce")

    def upsert_account(self, company_key: str, fields: dict):
        raise AssertionError("dry-run must not call Salesforce")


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


def _salesforce_patches(db_path: Path):
    plan = patch_plan(db_path)
    return plan[plan["target_system"] == "salesforce"].reset_index(drop=True)


def test_approval_stores_the_before_value_the_reviewer_saw(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    row = record_approval(str(patch["patch_id"]), "approved", db_path)
    assert row["expected_before_value"] == str(patch["before_value"])
    assert row["expected_after_value"] == str(patch["after_value"])
    log = approval_log(db_path)
    assert str(log.iloc[0]["expected_before_value"]) == str(patch["before_value"])


def test_stale_live_value_blocks_the_write(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, patch, value="Someone Else")
    summary = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    assert summary["written"] == 0
    assert summary["stale"] == 1
    assert fake.writes == 0
    field = "Plan_Tier__c" if patch["field"] == "plan_tier" else "Contract_Value__c"
    assert fake.accounts[str(patch["object_id"])][field] == "Someone Else"
    log = read_sync_log(db_path)
    assert list(log["result"]) == ["stale"]
    assert "STALE_LIVE_VALUE" in str(log.iloc[0]["detail"])
    stale = stale_patches(db_path)
    assert list(stale["patch_id"]) == [str(patch["patch_id"])]
    latest = patch_plan(db_path)
    assert latest.loc[latest["patch_id"] == patch["patch_id"], "latest_decision"].iloc[0] == "stale"
    rerun = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    assert rerun["approved_patches"] == 0
    assert rerun["written"] == 0


def test_matching_before_value_writes_only_the_approved_field(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, patch)
    original_name = fake.accounts[str(patch["object_id"])]["Name"]
    original_website = fake.accounts[str(patch["object_id"])]["Website"]
    summary = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    field = "Plan_Tier__c" if patch["field"] == "plan_tier" else "Contract_Value__c"
    assert summary["written"] == 1
    assert summary["matched"] == 1
    assert fake.last_write_fields[str(patch["object_id"])] == {
        field: patch["after_value"] if field != "Contract_Value__c" else float(patch["after_value"])
    }
    assert fake.accounts[str(patch["object_id"])]["Name"] == original_name
    assert fake.accounts[str(patch["object_id"])]["Website"] == original_website
    log = read_sync_log(db_path)
    assert log.iloc[0]["result"] == "matched"
    assert str(patch["before_value"]) in str(log.iloc[0]["before_values"])


def test_already_applied_patch_is_skipped_on_rerun(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, patch)
    first = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    writes_after_first = fake.writes
    second = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    assert first["written"] == 1
    assert second["written"] == 0
    assert second["skipped_applied"] == 1
    assert fake.writes == writes_after_first
    log = read_sync_log(db_path)
    assert "already_applied" in set(log["result"])


def test_api_failure_is_logged_and_the_run_continues(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patches = _salesforce_patches(db_path)
    first = patches.iloc[0]
    second = patches[patches["object_id"] != first["object_id"]].iloc[0]
    record_approval(str(first["patch_id"]), "approved", db_path)
    record_approval(str(second["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, first)
    seed_salesforce_account(fake, second)
    fake.fail_keys.add(str(first["object_id"]))
    summary = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    assert summary["failed"] == 1
    assert summary["written"] == 1
    log = read_sync_log(db_path)
    failed = log[log["result"] == "failed"]
    assert len(failed) == 1
    assert bool(failed.iloc[0]["retryable"]) is True
    assert str(first["patch_id"]) in str(failed.iloc[0]["detail"])
    assert "matched" in set(log["result"])


def test_default_write_cap_applies(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patches = _salesforce_patches(db_path)
    fake = FakeSalesforce()
    approved = 0
    seen_accounts: set[str] = set()
    for patch in patches.itertuples(index=False):
        if str(patch.object_id) in seen_accounts:
            continue
        record_approval(str(patch.patch_id), "approved", db_path)
        seed_salesforce_account(fake, patch._asdict())
        seen_accounts.add(str(patch.object_id))
        approved += 1
        if approved == DEFAULT_MAX_WRITES + 2:
            break
    summary = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake)
    assert summary["max_writes"] == DEFAULT_MAX_WRITES
    assert summary["written"] == DEFAULT_MAX_WRITES
    assert summary["skipped_reason"] == "write cap reached"
    assert fake.writes == DEFAULT_MAX_WRITES


def test_rollback_restores_before_values(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, patch)
    applied = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    field = "Plan_Tier__c" if patch["field"] == "plan_tier" else "Contract_Value__c"
    rolled = rollback_salesforce_writes(
        apply=True,
        db_path=db_path,
        client=fake,
        run_id=str(applied["run_id"]),
        max_writes=10,
    )
    assert rolled["written"] == 1
    assert rolled["matched"] == 1
    live = fake.accounts[str(patch["object_id"])][field]
    assert str(live).rstrip("0").rstrip(".") == str(patch["before_value"]).rstrip("0").rstrip(".") or str(live) == str(
        patch["before_value"]
    )
    log = read_sync_log(db_path)
    assert "rollback_matched" in set(log["result"])


def test_rollback_refuses_when_live_value_changed_since_the_write(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = FakeSalesforce()
    seed_salesforce_account(fake, patch)
    applied = sync_approved_salesforce_patches(apply=True, db_path=db_path, client=fake, max_writes=10)
    field = "Plan_Tier__c" if patch["field"] == "plan_tier" else "Contract_Value__c"
    fake.accounts[str(patch["object_id"])][field] = "Changed After Write"
    writes_before = fake.writes
    rolled = rollback_salesforce_writes(
        apply=True,
        db_path=db_path,
        client=fake,
        patch_id=str(patch["patch_id"]),
        max_writes=10,
    )
    assert applied["written"] == 1
    assert rolled["written"] == 0
    assert rolled["conflicts"] == 1
    assert fake.writes == writes_before
    assert fake.accounts[str(patch["object_id"])][field] == "Changed After Write"
    log = read_sync_log(db_path)
    conflict = log[log["result"] == "conflict"]
    assert len(conflict) == 1
    assert "ROLLBACK_CONFLICT" in str(conflict.iloc[0]["detail"])


def test_dry_run_makes_no_salesforce_calls(tmp_path: Path) -> None:
    db_path = _copy_db(tmp_path)
    patch = _salesforce_patches(db_path).iloc[0]
    record_approval(str(patch["patch_id"]), "approved", db_path)
    fake = SilentSalesforce()
    seed_salesforce_account(fake, patch)
    sync = sync_approved_salesforce_patches(apply=False, db_path=db_path, client=fake)
    rollback = rollback_salesforce_writes(
        apply=False,
        db_path=db_path,
        client=fake,
        patch_id=str(patch["patch_id"]),
    )
    assert sync["mode"] == "dry_run"
    assert sync["written"] == 0
    assert rollback["mode"] == "dry_run"
    assert rollback["written"] == 0
    assert fake.reads == 0
    assert fake.writes == 0
    assert fake.logins == 0
    assert read_sync_log(db_path).empty
