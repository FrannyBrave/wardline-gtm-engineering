"""Build 1 orchestrator: ingest, clean, enrich, score, export."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from pipelines.build1.constants import (
    REASON_DUPLICATE_CONTACT,
    REASON_EXISTING_CUSTOMER,
    REASON_INVALID_EMAIL,
    REASON_LIKELY_BOUNCE,
    REASON_MISSING_EMAIL,
    REASON_NON_BUYER,
    REASON_OUTBOUND_READY,
    REASON_PERSONAL_EMAIL,
    REASON_ROLE_ACCOUNT,
)
from pipelines.build1.domains import (
    build_alias_map,
    canonical_account_name,
    resolve_canonical_domain,
)
from pipelines.build1.emails import is_personal_email, is_valid_email, mock_verify_email, normalize_email
from pipelines.build1.enrich import EnrichmentRun, build_salesforce_truth, waterfall_enrich_frame
from pipelines.build1.export import write_outputs
from pipelines.build1.filters import (
    assign_bdr_owners,
    collision_count,
    customer_canonical_domains,
    icp_buyer_title,
    is_non_buyer_persona,
    score_icp,
)
from pipelines.build1.ingest import ingest_sources
from pipelines.build1.warehouse import load_build1_into_duckdb
from datetime import date

from wardline.config import AS_OF_DATE, DUCKDB_PATH, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.incremental import delta_counts, fingerprint
from wardline.state import classify_keys, record_processed_keys, resolve_state_path, set_watermark


def _decision(row: dict, disposition: str, reason_code: str, detail: str = "") -> dict:
    return {
        "source_system": row.get("source_system", ""),
        "source_file": row.get("source_file", ""),
        "source_row_id": row.get("source_row_id", ""),
        "email": row.get("email", ""),
        "raw_domain": row.get("raw_domain", ""),
        "canonical_domain": row.get("canonical_domain", ""),
        "company_name": row.get("company_name", ""),
        "title": row.get("title", ""),
        "disposition": disposition,
        "reason_code": reason_code,
        "reason_detail": detail,
    }


def run_build1(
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
    ingested = ingest_sources(raw_dir)
    source_keys = {
        str(row.get("source_row_id")): fingerprint(
            [row.get("email"), row.get("title"), row.get("raw_domain"), row.get("company_name")]
        )
        for row in ingested.to_dict(orient="records")
    }
    classified = classify_keys("build1", source_keys, state_path) if incremental else {
        "new": list(source_keys),
        "changed": [],
        "skipped": [],
    }
    salesforce = pd.read_csv(raw_dir / "salesforce_accounts.csv")
    alias_map = build_alias_map(salesforce)
    customer_domains = customer_canonical_domains(salesforce, alias_map)
    truth = build_salesforce_truth(salesforce, alias_map)

    reference_dir.mkdir(parents=True, exist_ok=True)
    alias_rows = [{"alias_domain": alias, "canonical_domain": canonical} for alias, canonical in sorted(alias_map.items())]
    pd.DataFrame(alias_rows).to_csv(reference_dir / "domain_aliases.csv", index=False)

    decisions: list[dict] = []
    working_rows: list[dict] = []
    seen_emails: set[str] = set()

    raw_counts = {
        "apollo_maya": int((ingested["source_file"] == "apollo_export_maya.csv").sum()),
        "apollo_owen": int((ingested["source_file"] == "apollo_export_owen.csv").sum()),
        "apollo_sofia": int((ingested["source_file"] == "apollo_export_sofia.csv").sum()),
        "inbound_signups": int((ingested["source_file"] == "inbound_signups.csv").sum()),
        "total_raw_rows": int(len(ingested)),
    }

    for row in ingested.to_dict(orient="records"):
        row["email"] = normalize_email(row.get("email"))
        row["canonical_domain"] = resolve_canonical_domain(row.get("raw_domain"), alias_map)
        row["canonical_account_name"] = canonical_account_name(row["canonical_domain"], salesforce)

        if not row["email"]:
            decisions.append(_decision(row, "drop", REASON_MISSING_EMAIL, "Email is blank"))
            continue
        if not is_valid_email(row["email"]):
            decisions.append(_decision(row, "drop", REASON_INVALID_EMAIL, "Email failed syntax check"))
            continue
        if is_personal_email(row["email"]):
            decisions.append(_decision(row, "drop", REASON_PERSONAL_EMAIL, "Consumer mailbox domain"))
            continue
        if row["email"] in seen_emails:
            decisions.append(_decision(row, "drop", REASON_DUPLICATE_CONTACT, "Email already kept from an earlier source row"))
            continue
        seen_emails.add(row["email"])
        working_rows.append(row)

    working = pd.DataFrame(working_rows)
    after_email_hygiene = int(len(working))

    kept_after_suppress: list[dict] = []
    for row in working.to_dict(orient="records"):
        if row.get("canonical_domain") in customer_domains:
            decisions.append(
                _decision(
                    row,
                    "suppress",
                    REASON_EXISTING_CUSTOMER,
                    "Canonical domain matches a Salesforce customer account",
                )
            )
            continue
        kept_after_suppress.append(row)
    working = pd.DataFrame(kept_after_suppress)
    after_customer_suppression = int(len(working))

    enrichment_run = EnrichmentRun()
    try:
        if working.empty:
            enriched = working
        else:
            enriched = waterfall_enrich_frame(working, truth, enrichment_run=enrichment_run)
    finally:
        enrichment_run.close()
    processed_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        enrichment_run.log,
        columns=["email", "canonical_domain", "field", "provider", "filled_at", "apollo_calls"],
    ).to_csv(processed_dir / "build1_enrichment_log.csv", index=False)

    verified_rows: list[dict] = []
    for row in enriched.to_dict(orient="records"):
        ok, status = mock_verify_email(row.get("email"))
        row["email_verification"] = status
        if not ok:
            reason = {
                "LIKELY_BOUNCE": REASON_LIKELY_BOUNCE,
                "ROLE_ACCOUNT": REASON_ROLE_ACCOUNT,
                "INVALID_EMAIL": REASON_INVALID_EMAIL,
                "MISSING_EMAIL": REASON_MISSING_EMAIL,
                "PERSONAL_EMAIL": REASON_PERSONAL_EMAIL,
            }.get(status, REASON_LIKELY_BOUNCE)
            decisions.append(_decision(row, "drop", reason, f"Mock email verification status={status}"))
            continue
        verified_rows.append(row)
    verified = pd.DataFrame(verified_rows)
    after_email_verification = int(len(verified))

    buyer_rows: list[dict] = []
    for row in verified.to_dict(orient="records"):
        title = row.get("title", "")
        if is_non_buyer_persona(title):
            decisions.append(_decision(row, "drop", REASON_NON_BUYER, f"Non-buyer title: {title}"))
            continue
        canonical_title = icp_buyer_title(title)
        if canonical_title:
            row["title"] = canonical_title
        score, fails = score_icp(row)
        row["icp_score"] = score
        if fails:
            decisions.append(_decision(row, "drop", fails[0], "ICP fail: " + ",".join(fails)))
            continue
        buyer_rows.append(row)

    buyers = pd.DataFrame(buyer_rows)
    if not buyers.empty:
        buyers = assign_bdr_owners(buyers)
        buyers = buyers.sort_values(["canonical_domain", "email"]).reset_index(drop=True)
        for row in buyers.to_dict(orient="records"):
            decisions.append(_decision(row, "keep", REASON_OUTBOUND_READY, "Verified ICP security buyer"))

    collisions = collision_count(buyers) if not buyers.empty else 0
    decisions_df = pd.DataFrame(decisions)
    if decisions_df.empty:
        decisions_df = pd.DataFrame(
            columns=[
                "source_system",
                "source_file",
                "source_row_id",
                "email",
                "raw_domain",
                "canonical_domain",
                "company_name",
                "title",
                "disposition",
                "reason_code",
                "reason_detail",
            ]
        )

    reason_counts = (
        decisions_df["reason_code"].value_counts().to_dict() if not decisions_df.empty else {}
    )
    summary = {
        **raw_counts,
        "after_email_hygiene": after_email_hygiene,
        "after_customer_suppression": after_customer_suppression,
        "after_email_verification": after_email_verification,
        "outbound_ready_buyers": int(len(buyers)),
        "unique_canonical_accounts": int(buyers["canonical_domain"].nunique()) if not buyers.empty else 0,
        "bdr_collisions": collisions,
        "reason_counts": {str(k): int(v) for k, v in reason_counts.items()},
        "bdr_owner_counts": buyers["bdr_owner"].value_counts().to_dict() if not buyers.empty else {},
    }
    if incremental:
        record_processed_keys("build1", source_keys, as_of.isoformat(), state_path)
        set_watermark("build1", as_of.isoformat(), state_path)

    write_outputs(processed_dir, buyers if not buyers.empty else pd.DataFrame(columns=list(enriched.columns) + ["icp_score", "bdr_owner", "email_verification"]), decisions_df, summary)
    if load_warehouse:
        load_build1_into_duckdb(processed_dir, raw_dir, db_path)

    summary_path = processed_dir / "build1_funnel_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2) + "\n")
    summary.update(delta_counts(classified, len(source_keys)))
    summary["alerts"] = 0
    summary["patches"] = 0
    return summary


def print_summary(summary: dict) -> None:
    print("Build 1: enrichment and outbound")
    print("\nBefore")
    print(f"  Apollo Maya:     {summary['apollo_maya']}")
    print(f"  Apollo Owen:     {summary['apollo_owen']}")
    print(f"  Apollo Sofia:    {summary['apollo_sofia']}")
    print(f"  Inbound signups: {summary['inbound_signups']}")
    print(f"  Total raw rows:  {summary['total_raw_rows']}")
    print("\nAfter each gate")
    print(f"  After personal/invalid email + contact dedupe: {summary['after_email_hygiene']}")
    print(f"  After existing-customer suppression:           {summary['after_customer_suppression']}")
    print(f"  After mock email verification:                 {summary['after_email_verification']}")
    print(f"  Verified outbound-ready security buyers:       {summary['outbound_ready_buyers']}")
    print(f"  Unique canonical accounts:                     {summary['unique_canonical_accounts']}")
    print(f"  BDR owner collisions:                          {summary['bdr_collisions']}")
    print("\nDisposition reasons")
    for reason, count in sorted(summary["reason_counts"].items(), key=lambda item: (-item[1], item[0])):
        print(f"  {reason}: {count}")
    print("\nBDR assignment")
    for owner, count in sorted(summary["bdr_owner_counts"].items()):
        print(f"  {owner}: {count}")
