"""Incremental helpers: partner files by date, fingerprints, and merge."""

from __future__ import annotations

import hashlib
import re
from datetime import date
from pathlib import Path

import pandas as pd

from wardline.config import AS_OF_DATE, RAW_DIR

PARTNER_DATE_RE = re.compile(r"partner_risk_(?:weekly_)?(\d{4}-\d{2}-\d{2})\.csv$")
DAY0_PARTNER = "partner_risk_weekly_2026-12-21.csv"


def partner_file_date(path: Path) -> date | None:
    match = PARTNER_DATE_RE.search(path.name)
    if not match:
        return None
    return date.fromisoformat(match.group(1))


def partner_files_for_as_of(raw_dir: Path = RAW_DIR, as_of: date | None = None) -> list[Path]:
    files = sorted(Path(raw_dir).glob("partner_risk_*.csv"))
    if as_of is None or as_of <= AS_OF_DATE:
        selected = []
        for path in files:
            file_date = partner_file_date(path)
            if path.name == DAY0_PARTNER or (file_date is not None and file_date <= AS_OF_DATE):
                selected.append(path)
        if not selected:
            fallback = Path(raw_dir) / DAY0_PARTNER
            return [fallback] if fallback.exists() else []
        return selected
    return [path for path in files if partner_file_date(path) == as_of]


def partner_files_through(raw_dir: Path = RAW_DIR, as_of: date | None = None) -> list[Path]:
    as_of = as_of or AS_OF_DATE
    selected = []
    for path in sorted(Path(raw_dir).glob("partner_risk_*.csv")):
        file_date = partner_file_date(path)
        if path.name == DAY0_PARTNER or (file_date is not None and file_date <= as_of):
            selected.append(path)
    return selected


def fingerprint(parts: list[object]) -> str:
    raw = "|".join("" if part is None else str(part) for part in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def read_csv_if_exists(path: Path) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


def merge_frames(previous: pd.DataFrame, current: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    if previous.empty:
        return current
    if current.empty:
        return previous
    combined = pd.concat([previous, current], ignore_index=True)
    return combined.drop_duplicates(subset=keys, keep="last").reset_index(drop=True)


def delta_counts(classified: dict[str, list[str]], rows_in: int) -> dict[str, int]:
    return {
        "rows_in": int(rows_in),
        "rows_new": int(len(classified["new"])),
        "rows_changed": int(len(classified["changed"])),
        "rows_skipped": int(len(classified["skipped"])),
    }
