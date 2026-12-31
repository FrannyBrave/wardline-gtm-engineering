"""Small synthetic sandbox run. Dry run is the default. Secrets are never logged."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pandas as pd

from pipelines.build1.domains import build_alias_map, resolve_canonical_domain
from pipelines.build1.emails import is_personal_email, is_valid_email, normalize_email
from pipelines.build1.enrich import EnrichmentRun, build_salesforce_truth, waterfall_enrich_frame
from pipelines.build1.filters import customer_canonical_domains
from pipelines.build1.ingest import ingest_sources
from wardline.config import DUCKDB_PATH, PROCESSED_DIR, RAW_DIR
from wardline.demo import patch_plan, prepare_demo_warehouse, record_approval
from wardline.env import env_flag, env_value, load_env
from wardline.hubspot_sync import sync_approved_hubspot_patches, sync_build1_to_hubspot
from wardline.salesforce_sync import sync_approved_salesforce_patches

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_ENV_NAMES = (
    "HUBSPOT_ACCESS_TOKEN",
    "SALESFORCE_PASSWORD",
    "SALESFORCE_SECURITY_TOKEN",
    "WEBHOOK_HMAC_SECRET",
    "APOLLO_API_KEY",
    "SLACK_WEBHOOK_URL",
)
DEFAULT_ACCOUNT_LIMIT = 5
DEFAULT_MAX_WRITES = 10
LOG_NAME = "sandbox_run_log.jsonl"


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def redact_text(value: object) -> str:
    text = "" if value is None else str(value)
    load_env()
    for name in SECRET_ENV_NAMES:
        secret = env_value(name)
        if secret:
            text = text.replace(secret, "[redacted]")
    def _email(match: re.Match[str]) -> str:
        domain = match.group(0).split("@", 1)[1]
        return f"***@{domain}"
    return EMAIL_RE.sub(_email, text)


def redact_record(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): redact_record(item) for key, item in value.items()}
    if isinstance(value, list):
        return [redact_record(item) for item in value]
    if isinstance(value, str):
        return redact_text(value)
    return value


def sandbox_max_writes() -> int:
    load_env()
    raw = env_value("SANDBOX_MAX_WRITES")
    if not raw:
        return DEFAULT_MAX_WRITES
    try:
        limit = int(raw)
    except ValueError as exc:
        raise ValueError("SANDBOX_MAX_WRITES must be an integer.") from exc
    if limit < 0:
        raise ValueError("SANDBOX_MAX_WRITES must be 0 or more.")
    return limit


def select_sandbox_accounts(
    *,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path = DUCKDB_PATH,
    limit: int = DEFAULT_ACCOUNT_LIMIT,
) -> list[str]:
    buyers = pd.read_csv(processed_dir / "verified_security_buyers.csv")
    signals = pd.read_csv(processed_dir / "build2_routed_signals.csv")
    patches = patch_plan(db_path)
    buyer_domains = set(buyers["canonical_domain"].astype(str))
    signal_domains = set(signals["canonical_domain"].astype(str))
    hubspot_domains = set(patches.loc[patches["target_system"] == "hubspot", "canonical_domain"].astype(str))
    salesforce_domains = set(patches.loc[patches["target_system"] == "salesforce", "canonical_domain"].astype(str))
    prospects = sorted(buyer_domains & signal_domains & hubspot_domains)
    customers = sorted(salesforce_domains & signal_domains)
    prospect_slots = min(3, limit)
    selected = prospects[:prospect_slots]
    for domain in customers:
        if len(selected) >= limit:
            break
        if domain not in selected:
            selected.append(domain)
    for domain in prospects[prospect_slots:]:
        if len(selected) >= limit:
            break
        if domain not in selected:
            selected.append(domain)
    return selected[:limit]


def _append_log(path: Path, action: str, detail: dict[str, Any]) -> dict[str, Any]:
    row = {"logged_at": _now(), "action": action, "detail": redact_record(detail)}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def enrich_account_slice(
    domains: list[str],
    *,
    raw_dir: Path = RAW_DIR,
) -> list[dict[str, Any]]:
    ingested = ingest_sources(raw_dir)
    salesforce = pd.read_csv(raw_dir / "salesforce_accounts.csv")
    alias_map = build_alias_map(salesforce)
    customers = customer_canonical_domains(salesforce, alias_map)
    truth = build_salesforce_truth(salesforce, alias_map)
    wanted = set(domains)
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in ingested.to_dict(orient="records"):
        row["email"] = normalize_email(row.get("email"))
        row["canonical_domain"] = resolve_canonical_domain(row.get("raw_domain"), alias_map)
        if row["canonical_domain"] not in wanted:
            continue
        if not row["email"] or not is_valid_email(row["email"]) or is_personal_email(row["email"]):
            continue
        if row["email"] in seen:
            continue
        seen.add(row["email"])
        if row["canonical_domain"] in customers:
            rows.append(
                {
                    "canonical_domain": row["canonical_domain"],
                    "email": row["email"],
                    "disposition": "suppress",
                    "reason_code": "EXISTING_CUSTOMER",
                }
            )
            continue
        rows.append(row)
    enrichable = [row for row in rows if row.get("disposition") != "suppress"]
    enrichment_run = EnrichmentRun()
    try:
        if enrichable:
            enriched = waterfall_enrich_frame(
                pd.DataFrame(enrichable),
                truth,
                enrichment_run=enrichment_run,
            )
            kept = enriched.to_dict(orient="records")
        else:
            kept = []
    finally:
        enrichment_run.close()
    suppressed = [row for row in rows if row.get("disposition") == "suppress"]
    preview = []
    for row in kept:
        preview.append(
            {
                "canonical_domain": row.get("canonical_domain"),
                "email": row.get("email"),
                "title": row.get("title"),
                "title_source": row.get("title_source"),
                "cloud_provider": row.get("cloud_provider"),
                "cloud_provider_source": row.get("cloud_provider_source"),
                "apollo_calls": enrichment_run.apollo_calls,
            }
        )
    preview.extend(suppressed)
    return preview


def route_account_slice(domains: list[str], processed_dir: Path = PROCESSED_DIR) -> list[dict[str, Any]]:
    signals = pd.read_csv(processed_dir / "build2_routed_signals.csv")
    sliced = signals[signals["canonical_domain"].astype(str).isin(domains)]
    preview = []
    for row in sliced.to_dict(orient="records"):
        preview.append(
            {
                "signal_id": row.get("signal_id"),
                "canonical_domain": row.get("canonical_domain"),
                "canonical_account_name": row.get("canonical_account_name"),
                "priority": row.get("priority"),
                "owner": row.get("owner"),
                "sla_deadline": row.get("sla_deadline"),
                "routing_destination": row.get("routing_destination"),
                "email": row.get("email"),
            }
        )
    return preview


def preview_patches(domains: list[str], db_path: Path = DUCKDB_PATH) -> list[dict[str, Any]]:
    patches = patch_plan(db_path)
    sliced = patches[patches["canonical_domain"].astype(str).isin(domains)]
    preview = []
    for row in sliced.to_dict(orient="records"):
        preview.append(
            {
                "patch_id": row.get("patch_id"),
                "canonical_domain": row.get("canonical_domain"),
                "target_system": row.get("target_system"),
                "field": row.get("field"),
                "before_value": row.get("before_value"),
                "after_value": row.get("after_value"),
                "latest_decision": row.get("latest_decision"),
                "dry_run": True,
            }
        )
    return preview


def _approve_selected_patches(patches: list[dict[str, Any]], db_path: Path) -> int:
    approved = 0
    for patch in patches:
        if str(patch.get("latest_decision") or "") == "approved":
            continue
        record_approval(
            str(patch["patch_id"]),
            "approved",
            db_path=db_path,
            actor="sandbox",
            note="Sandbox run approval. Sent only with --apply and keys.",
        )
        approved += 1
    return approved


def _remaining(max_writes: int, written: int) -> int:
    return max(0, max_writes - written)


def run_sandbox_demo(
    *,
    apply: bool = False,
    account_limit: int = DEFAULT_ACCOUNT_LIMIT,
    max_writes: int | None = None,
    raw_dir: Path = RAW_DIR,
    processed_dir: Path = PROCESSED_DIR,
    db_path: Path = DUCKDB_PATH,
    log_path: Path | None = None,
    hubspot_client=None,
    salesforce_client=None,
) -> dict[str, Any]:
    load_env()
    prepare_demo_warehouse(db_path)
    write_cap = sandbox_max_writes() if max_writes is None else max_writes
    log_file = log_path or (processed_dir / LOG_NAME)
    domains = select_sandbox_accounts(processed_dir=processed_dir, db_path=db_path, limit=account_limit)
    summary: dict[str, Any] = {
        "mode": "apply" if apply else "dry_run",
        "accounts": domains,
        "account_count": len(domains),
        "max_writes": write_cap,
        "enriched_rows": 0,
        "routed_signals": 0,
        "patch_preview": 0,
        "approvals_recorded": 0,
        "written": 0,
        "skipped_reason": "",
        "log_path": str(log_file),
    }
    _append_log(log_file, "start", {"mode": summary["mode"], "accounts": domains, "max_writes": write_cap})

    enriched = enrich_account_slice(domains, raw_dir=raw_dir)
    summary["enriched_rows"] = len(enriched)
    _append_log(log_file, "enrichment", {"rows": enriched, "apollo_key_set": bool(env_value("APOLLO_API_KEY"))})

    routed = route_account_slice(domains, processed_dir=processed_dir)
    summary["routed_signals"] = len(routed)
    _append_log(log_file, "signal_routing", {"signals": routed})

    patches = preview_patches(domains, db_path=db_path)
    summary["patch_preview"] = len(patches)
    _append_log(log_file, "crm_patch_preview", {"patches": patches})

    if not apply:
        summary["skipped_reason"] = "dry-run default. Pass --apply to write."
        hubspot_load = sync_build1_to_hubspot(
            apply=False,
            processed_dir=processed_dir,
            db_path=db_path,
            domains=set(domains),
        )
        hubspot_patches = sync_approved_hubspot_patches(apply=False, db_path=db_path, domains=set(domains))
        salesforce_patches = sync_approved_salesforce_patches(apply=False, db_path=db_path, domains=set(domains))
        summary["hubspot_load"] = hubspot_load
        summary["hubspot_patches"] = hubspot_patches
        summary["salesforce_patches"] = salesforce_patches
        _append_log(log_file, "dry_run", {"hubspot_load": hubspot_load, "hubspot_patches": hubspot_patches, "salesforce_patches": salesforce_patches})
        _append_log(log_file, "finish", summary)
        return summary

    summary["approvals_recorded"] = _approve_selected_patches(patches, db_path)
    _append_log(log_file, "approvals", {"recorded": summary["approvals_recorded"]})

    written = 0
    hubspot_ready = bool(hubspot_client) or (
        bool(env_value("HUBSPOT_ACCESS_TOKEN")) and env_flag("HUBSPOT_ALLOW_WRITES")
    )
    salesforce_ready = bool(salesforce_client) or (
        bool(env_value("SALESFORCE_USERNAME"))
        and bool(env_value("SALESFORCE_PASSWORD"))
        and env_flag("SALESFORCE_ALLOW_WRITES")
    )

    if hubspot_ready:
        hubspot_load = sync_build1_to_hubspot(
            apply=True,
            processed_dir=processed_dir,
            db_path=db_path,
            client=hubspot_client,
            domains=set(domains),
            max_writes=_remaining(write_cap, written),
        )
        written += int(hubspot_load.get("written") or 0)
        hubspot_patches = sync_approved_hubspot_patches(
            apply=True,
            db_path=db_path,
            client=hubspot_client,
            domains=set(domains),
            max_writes=_remaining(write_cap, written),
        )
        written += int(hubspot_patches.get("written") or 0)
    else:
        hubspot_load = sync_build1_to_hubspot(apply=False, processed_dir=processed_dir, db_path=db_path, domains=set(domains))
        hubspot_patches = sync_approved_hubspot_patches(apply=False, db_path=db_path, domains=set(domains))
        hubspot_load["skipped_reason"] = "HubSpot token or HUBSPOT_ALLOW_WRITES is missing. Staying offline."
        hubspot_patches["skipped_reason"] = hubspot_load["skipped_reason"]

    if salesforce_ready and _remaining(write_cap, written) > 0:
        salesforce_patches = sync_approved_salesforce_patches(
            apply=True,
            db_path=db_path,
            client=salesforce_client,
            domains=set(domains),
            max_writes=_remaining(write_cap, written),
        )
        written += int(salesforce_patches.get("written") or 0)
    else:
        salesforce_patches = sync_approved_salesforce_patches(apply=False, db_path=db_path, domains=set(domains))
        if not salesforce_ready:
            salesforce_patches["skipped_reason"] = "Salesforce credentials or SALESFORCE_ALLOW_WRITES is missing. Staying offline."
        elif _remaining(write_cap, written) == 0:
            salesforce_patches["skipped_reason"] = "write cap reached"

    summary["written"] = written
    summary["hubspot_load"] = hubspot_load
    summary["hubspot_patches"] = hubspot_patches
    summary["salesforce_patches"] = salesforce_patches
    if written == 0 and not summary["skipped_reason"]:
        summary["skipped_reason"] = "No CRM writes ran. Keys, write flags, and --apply are all required."
    _append_log(
        log_file,
        "crm_writes",
        {
            "written": written,
            "hubspot_load": hubspot_load,
            "hubspot_patches": hubspot_patches,
            "salesforce_patches": salesforce_patches,
        },
    )
    _append_log(log_file, "finish", {key: value for key, value in summary.items() if key != "log_path"})
    return summary


def print_sandbox_summary(summary: dict[str, Any]) -> None:
    print("Wardline sandbox run. Synthetic data only.")
    print(f"  Mode:             {summary['mode']}")
    print(f"  Accounts:         {summary['account_count']}")
    for domain in summary["accounts"]:
        print(f"    {domain}")
    print(f"  Enriched rows:    {summary['enriched_rows']}")
    print(f"  Routed signals:   {summary['routed_signals']}")
    print(f"  Patch preview:    {summary['patch_preview']}")
    print(f"  Approvals logged: {summary['approvals_recorded']}")
    print(f"  CRM writes:       {summary['written']} of {summary['max_writes']}")
    if summary.get("skipped_reason"):
        print(f"  Note:             {summary['skipped_reason']}")
    print(f"  Run log:          {summary['log_path']}")
