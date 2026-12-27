"""Build 4 constants for tracker parsing, health scoring, and alerts."""

from datetime import date

AS_OF_DATE = date(2026, 12, 22)
AS_OF_YEAR = 2026

EXPECTED_TABS = (
    "Overview",
    "Active Onboarding",
    "Team Plan",
    "Growth Plan",
    "Enterprise",
    "Waiting on Customer",
    "Waiting on IT",
    "Jira Blockers",
    "Go-Live",
    "At Risk",
    "Renewals",
    "CSM Assignments",
    "Notes Dump",
    "Archive",
)

UNRESOLVED_DATE_TOKENS = (
    "tbd",
    "waiting on it",
    "asap",
    "last tuesday",
    "next week maybe",
    "pending legal",
    "none?",
)

HIGH_FRICTION_SETUP_TICKETS = 20
SCAN_DROP_RATIO = 0.60
BASELINE_DAYS = 90
RECENT_DAYS = 30
RENEWAL_WINDOW_MIN = 40
RENEWAL_WINDOW_MAX = 70

HEALTH_RED = "Red"
HEALTH_YELLOW = "Yellow"
HEALTH_GREEN = "Green"
HEALTH_UNKNOWN = "Unknown"
