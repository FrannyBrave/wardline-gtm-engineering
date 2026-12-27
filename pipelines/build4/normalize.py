"""Normalize Marcus tracker dates and Red/Yellow/Green health notes."""

from __future__ import annotations

import re
from datetime import date, datetime

import pandas as pd

from pipelines.build4.constants import AS_OF_YEAR, HEALTH_GREEN, HEALTH_RED, HEALTH_UNKNOWN, HEALTH_YELLOW, UNRESOLVED_DATE_TOKENS

_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}


def _blank(value: object) -> bool:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return True
    return str(value).strip() == ""


def normalize_health(value: object) -> str:
    if _blank(value):
        return HEALTH_UNKNOWN
    text = str(value).strip().lower()
    if "red" in text or "at risk" in text:
        return HEALTH_RED
    if "yel" in text:
        return HEALTH_YELLOW
    if text in {"g", "green"} or text.startswith("green"):
        return HEALTH_GREEN
    return HEALTH_UNKNOWN


def normalize_status(value: object) -> str:
    if _blank(value):
        return "unknown"
    text = " ".join(str(value).strip().lower().split())
    if text in {"waiting on it", "blocked", "tbd"}:
        return "blocked" if text != "tbd" else "unknown"
    if text in {"in progress", "in-progress"}:
        return "in_progress"
    return text.replace(" ", "_")


def normalize_blocker(value: object) -> str:
    if _blank(value):
        return ""
    text = " ".join(str(value).strip().split())
    lowered = text.lower()
    if "waiting on it" in lowered:
        return "waiting_on_it"
    if "sso" in lowered:
        return "waiting_on_sso"
    if "jira" in lowered:
        return "jira_blocker"
    if "server access" in lowered:
        return "waiting_on_server_access"
    if "legal" in lowered:
        return "waiting_on_legal"
    if lowered in {"tbd", "none?"}:
        return "unspecified"
    return text


def parse_messy_date(value: object) -> tuple[str, str]:
    """Return (iso_date_or_empty, parse_status)."""
    if _blank(value):
        return "", "blank"
    if isinstance(value, datetime):
        return value.date().isoformat(), "parsed"
    if isinstance(value, date):
        return value.isoformat(), "parsed"
    text = str(value).strip()
    lowered = text.lower().rstrip("?")
    if any(token in lowered for token in UNRESOLVED_DATE_TOKENS):
        return "", "unresolved"
    for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            return datetime.strptime(text, fmt).date().isoformat(), "parsed"
        except ValueError:
            pass
    match = re.fullmatch(r"(\d{1,2})/(\d{1,2})", text)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        try:
            return date(AS_OF_YEAR, month, day).isoformat(), "parsed"
        except ValueError:
            return "", "unresolved"
    match = re.fullmatch(r"(\d{1,2})-([A-Za-z]{3})", text)
    if match:
        day = int(match.group(1))
        month = _MONTHS.get(match.group(2).lower())
        if month:
            try:
                return date(AS_OF_YEAR, month, day).isoformat(), "parsed"
            except ValueError:
                return "", "unresolved"
    match = re.fullmatch(r"([A-Za-z]{3})\s+(\d{1,2})", lowered)
    if match:
        month = _MONTHS.get(match.group(1))
        day = int(match.group(2))
        if month:
            try:
                return date(AS_OF_YEAR, month, day).isoformat(), "parsed"
            except ValueError:
                return "", "unresolved"
    return "", "unresolved"
