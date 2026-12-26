"""Build 1 constants: personas, ICP rules, providers, and reason codes."""

PERSONAL_EMAIL_DOMAINS = frozenset(
    {
        "gmail.com",
        "yahoo.com",
        "hotmail.com",
        "outlook.com",
        "icloud.com",
        "proton.me",
        "aol.com",
        "live.com",
        "msn.com",
        "me.com",
        "mail.com",
        "gmx.com",
        "yandex.com",
        "protonmail.com",
    }
)

ROLE_LOCAL_PARTS = frozenset(
    {
        "admin",
        "helpdesk",
        "help",
        "support",
        "it",
        "info",
        "sales",
        "contact",
        "noreply",
        "no-reply",
        "webmaster",
    }
)

ICP_BUYER_TITLES = {
    "ciso": "CISO",
    "chief information security officer": "CISO",
    "vp of security": "VP of Security",
    "vp security": "VP of Security",
    "vice president of security": "VP of Security",
    "head of cloud infrastructure": "Head of Cloud Infrastructure",
}

NON_BUYER_PATTERNS = (
    "helpdesk",
    "help desk",
    "desktop support",
    "it support",
    "office manager",
    "facilities",
    "recruiter",
    "recruiting",
    "intern",
)

SAAS_INDUSTRIES = frozenset({"saas", "healthcare saas", "hr tech", "developer tools"})
FINTECH_INDUSTRIES = frozenset({"fintech", "payments", "insurance tech"})
ICP_CLOUDS = frozenset({"aws", "gcp", "azure"})
ICP_EMPLOYEE_MIN = 200
ICP_EMPLOYEE_MAX = 2000

BDR_OWNERS = ("Maya Chen", "Owen Blake", "Sofia Patel")
WATERFALL_PROVIDERS = ("apollo", "clearbit", "zoominfo")

REASON_PERSONAL_EMAIL = "PERSONAL_EMAIL"
REASON_MISSING_EMAIL = "MISSING_EMAIL"
REASON_INVALID_EMAIL = "INVALID_EMAIL"
REASON_DUPLICATE_CONTACT = "DUPLICATE_CONTACT"
REASON_EXISTING_CUSTOMER = "EXISTING_CUSTOMER"
REASON_LIKELY_BOUNCE = "LIKELY_BOUNCE"
REASON_ROLE_ACCOUNT = "ROLE_ACCOUNT"
REASON_NON_BUYER = "NON_BUYER_PERSONA"
REASON_ICP_TITLE = "ICP_TITLE"
REASON_ICP_EMPLOYEES = "ICP_EMPLOYEES"
REASON_ICP_INDUSTRY = "ICP_INDUSTRY"
REASON_ICP_CLOUD = "ICP_CLOUD"
REASON_OUTBOUND_READY = "OUTBOUND_READY"
