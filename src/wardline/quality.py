"""Named quality gates over processed pipeline outputs. Synthetic pack only."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from datetime import date

from pipelines.build2.ingest import detect_usage_signals, parse_partner_csv, parse_partner_files
from wardline.config import AS_OF_DATE, PROCESSED_DIR, RAW_DIR
from wardline.incremental import partner_files_through

EXPECTED_RAW_ROWS = 520
EXPECTED_BUYERS = 216
EXPECTED_ACCOUNTS = 96
EXPECTED_BDR_COLLISIONS = 0
EXPECTED_SOURCE_UNITS = 368
EXPECTED_CUSTOMER_LEAKS = 0
EXPECTED_PATCHES = 268
EXPECTED_TRUSTWORTHY_ARR = 8_264_000
EXPECTED_DRIFTED_ACCOUNTS = 32
EXPECTED_SCORED = 160
EXPECTED_ARR_AT_RISK = 1_139_000
EXPECTED_ARR_MISMATCHES = 0

REPORT_NAME = "quality_report.json"


def _gate(name: str, expected: Any, actual: Any, passed: bool | None = None) -> dict[str, Any]:
    if passed is None:
        passed = actual == expected
    return {
        "name": name,
        "expected": expected,
        "actual": actual,
        "pass": bool(passed),
    }


def _read_csv(path: Path) -> pd.DataFrame:
    return pd.read_csv(path)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text())


def _missing_gate(name: str, path: Path) -> dict[str, Any]:
    return _gate(name, "file present", f"missing {path.name}", passed=False)


def _build1_gates(processed_dir: Path) -> list[dict[str, Any]]:
    summary_path = processed_dir / "build1_funnel_summary.json"
    buyers_path = processed_dir / "verified_security_buyers.csv"
    decisions_path = processed_dir / "build1_row_decisions.csv"
    gates: list[dict[str, Any]] = []

    if not summary_path.exists():
        gates.append(_missing_gate("build1_raw_rows", summary_path))
        gates.append(_missing_gate("build1_outbound_ready_buyers", summary_path))
        gates.append(_missing_gate("build1_canonical_accounts", summary_path))
        gates.append(_missing_gate("build1_bdr_collisions", summary_path))
    else:
        summary = _read_json(summary_path)
        gates.append(_gate("build1_raw_rows", EXPECTED_RAW_ROWS, int(summary.get("total_raw_rows", -1))))
        gates.append(
            _gate(
                "build1_outbound_ready_buyers",
                EXPECTED_BUYERS,
                int(summary.get("outbound_ready_buyers", -1)),
            )
        )
        gates.append(
            _gate(
                "build1_canonical_accounts",
                EXPECTED_ACCOUNTS,
                int(summary.get("unique_canonical_accounts", -1)),
            )
        )
        gates.append(
            _gate(
                "build1_bdr_collisions",
                EXPECTED_BDR_COLLISIONS,
                int(summary.get("bdr_collisions", -1)),
            )
        )

    if not buyers_path.exists():
        gates.append(_missing_gate("build1_buyer_file_count", buyers_path))
    else:
        buyers = _read_csv(buyers_path)
        gates.append(_gate("build1_buyer_file_count", EXPECTED_BUYERS, int(len(buyers))))

    if not decisions_path.exists():
        gates.append(_missing_gate("build1_reason_codes", decisions_path))
    else:
        decisions = _read_csv(decisions_path)
        blank = int(decisions["reason_code"].isna().sum() + (decisions["reason_code"].astype(str).str.strip() == "").sum())
        gates.append(_gate("build1_decision_rows", EXPECTED_RAW_ROWS, int(len(decisions))))
        gates.append(_gate("build1_reason_codes", 0, blank))

    return gates


def _expected_source_units(raw_dir: Path) -> set[str]:
    inbound = pd.read_csv(raw_dir / "inbound_signups.csv")
    usage = pd.read_csv(raw_dir / "snowflake_usage_daily.csv")
    usage["usage_date"] = pd.to_datetime(usage["usage_date"])
    partner_findings, partner_skipped = parse_partner_csv(raw_dir / "partner_risk_weekly_2026-12-21.csv")
    usage_triggers, usage_idle = detect_usage_signals(usage)
    usage_accounts = (
        pd.concat([usage_triggers, usage_idle], ignore_index=True)
        if not usage.empty
        else pd.DataFrame()
    )
    inbound_ids = set(inbound["signup_id"].astype(str))
    partner_ids = set()
    if not partner_findings.empty:
        partner_ids |= set(partner_findings["source_row_id"].astype(str))
    if not partner_skipped.empty:
        partner_ids |= set(partner_skipped["source_row_id"].astype(str))
    usage_ids = set(usage_accounts["source_row_id"].astype(str)) if not usage_accounts.empty else set()
    return inbound_ids | partner_ids | usage_ids


def _build2_gates(processed_dir: Path, raw_dir: Path) -> list[dict[str, Any]]:
    routed_path = processed_dir / "build2_routed_signals.csv"
    suppressed_path = processed_dir / "build2_suppression_log.csv"
    gates: list[dict[str, Any]] = []

    if not routed_path.exists() or not suppressed_path.exists():
        missing = routed_path if not routed_path.exists() else suppressed_path
        gates.append(_missing_gate("build2_source_units_accounted", missing))
        gates.append(_missing_gate("build2_customer_leaks", missing))
        return gates

    routed = _read_csv(routed_path)
    suppressed = _read_csv(suppressed_path)
    expected = _expected_source_units(raw_dir)
    accounted = set(routed["source_row_id"].astype(str)) | set(suppressed["source_row_id"].astype(str))
    accounted_count = len(expected & accounted)
    gates.append(_gate("build2_source_units", EXPECTED_SOURCE_UNITS, int(len(expected))))
    gates.append(
        _gate(
            "build2_source_units_accounted",
            EXPECTED_SOURCE_UNITS,
            int(accounted_count),
            passed=accounted_count == len(expected) == EXPECTED_SOURCE_UNITS,
        )
    )

    leaks = routed[
        (routed["account_status"].astype(str) == "paying_customer")
        & (
            (routed["routing_destination"].astype(str) == "net_new_routing")
            | (routed["owner_role"].astype(str) == "bdr")
        )
    ]
    gates.append(_gate("build2_customer_leaks", EXPECTED_CUSTOMER_LEAKS, int(len(leaks))))
    return gates


def _build3_gates(processed_dir: Path) -> list[dict[str, Any]]:
    plan_path = processed_dir / "build3_sync_patch_plan.json"
    revenue_path = processed_dir / "build3_revenue_reconciliation.csv"
    gates: list[dict[str, Any]] = []

    if not plan_path.exists():
        gates.append(_missing_gate("build3_patch_count", plan_path))
        gates.append(_missing_gate("build3_dry_run", plan_path))
    else:
        plan = _read_json(plan_path)
        patches = plan.get("patches") or []
        gates.append(_gate("build3_patch_count", EXPECTED_PATCHES, int(plan.get("patch_count", len(patches)))))
        dry_run = bool(plan.get("dry_run")) and all(bool(patch.get("dry_run")) for patch in patches)
        gates.append(_gate("build3_dry_run", True, dry_run))

    if not revenue_path.exists():
        gates.append(_missing_gate("build3_trustworthy_arr", revenue_path))
        gates.append(_missing_gate("build3_drifted_accounts", revenue_path))
    else:
        revenue = _read_csv(revenue_path)
        trustworthy = int(round(float(revenue["recommended_acv"].astype(float).sum())))
        drifted = int((revenue["dollar_variance"].astype(float) != 0).sum())
        gates.append(_gate("build3_trustworthy_arr", EXPECTED_TRUSTWORTHY_ARR, trustworthy))
        gates.append(_gate("build3_drifted_accounts", EXPECTED_DRIFTED_ACCOUNTS, drifted))

    return gates


def _build4_gates(processed_dir: Path) -> list[dict[str, Any]]:
    health_path = processed_dir / "build4_customer_health.csv"
    revenue_path = processed_dir / "build3_revenue_reconciliation.csv"
    gates: list[dict[str, Any]] = []

    if not health_path.exists():
        gates.append(_missing_gate("build4_customers_scored", health_path))
        gates.append(_missing_gate("build4_true_arr_at_risk", health_path))
        gates.append(_missing_gate("build4_arr_mismatches", health_path))
        return gates

    health = _read_csv(health_path)
    gates.append(_gate("build4_customers_scored", EXPECTED_SCORED, int(len(health))))
    arr_at_risk = int(round(float(health["true_arr_at_risk"].astype(float).sum())))
    gates.append(_gate("build4_true_arr_at_risk", EXPECTED_ARR_AT_RISK, arr_at_risk))

    if not revenue_path.exists():
        gates.append(_missing_gate("build4_arr_mismatches", revenue_path))
        return gates

    revenue = _read_csv(revenue_path)
    lookup = revenue.set_index("company_key")["recommended_acv"].astype(float).to_dict()
    mismatches = 0
    for row in health.itertuples(index=False):
        expected = float(lookup.get(row.company_key, 0))
        if abs(float(row.true_arr) - expected) > 0.01:
            mismatches += 1
        if row.health_score == "Red" and abs(float(row.true_arr_at_risk) - expected) > 0.01:
            mismatches += 1
        if row.health_score != "Red" and float(row.true_arr_at_risk) != 0:
            mismatches += 1
    gates.append(_gate("build4_arr_mismatches", EXPECTED_ARR_MISMATCHES, mismatches))
    return gates


def run_quality_gates(
    processed_dir: Path = PROCESSED_DIR,
    raw_dir: Path = RAW_DIR,
) -> dict[str, Any]:
    """Evaluate named gates against processed outputs. Does not call a CRM."""
    gates = [
        *_build1_gates(processed_dir),
        *_build2_gates(processed_dir, raw_dir),
        *_build3_gates(processed_dir),
        *_build4_gates(processed_dir),
    ]
    failed = [gate for gate in gates if not gate["pass"]]
    return {
        "synthetic": True,
        "scope": "day0_fixed_totals",
        "passed": not failed,
        "gate_count": len(gates),
        "failed_count": len(failed),
        "gates": gates,
    }


def run_daily_quality_gates(
    processed_dir: Path = PROCESSED_DIR,
    raw_dir: Path = RAW_DIR,
    as_of: date | None = None,
) -> dict[str, Any]:
    """Invariant gates for a daily run after the day 0 snapshot."""
    as_of = as_of or AS_OF_DATE
    gates: list[dict[str, Any]] = []
    decisions_path = processed_dir / "build1_row_decisions.csv"
    buyers_path = processed_dir / "verified_security_buyers.csv"
    routed_path = processed_dir / "build2_routed_signals.csv"
    suppressed_path = processed_dir / "build2_suppression_log.csv"
    plan_path = processed_dir / "build3_sync_patch_plan.json"
    health_path = processed_dir / "build4_customer_health.csv"
    revenue_path = processed_dir / "build3_revenue_reconciliation.csv"

    if decisions_path.exists():
        decisions = _read_csv(decisions_path)
        blank = int(
            decisions["reason_code"].isna().sum() + (decisions["reason_code"].astype(str).str.strip() == "").sum()
        )
        gates.append(_gate("daily_build1_reason_codes", 0, blank))
    else:
        gates.append(_missing_gate("daily_build1_reason_codes", decisions_path))

    if buyers_path.exists():
        buyers = _read_csv(buyers_path)
        collisions = 0
        if not buyers.empty:
            collisions = int((buyers.groupby("canonical_domain")["bdr_owner"].nunique() > 1).sum())
        gates.append(_gate("daily_build1_bdr_collisions", 0, collisions))
    else:
        gates.append(_missing_gate("daily_build1_bdr_collisions", buyers_path))

    if routed_path.exists() and suppressed_path.exists():
        routed = _read_csv(routed_path)
        suppressed = _read_csv(suppressed_path)
        inbound = pd.read_csv(raw_dir / "inbound_signups.csv")
        usage = pd.read_csv(raw_dir / "snowflake_usage_daily.csv")
        usage["usage_date"] = pd.to_datetime(usage["usage_date"])
        partner_findings, partner_skipped = parse_partner_files(partner_files_through(raw_dir, as_of))
        usage_triggers, usage_idle = detect_usage_signals(usage)
        usage_accounts = (
            pd.concat([usage_triggers, usage_idle], ignore_index=True) if not usage.empty else pd.DataFrame()
        )
        expected = set(inbound["signup_id"].astype(str))
        if not partner_findings.empty:
            expected |= set(partner_findings["source_row_id"].astype(str))
        if not partner_skipped.empty:
            expected |= set(partner_skipped["source_row_id"].astype(str))
        if not usage_accounts.empty:
            expected |= set(usage_accounts["source_row_id"].astype(str))
        accounted = set(routed["source_row_id"].astype(str)) | set(suppressed["source_row_id"].astype(str))
        missing = len(expected - accounted)
        gates.append(_gate("daily_build2_unaccounted", 0, missing))
        leaks = routed[
            (routed["account_status"].astype(str) == "paying_customer")
            & (
                (routed["routing_destination"].astype(str) == "net_new_routing")
                | (routed["owner_role"].astype(str) == "bdr")
            )
        ]
        gates.append(_gate("daily_build2_customer_leaks", 0, int(len(leaks))))
        dupes = int(routed["signal_id"].duplicated().sum()) if not routed.empty else 0
        gates.append(_gate("daily_build2_duplicate_signals", 0, dupes))
    else:
        missing_path = routed_path if not routed_path.exists() else suppressed_path
        gates.append(_missing_gate("daily_build2_unaccounted", missing_path))

    if plan_path.exists():
        plan = _read_json(plan_path)
        patches = plan.get("patches") or []
        dry_run = bool(plan.get("dry_run")) and all(bool(patch.get("dry_run")) for patch in patches)
        gates.append(_gate("daily_build3_dry_run", True, dry_run))
    else:
        gates.append(_missing_gate("daily_build3_dry_run", plan_path))

    if health_path.exists() and revenue_path.exists():
        health = _read_csv(health_path)
        revenue = _read_csv(revenue_path)
        lookup = revenue.set_index("company_key")["recommended_acv"].astype(float).to_dict()
        mismatches = 0
        for row in health.itertuples(index=False):
            expected_arr = float(lookup.get(row.company_key, 0))
            if abs(float(row.true_arr) - expected_arr) > 0.01:
                mismatches += 1
        gates.append(_gate("daily_build4_arr_mismatches", 0, mismatches))
        gates.append(_gate("daily_build4_customers_scored", True, int(len(health)) >= EXPECTED_SCORED, passed=int(len(health)) >= EXPECTED_SCORED))
    else:
        missing_path = health_path if not health_path.exists() else revenue_path
        gates.append(_missing_gate("daily_build4_arr_mismatches", missing_path))

    failed = [gate for gate in gates if not gate["pass"]]
    return {
        "synthetic": True,
        "scope": "daily_invariants",
        "passed": not failed,
        "gate_count": len(gates),
        "failed_count": len(failed),
        "gates": gates,
    }


def write_quality_report(report: dict[str, Any], processed_dir: Path = PROCESSED_DIR) -> Path:
    processed_dir.mkdir(parents=True, exist_ok=True)
    path = processed_dir / REPORT_NAME
    path.write_text(json.dumps(report, indent=2) + "\n")
    return path


def format_quality_report(report: dict[str, Any]) -> str:
    scope = report.get("scope") or ""
    if scope == "day0_fixed_totals":
        lines = ["Wardline quality gates. Day 0 fixed synthetic totals. Synthetic data only."]
    elif scope == "daily_invariants":
        lines = ["Wardline daily quality gates. Invariant checks, not day 0 totals. Synthetic data only."]
    else:
        lines = ["Wardline quality gates. Synthetic data only."]
    for gate in report["gates"]:
        status = "PASS" if gate["pass"] else "FAIL"
        lines.append(
            f"  {status}  {gate['name']}: expected {gate['expected']}, actual {gate['actual']}"
        )
    lines.append(f"Result: {report['gate_count'] - report['failed_count']}/{report['gate_count']} passed")
    return "\n".join(lines)
