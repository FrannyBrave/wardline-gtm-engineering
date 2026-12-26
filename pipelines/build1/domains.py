"""Domain canonicalization and parent/subsidiary alias collapsing."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pandas as pd

_DOMAIN_RE = re.compile(r"^[a-z0-9.-]+\.[a-z]{2,}$")


def canonicalize_domain(value: object) -> str:
    """Normalize a website, domain, or URL to a bare lowercase host."""
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = str(value).strip().lower()
    if not text or text in {"nan", "none", "null"}:
        return ""
    if "://" not in text:
        text = "http://" + text
    parsed = urlparse(text)
    host = parsed.netloc or parsed.path
    host = host.split("@")[-1]
    host = host.split(":")[0]
    host = host.strip(".")
    if host.startswith("www."):
        host = host[4:]
    host = host.strip("/")
    return host


def email_domain(email: object) -> str:
    text = "" if email is None or (isinstance(email, float) and pd.isna(email)) else str(email).strip().lower()
    if "@" not in text:
        return ""
    return canonicalize_domain(text.split("@", 1)[1])


def is_plausible_domain(domain: str) -> bool:
    return bool(domain) and bool(_DOMAIN_RE.match(domain))


def build_alias_map(salesforce_accounts: pd.DataFrame) -> dict[str, str]:
    """Map every known Salesforce domain onto one canonical account domain.

    Duplicate / subsidiary rows carry `duplicate_of_domain`. Parent rows map to
    themselves. The pipeline never depends on exact company-name strings.
    """
    alias_map: dict[str, str] = {}
    for row in salesforce_accounts.itertuples(index=False):
        domain = canonicalize_domain(getattr(row, "domain", ""))
        parent = canonicalize_domain(getattr(row, "duplicate_of_domain", ""))
        if not domain:
            continue
        canonical = parent or domain
        alias_map[domain] = canonical
        alias_map.setdefault(canonical, canonical)
    return alias_map


def resolve_canonical_domain(domain: object, alias_map: dict[str, str]) -> str:
    current = canonicalize_domain(domain)
    seen: set[str] = set()
    while current and current in alias_map and alias_map[current] != current:
        if current in seen:
            break
        seen.add(current)
        current = alias_map[current]
    return current


def canonical_account_name(canonical_domain: str, salesforce_accounts: pd.DataFrame) -> str:
    matches = salesforce_accounts[
        salesforce_accounts["domain"].map(canonicalize_domain) == canonical_domain
    ]
    if matches.empty:
        return ""
    primary = matches
    if "is_duplicate_record" in matches.columns:
        non_dup = matches[~matches["is_duplicate_record"].astype(str).str.lower().isin(["true", "1"])]
        if not non_dup.empty:
            primary = non_dup
    return str(primary.iloc[0]["account_name"])
