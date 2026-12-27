"""Parse Marcus's messy 14-tab implementation workbook."""

from __future__ import annotations

import re
from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from pipelines.build1.domains import canonicalize_domain, resolve_canonical_domain
from pipelines.build4.constants import EXPECTED_TABS
from pipelines.build4.normalize import normalize_blocker, normalize_health, normalize_status, parse_messy_date

_NAME_RE = re.compile(r"[^a-z0-9]+")

HEADER_ALIASES = {
    "customer": "account_name",
    "account name": "account_name",
    "account": "account_name",
    "company": "account_name",
    "customer name": "account_name",
    "domain": "domain",
    "website": "domain",
    "health": "health_raw",
    "health score": "health_raw",
    "health at close": "health_raw",
    "go live": "target_go_live_raw",
    "target go-live": "target_go_live_raw",
    "go live date": "target_go_live_raw",
    "status": "status_raw",
    "onboarding stage": "status_raw",
    "blocker": "blocker_raw",
    "what's blocked": "blocker_raw",
    "notes": "notes",
    "csm notes": "notes",
    "comment": "notes",
    "note": "notes",
    "csm": "csm",
    "owner": "csm",
    "plan": "plan_tier",
}


def normalize_name(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return _NAME_RE.sub("", str(value).strip().lower())


def build_name_index(salesforce_accounts: pd.DataFrame, alias_map: dict[str, str]) -> dict[str, str]:
    index: dict[str, str] = {}
    for row in salesforce_accounts.itertuples(index=False):
        domain = resolve_canonical_domain(getattr(row, "domain", ""), alias_map)
        name = normalize_name(getattr(row, "account_name", ""))
        if name and domain:
            index.setdefault(name, domain)
    return index


def _header_map(values: list[object]) -> dict[int, str]:
    mapping: dict[int, str] = {}
    for idx, value in enumerate(values):
        key = "" if value is None else str(value).strip().lower()
        mapping[idx] = HEADER_ALIASES.get(key, key.replace(" ", "_") or f"col_{idx}")
    return mapping


def parse_marcus_workbook(
    path: Path,
    alias_map: dict[str, str],
    name_index: dict[str, str],
) -> tuple[pd.DataFrame, dict]:
    wb = load_workbook(path, data_only=True)
    parsed_rows: list[dict] = []
    blank_rows = 0
    data_rows = 0
    tabs_seen = list(wb.sheetnames)

    for tab in wb.sheetnames:
        ws = wb[tab]
        header_row_idx = None
        headers: dict[int, str] = {}
        for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
            values = list(row)
            if header_row_idx is None:
                lowered = ["" if v is None else str(v).strip().lower() for v in values]
                if any(token in lowered for token in ("customer", "account name", "account", "company", "customer name", "csm")):
                    header_row_idx = row_idx
                    headers = _header_map(values)
                continue
            if all(v is None or str(v).strip() == "" for v in values):
                blank_rows += 1
                parsed_rows.append(
                    {
                        "source_tab": tab,
                        "source_row": row_idx,
                        "row_kind": "blank",
                        "account_name": "",
                        "raw_domain": "",
                        "canonical_domain": "",
                        "canonical_account_name": "",
                        "status_raw": "",
                        "status_normalized": "",
                        "blocker_raw": "",
                        "blocker_reason": "",
                        "health_raw": "",
                        "health_normalized": "",
                        "target_go_live_raw": "",
                        "target_go_live": "",
                        "go_live_parse_status": "blank",
                        "csm": "",
                        "notes": "",
                        "mapped": False,
                    }
                )
                continue

            data_rows += 1
            record = {headers.get(i, f"col_{i}"): values[i] if i < len(values) else None for i in range(max(len(values), len(headers)))}
            account_name = record.get("account_name")
            # CSM Assignments stores CSM first and Account second.
            if tab == "CSM Assignments":
                account_name = record.get("account_name") or record.get("account")
                if not account_name and len(values) > 1:
                    account_name = values[1]
            raw_domain = record.get("domain") or ""
            canonical = resolve_canonical_domain(raw_domain, alias_map) if raw_domain else ""
            if not canonical:
                canonical = name_index.get(normalize_name(account_name), "")
            go_live_raw = record.get("target_go_live_raw") or record.get("go_live") or ""
            go_live, go_live_status = parse_messy_date(go_live_raw)
            health_raw = record.get("health_raw") or ""
            status_raw = record.get("status_raw") or ""
            blocker_raw = record.get("blocker_raw") or record.get("notes") or status_raw
            parsed_rows.append(
                {
                    "source_tab": tab,
                    "source_row": row_idx,
                    "row_kind": "customer",
                    "account_name": "" if account_name is None else str(account_name).strip(),
                    "raw_domain": "" if raw_domain is None else str(raw_domain).strip(),
                    "canonical_domain": canonical,
                    "canonical_account_name": "",
                    "status_raw": "" if status_raw is None else str(status_raw).strip(),
                    "status_normalized": normalize_status(status_raw),
                    "blocker_raw": "" if blocker_raw is None else str(blocker_raw).strip(),
                    "blocker_reason": normalize_blocker(blocker_raw),
                    "health_raw": "" if health_raw is None else str(health_raw).strip(),
                    "health_normalized": normalize_health(health_raw),
                    "target_go_live_raw": "" if go_live_raw is None else str(go_live_raw).strip(),
                    "target_go_live": go_live,
                    "go_live_parse_status": go_live_status,
                    "csm": "" if record.get("csm") is None else str(record.get("csm")).strip(),
                    "notes": "" if record.get("notes") is None else str(record.get("notes")).strip(),
                    "mapped": bool(canonical),
                }
            )
    wb.close()

    out = pd.DataFrame(parsed_rows)
    stats = {
        "tabs_parsed": len(tabs_seen),
        "tab_names": tabs_seen,
        "expected_tabs_present": list(tabs_seen) == list(EXPECTED_TABS),
        "customer_rows": int((out["row_kind"] == "customer").sum()) if not out.empty else 0,
        "blank_rows": blank_rows,
        "data_rows": data_rows,
        "mapped_customer_rows": int(((out["row_kind"] == "customer") & out["mapped"]).sum()) if not out.empty else 0,
        "unmapped_customer_rows": int(((out["row_kind"] == "customer") & ~out["mapped"]).sum()) if not out.empty else 0,
    }
    return out, stats
