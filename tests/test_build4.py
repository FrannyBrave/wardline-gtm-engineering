from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

import pandas as pd

from pipelines.build4.alerts import alert_is_valid
from pipelines.build4.constants import EXPECTED_TABS
from pipelines.build4.marcus import build_name_index, parse_marcus_workbook
from pipelines.build4.normalize import normalize_health, parse_messy_date
from pipelines.build4.run import run_build4
from pipelines.build4.signals import analyze_usage
from pipelines.build3.identity import load_alias_map

REPO = Path(__file__).resolve().parents[1]
RAW = REPO / "data" / "raw"
PROCESSED = REPO / "data" / "processed"
REFERENCE = REPO / "data" / "reference"
DB = REPO / "data" / "wardline.duckdb"

PROTECTED_FILES = [
    *(RAW.glob("*")),
    PROCESSED / "verified_security_buyers.csv",
    PROCESSED / "instantly_outbound_buyers.csv",
    PROCESSED / "hubspot_outbound_buyers.csv",
    PROCESSED / "build1_rejection_suppression_log.csv",
    PROCESSED / "build1_row_decisions.csv",
    PROCESSED / "build1_funnel_summary.json",
    PROCESSED / "build2_routed_signals.csv",
    PROCESSED / "build2_slack_alerts.json",
    PROCESSED / "build2_suppression_log.csv",
    PROCESSED / "build3_crm_reconciliation.csv",
    PROCESSED / "build3_revenue_reconciliation.csv",
    PROCESSED / "build3_funnel_audit.csv",
    PROCESSED / "build3_sync_patch_plan.json",
]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _protected_hashes() -> dict[str, str]:
    return {str(path.relative_to(REPO)): _sha256(path) for path in PROTECTED_FILES if path.is_file()}


def _run_isolated(tmp_path: Path) -> tuple[dict, Path]:
    processed = tmp_path / "processed"
    processed.mkdir()
    shutil.copy(PROCESSED / "build3_revenue_reconciliation.csv", processed / "build3_revenue_reconciliation.csv")
    db_copy = tmp_path / "wardline.duckdb"
    shutil.copy(DB, db_copy)
    summary = run_build4(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=db_copy,
        load_warehouse=True,
    )
    return summary, processed


def test_messy_dates_and_health_notes_normalize() -> None:
    assert parse_messy_date("10/4") == ("2026-10-04", "parsed")
    assert parse_messy_date("2026/10/04") == ("2026-10-04", "parsed")
    assert parse_messy_date("4-Oct") == ("2026-10-04", "parsed")
    assert parse_messy_date("TBD") == ("", "unresolved")
    assert parse_messy_date("waiting on IT") == ("", "unresolved")
    assert normalize_health("RED - 25 open tickets") == "Red"
    assert normalize_health("yelow") == "Yellow"
    assert normalize_health("YELLOW waiting on SSO") == "Yellow"
    assert normalize_health("Green ") == "Green"
    assert normalize_health("G") == "Green"
    assert normalize_health("green-ish") == "Green"
    assert normalize_health("at risk??") == "Red"


def test_all_14_marcus_tabs_parsed_without_silent_drops() -> None:
    salesforce = pd.read_csv(RAW / "salesforce_accounts.csv")
    alias_map = load_alias_map(salesforce, pd.read_csv(REFERENCE / "domain_aliases.csv"))
    name_index = build_name_index(salesforce, alias_map)
    parsed, stats = parse_marcus_workbook(RAW / "marcus_implementation_tracker.xlsx", alias_map, name_index)
    assert stats["tabs_parsed"] == 14
    assert stats["tab_names"] == list(EXPECTED_TABS)
    assert stats["customer_rows"] > 0
    assert stats["blank_rows"] > 0
    assert stats["unmapped_customer_rows"] == 0
    assert len(parsed) == stats["customer_rows"] + stats["blank_rows"]
    customer_rows = parsed[parsed["row_kind"] == "customer"]
    assert set(customer_rows["source_tab"]) == set(EXPECTED_TABS)
    assert customer_rows["canonical_domain"].astype(str).str.len().gt(0).all()


def test_high_friction_and_scan_drop_detection(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    health = pd.read_csv(processed / "build4_customer_health.csv")
    friction = health[health["open_setup_tickets"] >= 20]
    assert len(friction) >= 8
    assert friction["high_friction"].astype(str).str.lower().isin(["true", "1"]).all()
    decay = health[health["usage_decay"].astype(str).str.lower().isin(["true", "1"])]
    assert len(decay) >= 8
    assert (decay["scan_ratio"].astype(float) < 0.60).all()
    assert summary["high_friction_accounts"] >= 8


def test_renewal_window_scan_drop_early_warning_fixture() -> None:
    usage = pd.DataFrame(
        {
            "usage_date": pd.date_range("2026-08-25", periods=120, freq="D"),
            "company_key": ["fixture"] * 120,
            "account_name": ["Fixture Co"] * 120,
            "domain": ["fixture.example"] * 120,
            "plan_tier": ["Growth"] * 120,
            "connected_servers": [8] * 120,
            "daily_scans": [100] * 90 + [50] * 30,
            "slack_alerts": [0] * 120,
            "jira_alerts": [0] * 120,
            "renewal_date": ["2027-02-10"] * 120,
        }
    )
    customers = pd.DataFrame(
        [{"company_key": "fixture", "domain": "fixture.example", "renewal_date": "2027-02-10"}]
    )
    result = analyze_usage(usage, customers, {"fixture.example": "fixture.example"}, pd.Timestamp("2026-12-22"))
    row = result.iloc[0]
    assert bool(row["scan_drop"]) is True
    assert bool(row["renewal_window_40_70"]) is True
    assert bool(row["early_warning"]) is True
    assert float(row["scan_ratio"]) < 0.60


def test_true_arr_ties_to_build3(tmp_path: Path) -> None:
    summary, processed = _run_isolated(tmp_path)
    health = pd.read_csv(processed / "build4_customer_health.csv")
    revenue = pd.read_csv(PROCESSED / "build3_revenue_reconciliation.csv")
    merged = health.merge(revenue[["company_key", "recommended_acv"]], on="company_key", how="left")
    assert merged["recommended_acv"].notna().all()
    assert (merged["true_arr"].astype(float) == merged["recommended_acv"].astype(float)).all()
    red = merged[merged["health_score"] == "Red"]
    assert (red["true_arr_at_risk"].astype(float) == red["recommended_acv"].astype(float)).all()
    assert summary["arr_mismatches"] == 0
    assert summary["true_arr_total"] == float(revenue["recommended_acv"].sum())


def test_build4_idempotent_rerun(tmp_path: Path) -> None:
    summary1, processed = _run_isolated(tmp_path)
    names = (
        "build4_onboarding_normalized.csv",
        "build4_customer_health.csv",
        "build4_churn_alerts.json",
    )
    hashes1 = {name: _sha256(processed / name) for name in names}
    summary2 = run_build4(
        raw_dir=RAW,
        processed_dir=processed,
        reference_dir=REFERENCE,
        db_path=tmp_path / "wardline.duckdb",
        load_warehouse=True,
    )
    hashes2 = {name: _sha256(processed / name) for name in names}
    assert hashes1 == hashes2
    assert summary1["true_arr_at_risk"] == summary2["true_arr_at_risk"]
    alerts = json.loads((processed / "build4_churn_alerts.json").read_text())
    assert alerts
    assert all(alert_is_valid(alert) for alert in alerts)


def test_build4_does_not_edit_raw_or_prior_builds(tmp_path: Path) -> None:
    before = _protected_hashes()
    _run_isolated(tmp_path)
    after = _protected_hashes()
    assert before == after
