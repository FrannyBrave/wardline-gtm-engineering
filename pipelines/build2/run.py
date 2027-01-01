"""Build 2 orchestrator: ingest signals, resolve accounts, route, and alert."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build2.alerts import alert_is_valid, build_slack_alerts, write_slack_alerts
from pipelines.build2.constants import REASON_PARTNER_HEADER
from datetime import date

from pipelines.build2.ingest import (
    detect_usage_signals,
    load_billing,
    load_build1_buyers,
    load_inbound,
    load_opportunities,
    load_salesforce_accounts,
    load_usage,
    parse_partner_csv,
    parse_partner_files,
)
from pipelines.build2.resolve import build_account_directory, build_name_index, load_alias_map
from pipelines.build2.route import (
    enforce_owner_collisions,
    owner_collision_count,
    route_inbound_row,
    route_partner_row,
    route_usage_row,
    suppression_row,
)
from pipelines.build2.warehouse import load_build2_into_duckdb
from wardline.config import AS_OF_DATE, DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.followup import FOLLOWUP_TASKS_NAME, plan_p1_tasks, write_followup_tasks
from wardline.incremental import (
    delta_counts,
    fingerprint,
    merge_frames,
    partner_files_for_as_of,
    partner_files_through,
    read_csv_if_exists,
)
from wardline.state import (
    classify_keys,
    known_ids,
    record_processed_keys,
    remember_ids,
    resolve_state_path,
    set_watermark,
)

ROUTED_COLUMNS = [
    "signal_id",
    "source_system",
    "source_row_id",
    "signal_type",
    "canonical_domain",
    "canonical_account_name",
    "account_status",
    "priority",
    "owner",
    "owner_role",
    "routing_destination",
    "sla_deadline",
    "cloud_provider",
    "icp_tier",
    "plan_tier",
    "email",
    "title",
    "recommended_next_step",
    "reason_code",
]


def _alias_frame(reference_dir: Path) -> pd.DataFrame | None:
    path = reference_dir / "domain_aliases.csv"
    if path.exists():
        return pd.read_csv(path)
    return None


def run_build2(
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    reference_dir: Path = REFERENCE_DIR,
    db_path: Path = DUCKDB_PATH,
    load_warehouse: bool = True,
    incremental: bool = False,
    as_of: date | None = None,
    state_path: Path | None = None,
) -> dict:
    as_of = as_of or AS_OF_DATE
    state_path = resolve_state_path(state_path or db_path)
    inbound = load_inbound(db_path, raw_dir)
    usage = load_usage(db_path, raw_dir)
    salesforce = load_salesforce_accounts(db_path, raw_dir)
    opportunities = load_opportunities(db_path, raw_dir)
    billing = load_billing(db_path, raw_dir)
    buyers = load_build1_buyers(db_path, processed_dir)
    if incremental:
        partner_paths = partner_files_through(raw_dir, as_of)
    else:
        partner_paths = [raw_dir / "partner_risk_weekly_2026-12-21.csv"]
    if not partner_paths:
        partner_paths = [raw_dir / "partner_risk_weekly_2026-12-21.csv"]
    partner_findings, partner_skipped = parse_partner_files(partner_paths)
    if partner_findings.empty:
        partner_findings = pd.DataFrame(
            columns=[
                "source_system",
                "source_file",
                "source_row_id",
                "company_name",
                "raw_domain",
                "risk",
                "severity_raw",
                "found_on",
                "cloud_raw",
                "notes",
                "asset",
                "raw_line",
            ]
        )
    if partner_skipped.empty:
        partner_skipped = pd.DataFrame(columns=["source_system", "source_row_id", "reason_detail"])
    previous_routed = read_csv_if_exists(processed_dir / "build2_routed_signals.csv") if incremental else pd.DataFrame()
    previous_alerts_path = processed_dir / "build2_slack_alerts.json"
    usage_triggers, usage_idle = detect_usage_signals(usage)

    source_keys: dict[str, str] = {}
    for row in inbound.to_dict(orient="records"):
        source_keys[f"inbound:{row.get('signup_id')}"] = fingerprint(
            [row.get("email"), row.get("source"), row.get("company_domain"), row.get("job_title")]
        )
    if not partner_findings.empty:
        for row in partner_findings.to_dict(orient="records"):
            source_keys[str(row.get("source_row_id"))] = fingerprint(
                [row.get("company_name"), row.get("raw_domain"), row.get("risk"), row.get("severity_raw")]
            )
    if not partner_skipped.empty:
        for row in partner_skipped.to_dict(orient="records"):
            source_keys[str(row.get("source_row_id"))] = fingerprint([row.get("reason_detail")])
    usage_accounts_preview = (
        pd.concat([usage_triggers, usage_idle], ignore_index=True) if not usage.empty else pd.DataFrame()
    )
    if not usage_accounts_preview.empty:
        for row in usage_accounts_preview.to_dict(orient="records"):
            source_keys[str(row.get("source_row_id"))] = fingerprint(
                [row.get("connected_servers"), row.get("avg_daily_scans_7d"), row.get("has_trigger")]
            )
    classified = classify_keys("build2", source_keys, state_path) if incremental else {
        "new": list(source_keys),
        "changed": [],
        "skipped": [],
    }
    already_routed = known_ids("state.routed_signals", "signal_id", state_path) if incremental else set()

    alias_map = load_alias_map(salesforce, _alias_frame(reference_dir))
    name_index = build_name_index(salesforce, alias_map)
    directory = build_account_directory(salesforce, opportunities, billing, buyers, alias_map)

    routed_rows: list[dict] = []
    suppressed_rows: list[dict] = []

    for row in inbound.to_dict(orient="records"):
        routed, suppressed = route_inbound_row(row, directory, alias_map, name_index)
        if routed:
            routed_rows.append(routed)
        if suppressed:
            suppressed_rows.append(suppressed)

    for row in partner_findings.to_dict(orient="records"):
        routed, suppressed = route_partner_row(row, directory, alias_map, name_index)
        if routed:
            routed_rows.append(routed)
        if suppressed:
            suppressed_rows.append(suppressed)

    for row in partner_skipped.to_dict(orient="records"):
        suppressed_rows.append(
            suppression_row(
                {
                    "signal_id": row.get("source_row_id"),
                    "source_system": "partner_risk",
                    "source_row_id": row.get("source_row_id"),
                    "signal_type": "partner_non_finding",
                },
                REASON_PARTNER_HEADER,
                row.get("reason_detail") or "Non-finding partner row",
            )
        )

    usage_accounts = pd.concat([usage_triggers, usage_idle], ignore_index=True) if not usage.empty else pd.DataFrame()
    for row in usage_accounts.to_dict(orient="records"):
        routed, suppressed = route_usage_row(row, directory, alias_map, name_index)
        routed_rows.extend(routed)
        suppressed_rows.extend(suppressed)

    routed = pd.DataFrame(routed_rows)
    if routed.empty:
        routed = pd.DataFrame(columns=ROUTED_COLUMNS)
    else:
        routed = enforce_owner_collisions(routed)
        routed = routed.drop_duplicates(subset=["signal_id"], keep="first")
        routed = routed.sort_values(["priority", "canonical_domain", "signal_id"]).reset_index(drop=True)

    suppressed = pd.DataFrame(suppressed_rows)
    if not suppressed.empty:
        suppressed = suppressed.drop_duplicates(subset=["signal_id", "source_row_id", "reason_code"], keep="first")
        suppressed = suppressed.sort_values(["source_system", "source_row_id", "reason_code"]).reset_index(drop=True)

    processed_dir.mkdir(parents=True, exist_ok=True)
    routed_out = routed[ROUTED_COLUMNS] if not routed.empty else pd.DataFrame(columns=ROUTED_COLUMNS)
    if incremental and not previous_routed.empty:
        routed_out = merge_frames(previous_routed, routed_out, ["signal_id"])
        if not routed_out.empty:
            routed_out = routed_out.sort_values(["priority", "canonical_domain", "signal_id"]).reset_index(drop=True)
    routed_out.to_csv(processed_dir / "build2_routed_signals.csv", index=False)
    suppressed.to_csv(processed_dir / "build2_suppression_log.csv", index=False)
    followup_tasks = plan_p1_tasks(routed_out, raw_dir=raw_dir, reference_dir=reference_dir)
    write_followup_tasks(processed_dir / FOLLOWUP_TASKS_NAME, followup_tasks)
    alerts = build_slack_alerts(routed_out, followup_tasks)
    new_alerts = alerts
    if incremental:
        new_alerts = [alert for alert in alerts if str(alert.get("signal_id") or "") not in already_routed]
        if previous_alerts_path.exists() and not classified["new"] and not classified["changed"]:
            new_alerts = []
    write_slack_alerts(processed_dir / "build2_slack_alerts.json", alerts)
    if incremental:
        remember_ids(
            "state.routed_signals",
            "signal_id",
            [str(value) for value in routed_out["signal_id"].astype(str).tolist()] if not routed_out.empty else [],
            as_of.isoformat(),
            state_path=state_path,
        )
        record_processed_keys("build2", source_keys, as_of.isoformat(), state_path)
        set_watermark("build2", as_of.isoformat(), state_path)

    if load_warehouse:
        load_build2_into_duckdb(processed_dir, db_path)

    inbound_ids = set(inbound["signup_id"].astype(str))
    partner_ids = set(partner_findings["source_row_id"].astype(str)) | set(partner_skipped["source_row_id"].astype(str))
    usage_ids = set(usage_accounts["source_row_id"].astype(str)) if not usage_accounts.empty else set()
    accounted = set(routed_out["source_row_id"].astype(str)) | set(suppressed["source_row_id"].astype(str))
    expected = inbound_ids | partner_ids | usage_ids

    summary = {
        "inbound_rows": int(len(inbound)),
        "partner_csv_lines": int(len(partner_findings) + len(partner_skipped)),
        "partner_findings": int(len(partner_findings)),
        "snowflake_accounts_evaluated": int(len(usage_accounts)),
        "snowflake_usage_rows": int(len(usage)),
        "routed_signals": int(len(routed_out)),
        "suppressed_rows": int(len(suppressed)),
        "source_units": int(len(expected)),
        "accounted_source_units": int(len(expected & accounted)),
        "unaccounted_source_units": int(len(expected - accounted)),
        "owner_collisions": owner_collision_count(routed_out),
        "slack_alerts": int(len(alerts)),
        "new_slack_alerts": int(len(new_alerts)),
        "p1_followup_tasks": int(len(followup_tasks)),
        "partner_files": [path.name for path in partner_paths],
        **delta_counts(classified, len(source_keys)),
        "alerts": int(len(new_alerts) if incremental else len(alerts)),
        "patches": 0,
        "invalid_slack_alerts": int(sum(1 for alert in alerts if not alert_is_valid(alert))),
        "duplicate_signal_ids": int(routed_out["signal_id"].duplicated().sum()) if not routed_out.empty else 0,
        "by_source": routed_out["source_system"].value_counts().to_dict() if not routed_out.empty else {},
        "by_priority": routed_out["priority"].value_counts().to_dict() if not routed_out.empty else {},
        "by_destination": routed_out["routing_destination"].value_counts().to_dict() if not routed_out.empty else {},
        "by_signal_type": routed_out["signal_type"].value_counts().to_dict() if not routed_out.empty else {},
        "suppression_reasons": suppressed["reason_code"].value_counts().to_dict() if not suppressed.empty else {},
        "sixth_server_accounts": sorted(
            routed_out.loc[routed_out["signal_type"] == "expansion_sixth_server", "canonical_domain"].astype(str).tolist()
        )
        if not routed_out.empty
        else [],
    }
    return summary


def print_summary(summary: dict) -> None:
    print("Build 2: signal router and alerting")
    print("\nIngested")
    print(f"  Inbound signup rows:              {summary['inbound_rows']}")
    print(f"  Partner CSV lines:                {summary['partner_csv_lines']}")
    print(f"  Partner findings:                 {summary['partner_findings']}")
    print(f"  Snowflake usage rows:             {summary['snowflake_usage_rows']}")
    print(f"  Snowflake accounts evaluated:     {summary['snowflake_accounts_evaluated']}")
    print("\nOutputs")
    print(f"  Routed signals:                   {summary['routed_signals']}")
    print(f"  Suppression / log rows:           {summary['suppressed_rows']}")
    print(f"  Slack alerts:                     {summary['slack_alerts']}")
    print(f"  P1 follow-up tasks:               {summary['p1_followup_tasks']}")
    print(f"  Source units accounted:           {summary['accounted_source_units']} / {summary['source_units']}")
    print(f"  Unaccounted source units:         {summary['unaccounted_source_units']}")
    print(f"  Owner collisions:                 {summary['owner_collisions']}")
    print(f"  Duplicate signal IDs:             {summary['duplicate_signal_ids']}")
    print(f"  Invalid Slack alerts:             {summary['invalid_slack_alerts']}")
    print("\nRouted by source")
    for key, count in sorted(summary["by_source"].items()):
        print(f"  {key}: {count}")
    print("\nRouted by priority")
    for key, count in sorted(summary["by_priority"].items()):
        print(f"  {key}: {count}")
    print("\nRouted by destination")
    for key, count in sorted(summary["by_destination"].items()):
        print(f"  {key}: {count}")
    print("\nRouted by signal type")
    for key, count in sorted(summary["by_signal_type"].items()):
        print(f"  {key}: {count}")
    print("\nSuppression reasons")
    for key, count in sorted(summary["suppression_reasons"].items(), key=lambda item: (-item[1], item[0])):
        print(f"  {key}: {count}")
    print("\nTeam 6th-server expansion accounts")
    for domain in summary["sixth_server_accounts"]:
        print(f"  {domain}")
