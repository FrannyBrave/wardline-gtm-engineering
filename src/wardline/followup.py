"""P1 follow-up tasks, owner maps, and SLA escalation. Synthetic data only."""

from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from wardline.config import AS_OF_DATE, PROCESSED_DIR, RAW_DIR, REFERENCE_DIR
from wardline.env import env_value, load_env

SIGNAL_KEY_FIELD = "Wardline_Signal_Key__c"
TASK_PRIORITY = "High"
TASK_STATUS_OPEN = "Not Started"
TASK_STATUS_COMPLETED = "Completed"
DRY_RUN_HOST = "https://wardline.example.my.salesforce.com"
FOLLOWUP_TASKS_NAME = "build2_followup_tasks.csv"
ESCALATION_ALERTS_NAME = "build2_sla_escalations.json"
OWNER_MAP_NAME = "salesforce_owner_map.json"
DEFAULT_MANAGER_CHANNEL = "#gtm-sla-escalation"
STATUS_TASK_CREATED = "task created"
STATUS_OPEN = "open"
STATUS_COMPLETED = "completed"
STATUS_OVERDUE = "overdue"
P1 = "P1"
SANDBOX_FALLBACK_NOTE = (
    "Sandbox note: routed to the demo user because this rep has no Salesforce user."
)
ROLE_LABELS = {
    "bdr": "BDR",
    "ae": "Account executive",
    "csm": "Customer success manager",
    "csm_ae": "Customer success and account executive",
    "nurture_log": "Nurture log",
}

FOLLOWUP_COLUMNS = [
    "signal_id",
    "signal_key",
    "subject",
    "description",
    "activity_date",
    "priority",
    "status",
    "owner",
    "owner_id",
    "owner_source",
    "what_id",
    "canonical_domain",
    "canonical_account_name",
    "signal_type",
    "sla_deadline",
    "salesforce_task_id",
    "salesforce_task_url",
    "dry_run",
]


def _text(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip()


def load_owner_map(reference_dir: Path = REFERENCE_DIR) -> dict:
    path = reference_dir / OWNER_MAP_NAME
    if not path.exists():
        return {"default_manager_channel": DEFAULT_MANAGER_CHANNEL, "owners": {}}
    payload = json.loads(path.read_text(encoding="utf-8"))
    owners = payload.get("owners") or {}
    return {
        "default_manager_channel": _text(payload.get("default_manager_channel")) or DEFAULT_MANAGER_CHANNEL,
        "owners": owners,
    }


def owner_lookup_keys(owner: object) -> list[str]:
    text = _text(owner)
    if not text:
        return []
    keys = [text]
    if " / " in text:
        first = text.split(" / ", 1)[0].strip()
        if first and first not in keys:
            keys.append(first)
    return keys


def default_salesforce_user_id() -> str:
    load_env()
    return env_value("SALESFORCE_DEFAULT_USER_ID") or "sandbox-user"


def resolve_owner_id(owner: object, owner_map: dict | None = None, default_user_id: str | None = None) -> tuple[str, str]:
    mapping = owner_map if owner_map is not None else load_owner_map()
    fallback = default_user_id if default_user_id is not None else default_salesforce_user_id()
    owners = mapping.get("owners") or {}
    for key in owner_lookup_keys(owner):
        entry = owners.get(key) or {}
        user_id = _text(entry.get("salesforce_user_id") if isinstance(entry, dict) else entry)
        if user_id:
            return user_id, "mapped"
    return fallback, "fallback"


def owner_map_entry(owner: object, owner_map: dict | None = None) -> dict:
    mapping = owner_map if owner_map is not None else load_owner_map()
    owners = mapping.get("owners") or {}
    for key in owner_lookup_keys(owner):
        entry = owners.get(key)
        if isinstance(entry, dict) and entry:
            return entry
        if isinstance(entry, str) and entry.strip():
            return {"salesforce_user_id": entry.strip()}
    return {}


def resolve_owner_role(owner: object, owner_map: dict | None = None, fallback_role: object = "") -> str:
    entry = owner_map_entry(owner, owner_map)
    role = _text(entry.get("role"))
    if role:
        return ROLE_LABELS.get(role, role)
    fallback = _text(fallback_role)
    if fallback:
        return ROLE_LABELS.get(fallback, fallback)
    return "rep"


def resolve_manager(owner: object, owner_map: dict | None = None) -> tuple[str, str]:
    mapping = owner_map if owner_map is not None else load_owner_map()
    default_channel = _text(mapping.get("default_manager_channel")) or DEFAULT_MANAGER_CHANNEL
    owners = mapping.get("owners") or {}
    for key in owner_lookup_keys(owner):
        entry = owners.get(key) or {}
        if not isinstance(entry, dict):
            continue
        manager = _text(entry.get("manager"))
        channel = _text(entry.get("manager_channel")) or default_channel
        if manager or channel:
            return manager or "manager", channel
    return "manager", default_channel


def activity_date_from_sla(sla_deadline: object) -> str:
    text = _text(sla_deadline)
    if not text:
        return AS_OF_DATE.isoformat()
    parsed = pd.to_datetime(text, errors="coerce", utc=False)
    if pd.isna(parsed):
        return text[:10]
    if isinstance(parsed, datetime):
        return parsed.date().isoformat()
    return str(parsed)[:10]


def parse_as_of(value: object | None = None) -> date:
    if value is None or _text(value) == "":
        return AS_OF_DATE
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    parsed = pd.to_datetime(str(value), errors="coerce")
    if pd.isna(parsed):
        raise ValueError(f"as-of date is not valid: {value}")
    return parsed.date()


def dry_run_task_id(signal_key: str) -> str:
    return f"dry-run-{signal_key}"


def task_url(task_id: str, instance_url: str = "") -> str:
    host = _text(instance_url).rstrip("/") or DRY_RUN_HOST
    return f"{host}/lightning/r/Task/{task_id}/view"


def task_subject(signal: dict) -> str:
    account = _text(signal.get("canonical_account_name")) or _text(signal.get("canonical_domain"))
    owner = _text(signal.get("owner")) or "unassigned"
    return f"P1: {_text(signal.get('signal_type'))} at {account} (rep: {owner})"


def assigned_rep_line(signal: dict, owner_source: str, owner_map: dict | None = None) -> str:
    name = _text(signal.get("owner")) or "unassigned"
    role = resolve_owner_role(signal.get("owner"), owner_map, signal.get("owner_role"))
    line = f"Assigned rep: {name}, {role}."
    if owner_source == "fallback":
        return f"{line} {SANDBOX_FALLBACK_NOTE}"
    return line


def task_description(
    signal: dict,
    *,
    owner_source: str = "fallback",
    owner_map: dict | None = None,
) -> str:
    account = _text(signal.get("canonical_account_name")) or _text(signal.get("canonical_domain"))
    why = (
        f"{_text(signal.get('signal_type'))} on a {_text(signal.get('account_status'))} account "
        f"went to {_text(signal.get('routing_destination'))} because {_text(signal.get('recommended_next_step'))}"
    )
    details = [
        f"Signal ID: {_text(signal.get('signal_id'))}",
        f"Account: {account}",
        f"Domain: {_text(signal.get('canonical_domain'))}",
        f"Signal type: {_text(signal.get('signal_type'))}",
        f"Owner: {_text(signal.get('owner'))}",
        f"SLA: {_text(signal.get('sla_deadline'))}",
        f"Cloud: {_text(signal.get('cloud_provider')) or 'unknown'}",
        f"ICP tier: {_text(signal.get('icp_tier'))}",
    ]
    email = _text(signal.get("email"))
    if email:
        details.append(f"Email: {email}")
    title = _text(signal.get("title"))
    if title:
        details.append(f"Title: {title}")
    return (
        f"{assigned_rep_line(signal, owner_source, owner_map)}\n"
        f"Why it routed: {why}\n"
        f"Signal details: {'; '.join(details)}\n"
        f"Expected action: {_text(signal.get('recommended_next_step'))}\n"
        f"Wardline signal key: {_text(signal.get('signal_id'))}"
    )


def account_ids_by_domain(raw_dir: Path = RAW_DIR) -> dict[str, str]:
    path = raw_dir / "salesforce_accounts.csv"
    if not path.exists():
        return {}
    accounts = pd.read_csv(path)
    if accounts.empty:
        return {}
    duplicate = accounts["is_duplicate_record"].astype(str).str.lower().isin(["true", "1"])
    primary = accounts[~duplicate]
    lookup: dict[str, str] = {}
    for row in primary.itertuples(index=False):
        domain = _text(getattr(row, "domain", ""))
        account_id = _text(getattr(row, "account_id", ""))
        if domain and account_id and domain not in lookup:
            lookup[domain] = account_id
    return lookup


def p1_signals(routed: pd.DataFrame) -> pd.DataFrame:
    if routed.empty or "priority" not in routed.columns:
        return routed.iloc[0:0].copy()
    return routed[routed["priority"].astype(str) == P1].copy()


def plan_p1_tasks(
    routed: pd.DataFrame,
    *,
    raw_dir: Path = RAW_DIR,
    reference_dir: Path = REFERENCE_DIR,
    default_user_id: str | None = None,
    instance_url: str = "",
    owner_map: dict | None = None,
) -> pd.DataFrame:
    mapping = owner_map if owner_map is not None else load_owner_map(reference_dir)
    fallback_user = default_user_id if default_user_id is not None else default_salesforce_user_id()
    accounts = account_ids_by_domain(raw_dir)
    rows: list[dict] = []
    for signal in p1_signals(routed).to_dict(orient="records"):
        signal_id = _text(signal.get("signal_id"))
        account = _text(signal.get("canonical_account_name")) or _text(signal.get("canonical_domain"))
        owner_id, owner_source = resolve_owner_id(signal.get("owner"), mapping, fallback_user)
        task_id = dry_run_task_id(signal_id)
        rows.append(
            {
                "signal_id": signal_id,
                "signal_key": signal_id,
                "subject": task_subject(signal),
                "description": task_description(signal, owner_source=owner_source, owner_map=mapping),
                "activity_date": activity_date_from_sla(signal.get("sla_deadline")),
                "priority": TASK_PRIORITY,
                "status": TASK_STATUS_OPEN,
                "owner": _text(signal.get("owner")),
                "owner_id": owner_id,
                "owner_source": owner_source,
                "what_id": accounts.get(_text(signal.get("canonical_domain")), ""),
                "canonical_domain": _text(signal.get("canonical_domain")),
                "canonical_account_name": account,
                "signal_type": _text(signal.get("signal_type")),
                "sla_deadline": _text(signal.get("sla_deadline")),
                "salesforce_task_id": task_id,
                "salesforce_task_url": task_url(task_id, instance_url),
                "dry_run": True,
            }
        )
    frame = pd.DataFrame(rows, columns=FOLLOWUP_COLUMNS)
    if frame.empty:
        return frame
    return frame.sort_values(["canonical_domain", "signal_id"]).reset_index(drop=True)


def is_salesforce_id(value: object) -> bool:
    text = _text(value)
    return bool(text) and text.startswith("00") and not text.startswith("001WL") and len(text) in {15, 18}


def salesforce_task_fields(task: dict) -> dict:
    fields = {
        "Subject": _text(task.get("subject")),
        "Description": _text(task.get("description")),
        "ActivityDate": _text(task.get("activity_date")),
        "Priority": TASK_PRIORITY,
        "Status": _text(task.get("status")) or TASK_STATUS_OPEN,
        "OwnerId": _text(task.get("owner_id")),
    }
    what_id = _text(task.get("what_id"))
    if is_salesforce_id(what_id):
        fields["WhatId"] = what_id
    return {key: value for key, value in fields.items() if value}


def followup_status(task: dict | None, as_of: object | None = None) -> str:
    if not task:
        return ""
    status = _text(task.get("status") or task.get("Status"))
    if status.lower() == TASK_STATUS_COMPLETED.lower():
        return STATUS_COMPLETED
    activity = _text(task.get("activity_date") or task.get("ActivityDate"))
    if not activity:
        return STATUS_TASK_CREATED
    due = parse_as_of(activity)
    today = parse_as_of(as_of)
    if today > due:
        return STATUS_OVERDUE
    if status:
        return STATUS_OPEN
    return STATUS_TASK_CREATED


def attach_followup_status(
    signals: pd.DataFrame,
    tasks: pd.DataFrame,
    as_of: object | None = None,
) -> pd.DataFrame:
    out = signals.copy()
    lookup = {}
    if tasks is not None and not tasks.empty:
        for row in tasks.to_dict(orient="records"):
            lookup[_text(row.get("signal_id"))] = row
    statuses = []
    reps = []
    for row in out.to_dict(orient="records"):
        if _text(row.get("priority")) != P1:
            statuses.append("")
            reps.append("")
            continue
        task = lookup.get(_text(row.get("signal_id")))
        statuses.append(followup_status(task, as_of=as_of))
        reps.append(_text((task or {}).get("owner")) or _text(row.get("owner")))
    out["followup_status"] = statuses
    out["followup_rep"] = reps
    return out


def tasks_by_signal(tasks: pd.DataFrame) -> dict[str, dict]:
    if tasks is None or tasks.empty:
        return {}
    return {_text(row.get("signal_id")): row for row in tasks.to_dict(orient="records")}


def write_followup_tasks(path: Path, tasks: pd.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    out = tasks[FOLLOWUP_COLUMNS] if not tasks.empty else pd.DataFrame(columns=FOLLOWUP_COLUMNS)
    out.to_csv(path, index=False)


def read_followup_tasks(processed_dir: Path = PROCESSED_DIR) -> pd.DataFrame:
    path = processed_dir / FOLLOWUP_TASKS_NAME
    if not path.exists():
        return pd.DataFrame(columns=FOLLOWUP_COLUMNS)
    frame = pd.read_csv(path)
    if frame.empty:
        return pd.DataFrame(columns=FOLLOWUP_COLUMNS)
    return frame


def is_open_task(task: dict) -> bool:
    status = _text(task.get("status") or task.get("Status"))
    return status.lower() != TASK_STATUS_COMPLETED.lower()


def overdue_tasks(tasks: pd.DataFrame | list[dict], as_of: object | None = None) -> list[dict]:
    today = parse_as_of(as_of)
    rows = tasks.to_dict(orient="records") if isinstance(tasks, pd.DataFrame) else list(tasks)
    overdue: list[dict] = []
    for task in rows:
        if not is_open_task(task):
            continue
        activity = _text(task.get("activity_date") or task.get("ActivityDate"))
        if not activity:
            continue
        if today > parse_as_of(activity):
            overdue.append(task)
    overdue.sort(key=lambda item: (_text(item.get("activity_date")), _text(item.get("signal_id") or item.get("signal_key"))))
    return overdue


def escalation_alert(task: dict, as_of: object | None = None, owner_map: dict | None = None) -> dict:
    manager, channel = resolve_manager(task.get("owner"), owner_map)
    today = parse_as_of(as_of).isoformat()
    subject = _text(task.get("subject") or task.get("Subject"))
    url = _text(task.get("salesforce_task_url"))
    owner = _text(task.get("owner"))
    text = (
        f"SLA missed for {subject}. Owner {owner}. "
        f"Due {_text(task.get('activity_date') or task.get('ActivityDate'))}. "
        f"As of {today}. Manager {manager}."
    )
    if url:
        text = f"{text} Task {url}"
    return {
        "channel": channel,
        "manager": manager,
        "owner": owner,
        "signal_id": _text(task.get("signal_id") or task.get("signal_key") or task.get(SIGNAL_KEY_FIELD)),
        "subject": subject,
        "activity_date": _text(task.get("activity_date") or task.get("ActivityDate")),
        "status": _text(task.get("status") or task.get("Status")),
        "as_of": today,
        "salesforce_task_url": url,
        "text": text,
        "synthetic": True,
    }


def build_escalation_alerts(
    tasks: pd.DataFrame | list[dict],
    as_of: object | None = None,
    reference_dir: Path = REFERENCE_DIR,
) -> list[dict]:
    owner_map = load_owner_map(reference_dir)
    alerts = [escalation_alert(task, as_of=as_of, owner_map=owner_map) for task in overdue_tasks(tasks, as_of=as_of)]
    return alerts


def write_escalation_alerts(path: Path, alerts: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(alerts, indent=2) + "\n", encoding="utf-8")
