"""Build 2 constants for signal types, priorities, routing, and suppressions."""

from datetime import datetime, timedelta, timezone

AS_OF = datetime(2026, 12, 22, 9, 0, tzinfo=timezone(timedelta(hours=-6)))

BUYING_INBOUND_SOURCES = frozenset({"free_cloud_security_check", "free_trial"})
NURTURE_INBOUND_SOURCES = frozenset({"pricing_page", "webinar"})

HIGH_SEVERITY = frozenset({"h", "high"})
MEDIUM_SEVERITY = frozenset({"m", "medium"})
LOW_SEVERITY = frozenset({"l", "low"})

TEAM_SERVER_CAP = 5
EXPANSION_SERVER_THRESHOLD = 6
HIGH_USAGE_SCAN_FLOOR = 600
HIGH_USAGE_WINDOW_DAYS = 7

P1 = "P1"
P2 = "P2"
P3 = "P3"

SLA_HOURS = {P1: 8, P2: 24, P3: 168}

ROUTE_BDR = "bdr"
ROUTE_AE = "ae"
ROUTE_CSM_AE = "csm_ae"
ROUTE_NURTURE = "nurture_log"

DEST_EXPANSION = "expansion_alert"
DEST_ACCOUNT_SAVE = "account_save_alert"
DEST_NET_NEW = "net_new_routing"
DEST_OPEN_OPP = "open_opportunity_routing"
DEST_NURTURE = "nurture_log"

REASON_PERSONAL_EMAIL = "PERSONAL_EMAIL"
REASON_NON_ICP = "NON_ICP"
REASON_NON_BUYER = "NON_BUYER_PERSONA"
REASON_UNMATCHABLE = "UNMATCHABLE_ACCOUNT"
REASON_EXISTING_CUSTOMER_INBOUND = "EXISTING_CUSTOMER_INBOUND"
REASON_NO_USAGE_TRIGGER = "NO_USAGE_TRIGGER"
REASON_PARTNER_HEADER = "PARTNER_NON_FINDING_ROW"
REASON_LOW_SIGNAL = "LOW_SIGNAL"
REASON_ROUTED = "ROUTED"

BDR_OWNERS = ("Maya Chen", "Owen Blake", "Sofia Patel")
ICP_BUYER_TITLES = frozenset(
    {
        "ciso",
        "chief information security officer",
        "vp of security",
        "vp security",
        "vice president of security",
        "head of cloud infrastructure",
    }
)
NON_BUYER_PATTERNS = (
    "helpdesk",
    "help desk",
    "desktop support",
    "it support",
    "office manager",
    "facilities",
    "recruiter",
)
SAAS_INDUSTRIES = frozenset({"saas", "healthcare saas", "hr tech", "developer tools"})
FINTECH_INDUSTRIES = frozenset({"fintech", "payments", "insurance tech"})
ICP_CLOUDS = frozenset({"aws", "gcp", "azure"})
