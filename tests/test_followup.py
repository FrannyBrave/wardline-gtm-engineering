from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

from pipelines.build2.alerts import slack_payload
from pipelines.build2.run import run_build2
from wardline.followup import (
    SANDBOX_FALLBACK_NOTE,
    attach_followup_status,
    build_escalation_alerts,
    followup_status,
    load_owner_map,
    overdue_tasks,
    plan_p1_tasks,
    resolve_manager,
    resolve_owner_id,
    salesforce_task_fields,
)
from wardline.salesforce_tasks import sync_p1_followup_tasks
from wardline.sync_log import read_sync_log

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
PROCESSED = REPO / "data" / "processed"
REFERENCE = REPO / "data" / "reference"
DB = REPO / "data" / "wardline.duckdb"

BUILD1_OUTPUTS = (
    "verified_security_buyers.csv",
    "instantly_outbound_buyers.csv",
    "hubspot_outbound_buyers.csv",
    "build1_rejection_suppression_log.csv",
    "build1_row_decisions.csv",
    "build1_funnel_summary.json",
)


class FakeSalesforceTasks:
    def __init__(self) -> None:
        self.writes_enabled = True
        self.instance_url = "https://example.my.salesforce.com"
        self.tasks: dict[str, dict] = {}
        self.accounts: dict[str, dict] = {}
        self.creates = 0
        self.logins = 0

    def close(self) -> None:
        return None

    def login(self) -> None:
        self.logins += 1

    def get_account_by_domain(self, domain: str):
        return self.accounts.get(domain)

    def get_task_by_signal_key(self, signal_key: str):
        return self.tasks.get(signal_key)

    def upsert_task(self, signal_key: str, fields: dict):
        current = self.tasks.get(signal_key)
        if current is None:
            self.creates += 1
            current = {"Id": f"00T{self.creates:04d}", "Wardline_Signal_Key__c": signal_key}
        current.update(fields)
        current["Wardline_Signal_Key__c"] = signal_key
        self.tasks[signal_key] = current
        return current

    def list_open_wardline_tasks(self):
        return [task for task in self.tasks.values() if task.get("Status") != "Completed"]


def _copy_db(tmp_path: Path) -> Path:
    dest = tmp_path / "wardline.duckdb"
    shutil.copy(DB, dest)
    import duckdb

    con = duckdb.connect(str(dest))
    try:
        con.execute("CREATE SCHEMA IF NOT EXISTS demo")
        con.execute("DROP TABLE IF EXISTS demo.crm_sync_log")
    finally:
        con.close()
    return dest


def _isolated_build2(tmp_path: Path) -> Path:
    processed = tmp_path / "processed"
    processed.mkdir()
    for name in BUILD1_OUTPUTS:
        shutil.copy(PROCESSED / name, processed / name)
    db_copy = tmp_path / "wardline.duckdb"
    shutil.copy(DB, db_copy)
    run_build2(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=db_copy,
        load_warehouse=True,
    )
    return processed


def test_p1_task_payload_has_required_fields() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    tasks = plan_p1_tasks(routed, raw_dir=RAW, reference_dir=REFERENCE, default_user_id="005SANDBOX")
    p1 = routed[routed["priority"] == "P1"]
    assert len(tasks) == len(p1)
    assert len(tasks) == 62
    sample = tasks.iloc[0]
    signal = p1[p1["signal_id"] == sample["signal_id"]].iloc[0]
    assert sample["subject"] == (
        f"P1: {signal['signal_type']} at {signal['canonical_account_name']} (rep: {signal['owner']})"
    )
    assert sample["description"].startswith("Assigned rep:")
    assert "Why it routed:" in sample["description"]
    assert "Signal details:" in sample["description"]
    assert "Expected action:" in sample["description"]
    assert str(signal["recommended_next_step"]) in sample["description"]
    assert sample["activity_date"] == "2026-12-22"
    assert sample["priority"] == "High"
    assert sample["status"] == "Not Started"
    assert sample["signal_key"] == sample["signal_id"]
    fields = salesforce_task_fields(sample.to_dict())
    assert fields["Subject"].startswith("P1: ")
    assert fields["Priority"] == "High"
    assert fields["Status"] == "Not Started"
    assert fields["ActivityDate"] == "2026-12-22"
    assert "WhatId" not in fields


def test_owner_falls_back_to_sandbox_user_when_unmapped() -> None:
    owner_id, source = resolve_owner_id("Maya Chen", default_user_id="005FALLBACK")
    assert owner_id == "005FALLBACK"
    assert source == "fallback"
    mapped_id, mapped_source = resolve_owner_id(
        "Maya Chen",
        owner_map={"owners": {"Maya Chen": {"salesforce_user_id": "005MAYA"}}},
        default_user_id="005FALLBACK",
    )
    assert mapped_id == "005MAYA"
    assert mapped_source == "mapped"
    combined_id, combined_source = resolve_owner_id(
        "Marcus Hale / Camila Ruiz",
        owner_map={"owners": {"Marcus Hale": {"salesforce_user_id": "005MARCUS"}}},
        default_user_id="005FALLBACK",
    )
    assert combined_id == "005MARCUS"
    assert combined_source == "mapped"


def test_task_subject_and_description_keep_rep_when_fallback_used() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    tasks = plan_p1_tasks(routed, raw_dir=RAW, reference_dir=REFERENCE, default_user_id="005SANDBOX")
    assert not tasks.empty
    assert set(tasks["owner_source"]) == {"fallback"}
    sample = tasks.iloc[0]
    owner = str(sample["owner"])
    owner_map = load_owner_map(REFERENCE)
    role = owner_map["owners"][owner]["role"]
    assert sample["subject"].endswith(f"(rep: {owner})")
    assert sample["description"].startswith(f"Assigned rep: {owner}, {role}.")
    assert SANDBOX_FALLBACK_NOTE in sample["description"]
    assert sample["description"].splitlines()[0].startswith("Assigned rep:")


def test_task_subject_and_description_omit_sandbox_note_when_mapped() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    owner_map = load_owner_map(REFERENCE)
    mapped = {
        "default_manager_channel": owner_map["default_manager_channel"],
        "owners": {
            name: {**entry, "salesforce_user_id": "005MAPPEDUSER001"}
            for name, entry in owner_map["owners"].items()
        },
    }
    tasks = plan_p1_tasks(
        routed,
        raw_dir=RAW,
        reference_dir=REFERENCE,
        default_user_id="005SANDBOX",
        owner_map=mapped,
    )
    assert not tasks.empty
    assert set(tasks["owner_source"]) == {"mapped"}
    sample = tasks.iloc[0]
    owner = str(sample["owner"])
    role = mapped["owners"][owner]["role"]
    assert sample["subject"] == (
        f"P1: {sample['signal_type']} at {sample['canonical_account_name']} (rep: {owner})"
    )
    assert sample["description"].startswith(f"Assigned rep: {owner}, {role}.")
    assert SANDBOX_FALLBACK_NOTE not in sample["description"]
    assert sample["owner_id"] == "005MAPPEDUSER001"


def test_every_owner_in_the_data_appears_in_the_map() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    owner_map = load_owner_map(REFERENCE)
    mapped_names = set(owner_map["owners"])
    data_owners = {str(value).strip() for value in routed["owner"].dropna() if str(value).strip()}
    missing = sorted(data_owners - mapped_names)
    assert missing == []
    for name in sorted(data_owners):
        entry = owner_map["owners"][name]
        assert entry["role"]
        assert entry["manager"]
        assert entry["salesforce_user_id"] == ""
        manager, channel = resolve_manager(name, owner_map)
        assert manager == entry["manager"]
        assert channel == entry["manager_channel"]


def test_task_sync_dry_run_does_not_write(tmp_path: Path) -> None:
    processed = _isolated_build2(tmp_path)
    db_path = _copy_db(tmp_path)
    fake = FakeSalesforceTasks()
    summary = sync_p1_followup_tasks(
        apply=False,
        processed_dir=processed,
        raw_dir=RAW,
        reference_dir=REFERENCE,
        db_path=db_path,
        client=fake,
        max_writes=10,
    )
    assert summary["mode"] == "dry_run"
    assert summary["planned_tasks"] == 62
    assert summary["written"] == 0
    assert fake.creates == 0
    assert fake.tasks == {}
    assert read_sync_log(db_path).empty


def test_rerun_does_not_create_duplicate_tasks(tmp_path: Path) -> None:
    processed = _isolated_build2(tmp_path)
    db_path = _copy_db(tmp_path)
    fake = FakeSalesforceTasks()
    first = sync_p1_followup_tasks(
        apply=True,
        processed_dir=processed,
        raw_dir=RAW,
        reference_dir=REFERENCE,
        db_path=db_path,
        client=fake,
        max_writes=100,
    )
    first_ids = {key: task["Id"] for key, task in fake.tasks.items()}
    assert first["written"] == 62
    assert first["created"] == 62
    assert fake.creates == 62
    second = sync_p1_followup_tasks(
        apply=True,
        processed_dir=processed,
        raw_dir=RAW,
        reference_dir=REFERENCE,
        db_path=db_path,
        client=fake,
        max_writes=100,
    )
    assert second["existing"] == 62
    assert second["created"] == 0
    assert second["written"] == 0
    assert fake.creates == 62
    assert len(fake.tasks) == 62
    for key, task_id in first_ids.items():
        assert fake.tasks[key]["Id"] == task_id
    log = read_sync_log(db_path)
    assert not log.empty
    assert set(log["object_name"]) == {"Task"}
    assert "matched" in set(log["result"])
    assert "existing" in set(log["result"])


def test_write_cap_is_respected(tmp_path: Path) -> None:
    processed = _isolated_build2(tmp_path)
    db_path = _copy_db(tmp_path)
    fake = FakeSalesforceTasks()
    summary = sync_p1_followup_tasks(
        apply=True,
        processed_dir=processed,
        raw_dir=RAW,
        reference_dir=REFERENCE,
        db_path=db_path,
        client=fake,
        max_writes=3,
    )
    assert summary["written"] == 3
    assert summary["skipped_reason"] == "write cap reached"
    assert fake.creates == 3
    assert len(fake.tasks) == 3


def test_overdue_detection_uses_as_of_date() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    tasks = plan_p1_tasks(routed, raw_dir=RAW, reference_dir=REFERENCE, default_user_id="005SANDBOX")
    assert overdue_tasks(tasks, as_of="2026-12-22") == []
    overdue = overdue_tasks(tasks, as_of="2026-12-23")
    assert len(overdue) == 62
    completed = tasks.copy()
    completed.loc[0, "status"] = "Completed"
    still_overdue = overdue_tasks(completed, as_of="2026-12-23")
    assert len(still_overdue) == 61
    sample = tasks.iloc[0].to_dict()
    assert followup_status(sample, as_of="2026-12-22") == "open"
    assert followup_status(sample, as_of="2026-12-23") == "overdue"
    sample["status"] = "Completed"
    assert followup_status(sample, as_of="2026-12-23") == "completed"


def test_slack_payload_includes_task_link() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    tasks = plan_p1_tasks(routed, raw_dir=RAW, reference_dir=REFERENCE, default_user_id="005SANDBOX")
    p1 = routed[routed["priority"] == "P1"].iloc[0].to_dict()
    task = tasks[tasks["signal_id"] == p1["signal_id"]].iloc[0].to_dict()
    payload = slack_payload(p1, task)
    assert payload["salesforce_task_url"] == task["salesforce_task_url"]
    assert task["salesforce_task_url"] in payload["text"]
    p2 = routed[routed["priority"] == "P2"].iloc[0].to_dict()
    p2_payload = slack_payload(p2)
    assert "salesforce_task_url" not in p2_payload


def test_streamlit_followup_status_uses_dry_run_tasks() -> None:
    routed = pd.read_csv(PROCESSED / "build2_routed_signals.csv")
    tasks = plan_p1_tasks(routed, raw_dir=RAW, reference_dir=REFERENCE, default_user_id="005SANDBOX")
    view = attach_followup_status(routed, tasks, as_of="2026-12-22")
    p1 = view[view["priority"] == "P1"]
    other = view[view["priority"] != "P1"]
    assert set(p1["followup_status"]) == {"open"}
    assert set(other["followup_status"]) == {""}
    assert set(p1["followup_rep"]) == set(p1["owner"])
    assert set(other["followup_rep"]) == {""}
    overdue_view = attach_followup_status(routed, tasks, as_of="2026-12-23")
    assert set(overdue_view.loc[overdue_view["priority"] == "P1", "followup_status"]) == {"overdue"}


def test_escalate_lists_overdue_with_as_of(tmp_path: Path) -> None:
    processed = _isolated_build2(tmp_path)
    tasks = pd.read_csv(processed / "build2_followup_tasks.csv")
    assert build_escalation_alerts(tasks, as_of="2026-12-22", reference_dir=REFERENCE) == []
    alerts = build_escalation_alerts(tasks, as_of="2026-12-23", reference_dir=REFERENCE)
    assert len(alerts) == 62
    assert alerts[0]["channel"].startswith("#")
    assert "SLA missed" in alerts[0]["text"]
    assert alerts[0]["salesforce_task_url"]
