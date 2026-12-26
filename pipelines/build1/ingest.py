"""Ingest and normalize Apollo exports and inbound signup lists."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipelines.build1.domains import canonicalize_domain, email_domain
from pipelines.build1.emails import normalize_email


def _clean_text(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip()
    return "" if text.lower() in {"nan", "none", "null"} else text


def _clean_int(value: object) -> int | None:
    if value is None or (isinstance(value, float) and pd.isna(value)) or str(value).strip() == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def ingest_apollo(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    rows = []
    for idx, row in raw.iterrows():
        email = normalize_email(row.get("Email"))
        website = canonicalize_domain(row.get("Website"))
        rows.append(
            {
                "source_system": "apollo",
                "source_file": path.name,
                "source_row_id": f"{path.stem}:{idx + 2}",
                "first_name": _clean_text(row.get("First Name")),
                "last_name": _clean_text(row.get("Last Name")),
                "email": email,
                "title": _clean_text(row.get("Title")),
                "company_name": _clean_text(row.get("Company")),
                "raw_domain": website or email_domain(email),
                "employee_count": _clean_int(row.get("Employees")),
                "industry": _clean_text(row.get("Industry")),
                "list_owner": _clean_text(row.get("Exported By")),
                "linkedin_url": _clean_text(row.get("Person Linkedin Url")),
                "inbound_source": "",
            }
        )
    return pd.DataFrame(rows)


def ingest_inbound(path: Path) -> pd.DataFrame:
    raw = pd.read_csv(path)
    rows = []
    for _, row in raw.iterrows():
        email = normalize_email(row.get("email"))
        domain = canonicalize_domain(row.get("company_domain"))
        rows.append(
            {
                "source_system": "inbound",
                "source_file": path.name,
                "source_row_id": _clean_text(row.get("signup_id")) or f"inbound:{_}",
                "first_name": _clean_text(row.get("first_name")),
                "last_name": _clean_text(row.get("last_name")),
                "email": email,
                "title": _clean_text(row.get("job_title")),
                "company_name": _clean_text(row.get("company_name")),
                "raw_domain": domain or email_domain(email),
                "employee_count": _clean_int(row.get("employee_count")),
                "industry": "",
                "list_owner": "",
                "linkedin_url": "",
                "inbound_source": _clean_text(row.get("source")),
            }
        )
    return pd.DataFrame(rows)


def ingest_sources(raw_dir: Path) -> pd.DataFrame:
    frames = []
    for path in sorted(raw_dir.glob("apollo_export_*.csv")):
        frames.append(ingest_apollo(path))
    inbound_path = raw_dir / "inbound_signups.csv"
    frames.append(ingest_inbound(inbound_path))
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)
