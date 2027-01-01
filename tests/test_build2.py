from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd

from pipelines.build2.alerts import REQUIRED_ALERT_FIELDS, alert_is_valid
from pipelines.build2.ingest import detect_usage_signals, parse_partner_csv
from pipelines.build2.resolve import load_alias_map, resolve_domain, build_name_index
from pipelines.build2.route import make_signal_id, owner_collision_count
from pipelines.build2.run import run_build2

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


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_signal_id_is_deterministic() -> None:
    first = make_signal_id("inbound", "INB-0001")
    second = make_signal_id("inbound", "INB-0001")
    third = make_signal_id("inbound", "INB-0002")
    assert first == second
    assert first != third


def test_alias_domains_resolve_to_canonical_accounts() -> None:
    salesforce = pd.read_csv(RAW / "salesforce_accounts.csv")
    alias_map = load_alias_map(salesforce, pd.read_csv(REFERENCE / "domain_aliases.csv"))
    name_index = build_name_index(salesforce, alias_map)
    assert resolve_domain("acme-labs.io", "Acme Labs", alias_map, name_index) == "acmehealth.com"
    assert resolve_domain("oaklinepay.com", "Oak Line Payments", alias_map, name_index) == "oakline.com"
    assert resolve_domain("", "Acme Labs", alias_map, name_index) == "acmehealth.com"
    assert resolve_domain("", "Cobalt HQ", alias_map, name_index) == "cobaltsaas.com"


def test_sixth_server_expansion_detection() -> None:
    usage = pd.read_csv(RAW / "snowflake_usage_daily.csv")
    usage["usage_date"] = pd.to_datetime(usage["usage_date"])
    triggered, idle = detect_usage_signals(usage)
    sixth = set(triggered.loc[triggered["sixth_server_trigger"], "raw_domain"])
    assert sixth == {"cinder.com", "quillstack.com", "truewire.com"}
    assert triggered["sixth_server_trigger"].sum() == 3
    assert len(triggered) + len(idle) == usage["company_key"].nunique()


def test_partner_csv_parser_keeps_findings_and_accounts_for_other_rows() -> None:
    findings, skipped = parse_partner_csv(RAW / "partner_risk_weekly_2026-12-21.csv")
    assert len(findings) >= 30
    assert "Acme Labs" in set(findings["company_name"])
    assert len(findings) + len(skipped) == sum(1 for _ in (RAW / "partner_risk_weekly_2026-12-21.csv").open())


def _run_isolated(tmp_path: Path) -> tuple[dict, Path]:
    processed = tmp_path / "processed"
    processed.mkdir()
    for name in BUILD1_OUTPUTS:
        shutil.copy(PROCESSED / name, processed / name)
    db_copy = tmp_path / "wardline.duckdb"
    shutil.copy(DB, db_copy)
    summary = run_build2(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=db_copy,
        load_warehouse=True,
    )
    return summary, processed


def test_build2_idempotent_rerun(tmp_path: Path) -> None:
    summary1, processed = _run_isolated(tmp_path)
    hashes1 = {
        name: _sha256(processed / name)
        for name in (
            "build2_routed_signals.csv",
            "build2_suppression_log.csv",
            "build2_slack_alerts.json",
            "build2_followup_tasks.csv",
        )
    }
    summary2 = run_build2(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=tmp_path / "wardline.duckdb",
        load_warehouse=True,
    )
    hashes2 = {name: _sha256(processed / name) for name in hashes1}
    assert hashes1 == hashes2
    assert summary1["routed_signals"] == summary2["routed_signals"]
    routed = pd.read_csv(processed / "build2_routed_signals.csv")
    assert routed["signal_id"].is_unique


def test_build2_accounts_for_every_source_unit(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    assert summary["unaccounted_source_units"] == 0
    routed = pd.read_csv(processed / "build2_routed_signals.csv")
    suppressed = pd.read_csv(processed / "build2_suppression_log.csv")
    inbound = pd.read_csv(RAW / "inbound_signups.csv")
    accounted = set(routed["source_row_id"].astype(str)) | set(suppressed["source_row_id"].astype(str))
    assert set(inbound["signup_id"].astype(str)).issubset(accounted)


def test_customer_expansion_never_routes_to_bdr(tmp_path: Path) -> None:
    _, processed = _run_isolated(tmp_path)
    routed = pd.read_csv(processed / "build2_routed_signals.csv")
    expansion = routed[routed["signal_type"].isin(["expansion_sixth_server", "high_usage_spike"])]
    assert not expansion.empty
    assert set(expansion["routing_destination"]) == {"expansion_alert"}
    assert set(expansion["owner_role"]) == {"csm_ae"}
    assert set(expansion["account_status"]) == {"paying_customer"}
    assert not expansion["owner_role"].eq("bdr").any()

    net_new = routed[routed["routing_destination"] == "net_new_routing"]
    assert not net_new.empty
    assert set(net_new["account_status"]).issubset({"net_new_prospect", "open_opportunity"})
    assert "paying_customer" not in set(net_new["account_status"])
    assert owner_collision_count(routed) == 0


def test_slack_alert_payloads_are_valid(tmp_path: Path) -> None:
    _, processed = _run_isolated(tmp_path)
    alerts = json.loads((processed / "build2_slack_alerts.json").read_text())
    routed = pd.read_csv(processed / "build2_routed_signals.csv")
    assert len(alerts) == len(routed)
    assert alerts
    for alert in alerts:
        assert alert_is_valid(alert)
        for field in REQUIRED_ALERT_FIELDS:
            assert field in alert
        assert alert["priority"] in {"P1", "P2", "P3"}
        assert str(alert["channel"]).startswith("#")
        if alert["priority"] == "P1":
            assert alert.get("salesforce_task_url")
            assert alert["salesforce_task_url"] in alert["text"]
        else:
            assert "salesforce_task_url" not in alert


def test_build2_does_not_rewrite_build1_outputs(tmp_path: Path) -> None:
    before = {name: _sha256(PROCESSED / name) for name in BUILD1_OUTPUTS}
    _run_isolated(tmp_path)
    after = {name: _sha256(PROCESSED / name) for name in BUILD1_OUTPUTS}
    assert before == after
