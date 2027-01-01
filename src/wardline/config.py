"""Shared paths and generation constants."""

from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
REFERENCE_DIR = DATA_DIR / "reference"
DUCKDB_PATH = DATA_DIR / "wardline.duckdb"
STATE_DIR = DATA_DIR / "state"
STATE_DB_PATH = STATE_DIR / "wardline_state.duckdb"
DAILY_FEED_PATH = RAW_DIR / "daily_feed.json"
DAILY_RUNS_DEMO_PATH = PROCESSED_DIR / "daily_runs_demo.json"
HEALTH_CHECKS_PATH = REFERENCE_DIR / "health_checks.yaml"
HEALTH_DEMO_PATH = PROCESSED_DIR / "system_health_demo.json"
HEALTH_REPORT_PATH = PROCESSED_DIR / "health_report.json"
HEALTH_SUMMARY_PATH = PROCESSED_DIR / "health_summary.md"
HEALTH_ALERTS_PATH = PROCESSED_DIR / "health_alerts.jsonl"
RUNBOOK_PATH = REPO_ROOT / "docs" / "runbook.md"

SEED = 42
AS_OF_DATE = date(2026, 12, 22)
DAY0 = AS_OF_DATE
LAST_MONTH_START = date(2026, 11, 1)
LAST_MONTH_END = date(2026, 11, 30)

N_CUSTOMERS = 160
N_PROSPECTS = 100
N_DUPLICATE_ACCOUNTS = 16
N_SALESFORCE_ACCOUNTS = N_CUSTOMERS + N_PROSPECTS + N_DUPLICATE_ACCOUNTS  # 276
N_MISSING_FIELD_ACCOUNTS = N_SALESFORCE_ACCOUNTS // 3  # 92

N_HUBSPOT_QUALIFIED_LAST_MONTH = 340
N_SALESFORCE_DEMOS_LAST_MONTH = 65

PERSONAL_EMAIL_DOMAINS = (
    "gmail.com",
    "yahoo.com",
    "hotmail.com",
    "outlook.com",
    "icloud.com",
    "proton.me",
    "aol.com",
)

BUYER_TITLES = (
    "CISO",
    "VP of Security",
    "Head of Cloud Infrastructure",
    "Director of Information Security",
    "VP of Infrastructure",
)

WRONG_PERSONA_TITLES = (
    "IT Helpdesk Technician",
    "Desktop Support Specialist",
    "Office Manager",
    "Facilities Coordinator",
    "Technical Recruiter",
    "Help Desk Analyst",
    "IT Support Associate",
)

PLAN_ACV = {
    "Team": 18000,
    "Growth": 42000,
    "Enterprise": 90000,
}
