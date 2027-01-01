"""Ingest inbound, Snowflake usage, and partner-risk signals."""

from __future__ import annotations

import csv
from pathlib import Path

import duckdb
import pandas as pd

from pipelines.build2.constants import HIGH_USAGE_SCAN_FLOOR, HIGH_USAGE_WINDOW_DAYS
from wardline.config import DUCKDB_PATH, RAW_DIR


def _read_table(db_path: Path, sql: str, csv_fallback: Path) -> pd.DataFrame:
    if db_path.exists():
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            return con.execute(sql).df()
        finally:
            con.close()
    return pd.read_csv(csv_fallback)


def load_inbound(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    df = _read_table(db_path, "SELECT * FROM raw.inbound_signups", raw_dir / "inbound_signups.csv")
    df["source_system"] = "inbound"
    df["source_row_id"] = df["signup_id"].astype(str)
    return df


def load_usage(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    df = _read_table(db_path, "SELECT * FROM raw.snowflake_usage_daily", raw_dir / "snowflake_usage_daily.csv")
    df["usage_date"] = pd.to_datetime(df["usage_date"])
    return df


def load_salesforce_accounts(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    return _read_table(db_path, "SELECT * FROM raw.salesforce_accounts", raw_dir / "salesforce_accounts.csv")


def load_opportunities(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    return _read_table(
        db_path, "SELECT * FROM raw.salesforce_opportunities", raw_dir / "salesforce_opportunities.csv"
    )


def load_billing(db_path: Path = DUCKDB_PATH, raw_dir: Path = RAW_DIR) -> pd.DataFrame:
    return _read_table(db_path, "SELECT * FROM raw.salesforce_billing", raw_dir / "salesforce_billing.csv")


def load_build1_buyers(db_path: Path = DUCKDB_PATH, processed_dir: Path | None = None) -> pd.DataFrame:
    if db_path.exists():
        con = duckdb.connect(str(db_path), read_only=True)
        try:
            tables = {
                row[0]
                for row in con.execute(
                    "SELECT table_name FROM information_schema.tables WHERE table_schema = 'processed'"
                ).fetchall()
            }
            if "verified_security_buyers" in tables:
                return con.execute("SELECT * FROM processed.verified_security_buyers").df()
        finally:
            con.close()
    processed_dir = processed_dir or (RAW_DIR.parent / "processed")
    return pd.read_csv(processed_dir / "verified_security_buyers.csv")


def parse_partner_files(paths: list[Path]) -> tuple[pd.DataFrame, pd.DataFrame]:
    findings_frames = []
    skipped_frames = []
    for path in paths:
        findings, skipped = parse_partner_csv(path)
        if not findings.empty:
            findings_frames.append(findings)
        if not skipped.empty:
            skipped_frames.append(skipped)
    findings = pd.concat(findings_frames, ignore_index=True) if findings_frames else pd.DataFrame()
    skipped = pd.concat(skipped_frames, ignore_index=True) if skipped_frames else pd.DataFrame()
    return findings, skipped


def parse_partner_csv(path: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Parse the messy weekly partner CSV into findings and non-finding rows."""
    findings: list[dict] = []
    skipped: list[dict] = []
    with path.open(newline="") as fh:
        reader = csv.reader(fh)
        header_seen = False
        for line_number, row in enumerate(reader, start=1):
            values = [cell.strip() for cell in row]
            if not any(values):
                skipped.append(
                    {
                        "source_system": "partner_risk",
                        "source_row_id": f"partner:{path.name}:{line_number}",
                        "reason_detail": "blank partner row",
                    }
                )
                continue
            joined = ",".join(values).lower()
            if not header_seen:
                if values and values[0].lower() == "company name":
                    header_seen = True
                    skipped.append(
                        {
                            "source_system": "partner_risk",
                            "source_row_id": f"partner:{path.name}:{line_number}",
                            "reason_detail": "partner header row",
                        }
                    )
                else:
                    skipped.append(
                        {
                            "source_system": "partner_risk",
                            "source_row_id": f"partner:{path.name}:{line_number}",
                            "reason_detail": "partner preamble row",
                        }
                    )
                continue
            company = values[0] if values else ""
            domain = values[1] if len(values) > 1 else ""
            risk = values[2] if len(values) > 2 else ""
            severity = values[3] if len(values) > 3 else ""
            found_on = values[4] if len(values) > 4 else ""
            cloud = values[5] if len(values) > 5 else ""
            notes = values[6] if len(values) > 6 else ""
            asset = values[8] if len(values) > 8 else (values[7] if len(values) > 7 else "")
            if not company and not domain and not risk:
                skipped.append(
                    {
                        "source_system": "partner_risk",
                        "source_row_id": f"partner:{path.name}:{line_number}",
                        "reason_detail": "empty partner finding",
                    }
                )
                continue
            findings.append(
                {
                    "source_system": "partner_risk",
                    "source_file": path.name,
                    "source_row_id": f"partner:{path.name}:{line_number}",
                    "company_name": company,
                    "raw_domain": domain,
                    "risk": risk,
                    "severity_raw": severity,
                    "found_on": found_on,
                    "cloud_raw": cloud,
                    "notes": notes,
                    "asset": asset,
                    "raw_line": joined,
                }
            )
    return pd.DataFrame(findings), pd.DataFrame(skipped)


def detect_usage_signals(usage: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Emit one evaluation row per paying account, plus trigger flags."""
    if usage.empty:
        return pd.DataFrame(), pd.DataFrame()

    last_date = usage["usage_date"].max()
    window_start = last_date - pd.Timedelta(days=HIGH_USAGE_WINDOW_DAYS - 1)
    recent = usage[usage["usage_date"] >= window_start]
    rows = []
    for company_key, group in usage.groupby("company_key", sort=True):
        recent_group = recent[recent["company_key"] == company_key]
        latest = group.sort_values("usage_date").iloc[-1]
        max_servers_window = int(recent_group["connected_servers"].max()) if not recent_group.empty else int(latest["connected_servers"])
        max_servers_all = int(group["connected_servers"].max())
        avg_scans = float(recent_group["daily_scans"].mean()) if not recent_group.empty else float(latest["daily_scans"])
        min_scans = float(recent_group["daily_scans"].min()) if not recent_group.empty else float(latest["daily_scans"])
        plan = str(latest["plan_tier"])
        sixth_server = plan == "Team" and max_servers_window >= 6
        high_usage = min_scans >= HIGH_USAGE_SCAN_FLOOR and avg_scans >= HIGH_USAGE_SCAN_FLOOR
        rows.append(
            {
                "source_system": "snowflake",
                "source_row_id": f"snowflake:{company_key}",
                "company_key": company_key,
                "account_name": latest["account_name"],
                "raw_domain": latest["domain"],
                "plan_tier": plan,
                "connected_servers": max_servers_window,
                "max_connected_servers": max_servers_all,
                "avg_daily_scans_7d": round(avg_scans, 2),
                "min_daily_scans_7d": round(min_scans, 2),
                "renewal_date": latest.get("renewal_date", ""),
                "sixth_server_trigger": sixth_server,
                "high_usage_spike": high_usage,
                "has_trigger": bool(sixth_server or high_usage),
            }
        )
    evaluated = pd.DataFrame(rows)
    triggered = evaluated[evaluated["has_trigger"]].copy()
    idle = evaluated[~evaluated["has_trigger"]].copy()
    return triggered, idle
