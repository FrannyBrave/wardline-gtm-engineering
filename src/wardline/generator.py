"""Generate Wardline's messy synthetic GTM data pack.

The pack is intentionally dirty. Later pipelines should have to clean it.
"""

from __future__ import annotations

import csv
import json
import random
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from wardline.config import (
    AS_OF_DATE,
    BUYER_TITLES,
    LAST_MONTH_END,
    LAST_MONTH_START,
    N_CUSTOMERS,
    N_DUPLICATE_ACCOUNTS,
    N_HUBSPOT_QUALIFIED_LAST_MONTH,
    N_MISSING_FIELD_ACCOUNTS,
    N_PROSPECTS,
    N_SALESFORCE_DEMOS_LAST_MONTH,
    PERSONAL_EMAIL_DOMAINS,
    PLAN_ACV,
    SEED,
    WRONG_PERSONA_TITLES,
)

INDUSTRIES = (
    "SaaS",
    "Fintech",
    "Healthcare SaaS",
    "Insurance Tech",
    "Payments",
    "HR Tech",
    "Developer Tools",
)
CLOUDS = ("AWS", "GCP", "Azure")
AES = ("Priya Shah", "Jonah Ellis", "Camila Ruiz", "Ben Okonkwo", "Hannah Cho", "Luis Ortega")
BDRS = ("Maya Chen", "Owen Blake", "Sofia Patel")
CSMS = ("Marcus Hale", "Elena Voss", "Riley Nguyen")

# Fixed workbook metadata so regenerated xlsx files hash the same across runs.
XLSX_CREATED = datetime(2026, 12, 22, 0, 0, 0)
XLSX_ZIP_TIME = (2026, 12, 22, 0, 0, 0)
XLSX_CREATOR = "Wardline synthetic generator"
XLSX_W3C_TIME = "2026-12-22T00:00:00Z"
_CORE_MODIFIED_RE = re.compile(
    r"(<dcterms:modified[^>]*>)[^<]+(</dcterms:modified>)"
)

# Canonical duplicate groups. First record is the "primary" Salesforce account.
DUPLICATE_GROUPS = (
    {
        "company_key": "acme-health",
        "primary_name": "Acme Health",
        "primary_domain": "acmehealth.com",
        "alias_name": "Acme Labs",
        "alias_domain": "acme-labs.io",
        "industry": "Healthcare SaaS",
        "is_customer": True,
        "plan": "Growth",
    },
    {
        "company_key": "northstar-pay",
        "primary_name": "Northstar Payments",
        "primary_domain": "northstarpay.com",
        "alias_name": "Northstar Fin",
        "alias_domain": "northstar-fin.io",
        "industry": "Payments",
        "is_customer": True,
        "plan": "Enterprise",
    },
    {
        "company_key": "helio-cloud",
        "primary_name": "Helio Cloud",
        "primary_domain": "heliocloud.com",
        "alias_name": "Helio Systems",
        "alias_domain": "gethelio.io",
        "industry": "SaaS",
        "is_customer": True,
        "plan": "Team",
    },
    {
        "company_key": "brightledger",
        "primary_name": "Brightledger",
        "primary_domain": "brightledger.com",
        "alias_name": "Bright Ledger Inc",
        "alias_domain": "bright-ledger.co",
        "industry": "Fintech",
        "is_customer": True,
        "plan": "Growth",
    },
    {
        "company_key": "riverbank",
        "primary_name": "Riverbank",
        "primary_domain": "riverbank.com",
        "alias_name": "River Bank Financial",
        "alias_domain": "riverbankfinancial.com",
        "industry": "Fintech",
        "is_customer": False,
        "plan": None,
    },
    {
        "company_key": "cobalt",
        "primary_name": "Cobalt",
        "primary_domain": "cobaltsaas.com",
        "alias_name": "Cobalt HQ",
        "alias_domain": "cobalt-hq.io",
        "industry": "SaaS",
        "is_customer": True,
        "plan": "Team",
    },
    {
        "company_key": "pinecrest",
        "primary_name": "Pinecrest Health",
        "primary_domain": "pinecresthealth.com",
        "alias_name": "Pine Crest Labs",
        "alias_domain": "pinecrest-labs.io",
        "industry": "Healthcare SaaS",
        "is_customer": True,
        "plan": "Growth",
    },
    {
        "company_key": "oakline",
        "primary_name": "Oakline",
        "primary_domain": "oakline.com",
        "alias_name": "Oak Line Payments",
        "alias_domain": "oaklinepay.com",
        "industry": "Payments",
        "is_customer": False,
        "plan": None,
    },
    {
        "company_key": "nimbus-hr",
        "primary_name": "Nimbus HR",
        "primary_domain": "nimbushr.com",
        "alias_name": "Nimbus People",
        "alias_domain": "nimbuspeople.io",
        "industry": "HR Tech",
        "is_customer": True,
        "plan": "Team",
    },
    {
        "company_key": "ledgerly",
        "primary_name": "Ledgerly",
        "primary_domain": "ledgerly.com",
        "alias_name": "Ledgerly Finance",
        "alias_domain": "ledgerly-finance.com",
        "industry": "Fintech",
        "is_customer": True,
        "plan": "Enterprise",
    },
    {
        "company_key": "stackwell",
        "primary_name": "Stackwell",
        "primary_domain": "stackwell.dev",
        "alias_name": "Stackwell Cloud",
        "alias_domain": "stackwellcloud.com",
        "industry": "Developer Tools",
        "is_customer": False,
        "plan": None,
    },
    {
        "company_key": "harborpay",
        "primary_name": "HarborPay",
        "primary_domain": "harborpay.com",
        "alias_name": "Harbor Payments Co",
        "alias_domain": "harbor-payments.net",
        "industry": "Payments",
        "is_customer": True,
        "plan": "Growth",
    },
    {
        "company_key": "quillstack",
        "primary_name": "Quillstack",
        "primary_domain": "quillstack.com",
        "alias_name": "Quill Stack Inc",
        "alias_domain": "quill-stack.io",
        "industry": "SaaS",
        "is_customer": True,
        "plan": "Team",
    },
    {
        "company_key": "mintclear",
        "primary_name": "Mintclear",
        "primary_domain": "mintclear.com",
        "alias_name": "Mint Clear Insurance",
        "alias_domain": "mintclear-ins.com",
        "industry": "Insurance Tech",
        "is_customer": False,
        "plan": None,
    },
    {
        "company_key": "vividops",
        "primary_name": "VividOps",
        "primary_domain": "vividops.com",
        "alias_name": "Vivid Operations",
        "alias_domain": "vivid-ops.io",
        "industry": "SaaS",
        "is_customer": True,
        "plan": "Growth",
    },
    {
        "company_key": "truewire",
        "primary_name": "Truewire",
        "primary_domain": "truewire.com",
        "alias_name": "True Wire Security",
        "alias_domain": "truewiresec.com",
        "industry": "Fintech",
        "is_customer": True,
        "plan": "Team",
    },
)

NAME_STEMS = (
    "Aperture", "Bluepeak", "Cinder", "Driftwood", "Elmstreet", "Fairwind",
    "Goldleaf", "Highline", "Ironwood", "Juniper", "Keel", "Lumen",
    "Maple", "Northwind", "Orchard", "Pinnacle", "Quartz", "Redwood",
    "Summit", "Tidepool", "Umbra", "Valley", "Westbridge", "Yellowfin",
    "Zephyr", "Amberly", "Brookside", "Clearwater", "Daybreak", "Evergreen",
    "Foxglove", "Granite", "Horizon", "Ivory", "Jade", "Kestrel",
    "Larkspur", "Meadow", "Nightingale", "Opal", "Parkside", "Quarry",
    "Ridgeway", "Silverline", "Thornfield", "Upland", "Violet", "Willow",
    "Xenon", "Yarrow", "Anchor", "Beacon", "Copper", "Dune",
    "Ember", "Flint", "Grove", "Harborlight", "Inlet", "Keystone",
    "Lighthouse", "Mariner", "Nexus", "Overlook", "Prairie", "Quest",
    "Sable", "Trailhead", "Union", "Vista", "Wharf", "Yield",
    "Alpine", "Bayside", "Crest", "Delta", "Eastgate", "Fieldstone",
    "Glen", "Hillcrest", "Isle", "Jetty", "Knoll", "Lakefront",
    "Millstone", "Narrows", "Oakmont", "Pier", "Riverside", "Stonegate",
    "Terrace", "Upton", "Vale", "Woodland", "Ashford", "Birch",
    "Canyon", "Dover", "Essex", "Fairfax", "Gibson", "Hampton",
    "Ingram", "Kingsley", "Langley", "Monroe", "Newbury", "Osprey",
    "Prescott", "Radcliffe", "Sutton", "Trenton", "Ulster", "Vernon",
    "Waverly", "Yorktown", "Alder", "Bramble", "Cedar", "Dunbar",
    "Ellison", "Fulton", "Garrison", "Hadley", "Iverson", "Jasper",
    "Kendall", "Lockhart", "Merritt", "Nolan", "Osborne", "Pemberly",
    "Quincy", "Rowan", "Sheffield", "Talbot", "Underwood", "Vaughn",
    "Whitaker", "Yorke", "Adler", "Barrett", "Callahan", "Donovan",
    "Ellison", "Farrell", "Gallagher", "Hollis", "Ibarra", "Jensen",
    "Kowalski", "Lennox", "Maddox", "Navarro", "Ortega", "Paredes",
    "Quintero", "Ramos", "Salazar", "Torres", "Ueda", "Valdez",
    "Walsh", "Xu", "Youngblood", "Zimmerman", "Arcadia", "Bellwether",
    "Crosswind", "Dawnstar", "Eastwind", "Foxfire", "Greyhaven", "Hartwell",
    "Ironclad", "Jadeite", "Kindling", "Lowell", "Moonridge", "Northstarx",
    "Oakenshield", "Peregrine", "Quietwater", "Rookery", "Starling", "Twinleaf",
    "Umbrella", "Vanguard", "Windermere", "Yellowstone", "Zenith", "Afterglow",
    "Bricklane", "Cloudmere", "Deepwell", "Eastbrook", "Foxhollow", "Glasswing",
    "Honeywellx", "Inkblot", "Jollyroger", "Kingfisher", "Longbow", "Mistvale",
    "Nightwatch", "Openlane", "Paperkite", "Quickbeam", "Rainier", "Snowline",
    "Thunderbay", "Ultraviolet", "Voltara", "Whitecliff", "Yonder", "Zincworks",
    "Aeroledger", "Bankwell", "Cardinalpay", "Dollarhive", "Equitylane", "Fundora",
    "Gridmint", "Helixpay", "Invoicely", "Jetledger", "Kitebank", "Lendora",
    "Mintpath", "Novapay", "Openledger", "Paynest", "Quickclear", "Riskora",
    "Spendwise", "Trustlyx", "Upliftpay", "Vaultly", "Wiremint", "Yieldly",
    "Apploy", "Buildora", "Cloudnest", "Deployly", "Edgekit", "Flowstack",
    "Gitlane", "Hostwell", "Infrahub", "Jobmesh", "Kubeletx", "Launchpadx",
    "Meshly", "Nodecraft", "Opsfolio", "Pipeloom", "Queuebit", "Runbookx",
    "Shiply", "Tracewell", "Uptimely", "Vectorkit", "Workmesh", "Yardstickx",
)

SUFFIXES = ("", " Labs", " Health", " Pay", " Cloud", " HQ", " Systems", " Financial")
TLDS = (".com", ".io", ".co", ".dev", ".net")

MARCUS_TABS = (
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

MESSY_DATES = (
    "waiting on IT",
    "TBD",
    "10/4",
    "Oct 4?",
    "last Tuesday",
    "ASAP",
    "2026/10/04",
    "4-Oct",
    "",
    "next week maybe",
    "11/18",
    "pending legal",
)

HEALTH_NOTES = (
    "Red",
    "RED - 25 open tickets",
    "Yellow",
    "yelow",
    "Green ",
    "G",
    "at risk??",
    "YELLOW waiting on SSO",
    "green-ish",
    "Red / stalled",
)


@dataclass
class Company:
    company_key: str
    name: str
    domain: str
    industry: str
    cloud_provider: str
    tech_team_size: int
    employees: int
    is_customer: bool
    plan: str | None
    acv: int | None
    renewal_date: date | None
    owner_ae: str
    csm: str | None
    at_risk: bool = False
    expansion_trigger: bool = False
    stripe_upgrade_unsynced: bool = False
    duplicate_of: str | None = None
    alias_name: str | None = None
    alias_domain: str | None = None


@dataclass
class Pack:
    companies: list[Company]
    files: dict[str, Path] = field(default_factory=dict)


def _slug(name: str) -> str:
    return "".join(ch.lower() if ch.isalnum() else "" for ch in name)


def _rand_date(rng: random.Random, start: date, end: date) -> date:
    span = (end - start).days
    return start + timedelta(days=rng.randint(0, max(span, 0)))


def build_companies(rng: random.Random) -> list[Company]:
    companies: list[Company] = []
    used_domains: set[str] = set()
    used_keys: set[str] = set()

    # Seed the named duplicate-group primaries first so later pipelines can find them.
    for group in DUPLICATE_GROUPS:
        used_domains.add(group["primary_domain"])
        used_domains.add(group["alias_domain"])
        used_keys.add(group["company_key"])
        is_customer = group["is_customer"]
        plan = group["plan"]
        acv = PLAN_ACV[plan] if plan else None
        if plan == "Enterprise":
            acv = rng.choice((85000, 90000, 96000, 110000))
        companies.append(
            Company(
                company_key=group["company_key"],
                name=group["primary_name"],
                domain=group["primary_domain"],
                industry=group["industry"],
                cloud_provider=rng.choice(CLOUDS),
                tech_team_size=rng.randint(8, 80),
                employees=rng.randint(220, 1800),
                is_customer=is_customer,
                plan=plan,
                acv=acv,
                renewal_date=_rand_date(rng, date(2026, 12, 28), date(2027, 8, 30)) if is_customer else None,
                owner_ae=rng.choice(AES),
                csm=rng.choice(CSMS) if is_customer else None,
                alias_name=group["alias_name"],
                alias_domain=group["alias_domain"],
            )
        )

    n_seed_customers = sum(1 for c in companies if c.is_customer)
    n_seed_prospects = sum(1 for c in companies if not c.is_customer)
    need_customers = N_CUSTOMERS - n_seed_customers
    need_prospects = N_PROSPECTS - n_seed_prospects

    stem_iter = iter(NAME_STEMS)
    def next_company(is_customer: bool, plan: str | None) -> Company:
        while True:
            try:
                stem = next(stem_iter)
            except StopIteration as exc:
                raise RuntimeError("Ran out of company name stems") from exc
            suffix = rng.choice(SUFFIXES)
            name = f"{stem}{suffix}".strip()
            domain = f"{_slug(stem)}{rng.choice(TLDS)}"
            key = _slug(stem)
            if domain in used_domains or key in used_keys:
                continue
            used_domains.add(domain)
            used_keys.add(key)
            industry = rng.choice(INDUSTRIES)
            acv = None
            renewal = None
            csm = None
            if is_customer and plan:
                acv = PLAN_ACV[plan]
                if plan == "Enterprise":
                    acv = rng.choice((85000, 88000, 92000, 105000, 120000))
                renewal = _rand_date(rng, date(2026, 12, 28), date(2027, 9, 15))
                csm = rng.choice(CSMS)
            return Company(
                company_key=key,
                name=name,
                domain=domain,
                industry=industry,
                cloud_provider=rng.choice(CLOUDS),
                tech_team_size=rng.randint(6, 90),
                employees=rng.randint(200, 2000),
                is_customer=is_customer,
                plan=plan,
                acv=acv,
                renewal_date=renewal,
                owner_ae=rng.choice(AES),
                csm=csm,
            )

    # Remaining plan mix so 160 customers land near $42k ACV.
    # Seed customers already consume some plan slots.
    current_plans = [c.plan for c in companies if c.is_customer]
    target = {"Team": 55, "Growth": 75, "Enterprise": 30}
    remaining_plans: list[str] = []
    for plan, count in target.items():
        remaining_plans.extend([plan] * (count - current_plans.count(plan)))
    rng.shuffle(remaining_plans)
    if len(remaining_plans) != need_customers:
        # Fall back if seed mix drifted.
        remaining_plans = (["Team"] * 20 + ["Growth"] * 30 + ["Enterprise"] * 10)[:need_customers]
        while len(remaining_plans) < need_customers:
            remaining_plans.append("Growth")

    for plan in remaining_plans:
        companies.append(next_company(True, plan))
    for _ in range(need_prospects):
        companies.append(next_company(False, None))

    customers = [c for c in companies if c.is_customer]
    # At-risk: scans drop two months before renewal. Force renewal ~70 days out.
    at_risk = customers[:8]
    for company in at_risk:
        company.at_risk = True
        # Renewal is imminent so the scan drop two months earlier lands inside the usage window.
        company.renewal_date = AS_OF_DATE + timedelta(days=21)

    # Team expansion: connecting a 6th cloud server.
    team_customers = [c for c in customers if c.plan == "Team" and not c.at_risk]
    for company in team_customers[:3]:
        company.expansion_trigger = True

    # Stripe self-serve upgrades that never landed in Salesforce.
    stripe_candidates = [c for c in customers if c.plan in ("Team", "Growth") and not c.at_risk]
    for company in stripe_candidates[:32]:
        company.stripe_upgrade_unsynced = True

    return companies


def build_salesforce_accounts(companies: list[Company], rng: random.Random) -> pd.DataFrame:
    rows = []
    account_seq = 1

    def add_account(company: Company, name: str, domain: str, duplicate: bool) -> None:
        nonlocal account_seq
        account_type = "Customer" if company.is_customer else "Prospect"
        status = "Customer" if company.is_customer else rng.choice(("Prospect", "Working", "Qualified"))
        rows.append(
            {
                "account_id": f"001WL{account_seq:05d}",
                "company_key": company.company_key,
                "account_name": name,
                "domain": domain,
                "website": f"https://{domain}",
                "industry": company.industry,
                "cloud_provider": company.cloud_provider,
                "tech_team_size": company.tech_team_size,
                "employee_count": company.employees,
                "account_type": account_type,
                "account_status": status,
                "plan_tier": company.plan or "",
                "contract_value": company.acv or "",
                "renewal_date": company.renewal_date.isoformat() if company.renewal_date else "",
                "owner_ae": company.owner_ae,
                "csm": company.csm or "",
                "is_duplicate_record": duplicate,
                "duplicate_of_domain": company.domain if duplicate else "",
                "last_modified": _rand_date(rng, date(2026, 8, 1), AS_OF_DATE).isoformat(),
                "last_modified_by": rng.choice(("salesforce_user", "hubspot_sync")),
            }
        )
        account_seq += 1

    for company in companies:
        add_account(company, company.name, company.domain, False)
        if company.alias_domain:
            add_account(company, company.alias_name or company.name, company.alias_domain, True)

    df = pd.DataFrame(rows)
    if len(df) != N_CUSTOMERS + N_PROSPECTS + N_DUPLICATE_ACCOUNTS:
        raise RuntimeError(f"Unexpected Salesforce account count: {len(df)}")

    # Blank cloud / tech team size / industry on exactly one third of accounts.
    missing_idx = list(range(len(df)))
    rng.shuffle(missing_idx)
    fields = ("cloud_provider", "tech_team_size", "industry")
    for i, idx in enumerate(missing_idx[:N_MISSING_FIELD_ACCOUNTS]):
        field = fields[i % 3]
        df.at[idx, field] = "" if field != "tech_team_size" else pd.NA
        # Some accounts miss two fields so the hole is messier.
        if i % 5 == 0:
            extra = fields[(i + 1) % 3]
            df.at[idx, extra] = "" if extra != "tech_team_size" else pd.NA

    df["tech_team_size"] = df["tech_team_size"].astype("Int64")
    return df


def build_salesforce_opportunities(companies: list[Company], rng: random.Random) -> pd.DataFrame:
    rows = []
    prospects = [c for c in companies if not c.is_customer]
    # Exactly 65 demo opportunities last month.
    demo_companies = (prospects * 3)[:N_SALESFORCE_DEMOS_LAST_MONTH]
    for i, company in enumerate(demo_companies, start=1):
        demo_day = _rand_date(rng, LAST_MONTH_START, LAST_MONTH_END)
        rows.append(
            {
                "opportunity_id": f"006WL{i:05d}",
                "company_key": company.company_key,
                "account_name": company.name,
                "domain": company.domain,
                "stage": rng.choice(("Demo Scheduled", "Demo Completed", "Demo Held")),
                "amount": rng.choice((18000, 42000, 85000)),
                "demo_date": demo_day.isoformat(),
                "close_date": (demo_day + timedelta(days=rng.randint(20, 70))).isoformat(),
                "owner_ae": company.owner_ae,
                "lead_source": rng.choice(("Outbound", "Inbound", "Partner", "Event")),
                "created_date": (demo_day - timedelta(days=rng.randint(3, 18))).isoformat(),
            }
        )

    # Other pipeline stages so the demo count is a real slice, not the whole file.
    extra_id = N_SALESFORCE_DEMOS_LAST_MONTH + 1
    for company in prospects[20:55]:
        created = _rand_date(rng, date(2026, 9, 1), AS_OF_DATE)
        rows.append(
            {
                "opportunity_id": f"006WL{extra_id:05d}",
                "company_key": company.company_key,
                "account_name": company.name,
                "domain": company.domain,
                "stage": rng.choice(("Qualification", "Proposal", "Negotiation", "Closed Lost")),
                "amount": rng.choice((18000, 42000, 85000)),
                "demo_date": "",
                "close_date": (created + timedelta(days=45)).isoformat(),
                "owner_ae": company.owner_ae,
                "lead_source": rng.choice(("Outbound", "Inbound")),
                "created_date": created.isoformat(),
            }
        )
        extra_id += 1
    return pd.DataFrame(rows)


def _contact_email(first: str, last: str, domain: str) -> str:
    return f"{first.lower()}.{last.lower()}@{domain}"


FIRST_NAMES = (
    "Alex", "Jordan", "Sam", "Taylor", "Morgan", "Casey", "Riley", "Avery",
    "Quinn", "Jamie", "Cameron", "Drew", "Reese", "Parker", "Hayden", "Skyler",
    "Nina", "Omar", "Leah", "Mateo", "Priya", "Jonah", "Aisha", "Diego",
)
LAST_NAMES = (
    "Nguyen", "Patel", "Garcia", "Kim", "Brooks", "Singh", "Murphy", "Khan",
    "Rossi", "Andersen", "Silva", "Novak", "Berg", "Costa", "Ibrahim", "Walsh",
)


def _person(rng: random.Random) -> tuple[str, str]:
    return rng.choice(FIRST_NAMES), rng.choice(LAST_NAMES)


def build_apollo_exports(companies: list[Company], rng: random.Random) -> dict[str, pd.DataFrame]:
    """Three BDR Apollo CSVs. ~25% personal emails or blank titles."""
    customers = [c for c in companies if c.is_customer]
    prospects = [c for c in companies if not c.is_customer]
    files: dict[str, list[dict]] = {bdr: [] for bdr in BDRS}

    def make_row(company: Company, title: str, email: str, first: str, last: str, bdr: str) -> dict:
        return {
            "First Name": first,
            "Last Name": last,
            "Title": title,
            "Email": email,
            "Company": company.name if rng.random() > 0.15 else (company.alias_name or company.name),
            "Website": company.domain if rng.random() > 0.2 else (company.alias_domain or company.domain),
            "Employees": company.employees,
            "Industry": company.industry if rng.random() > 0.1 else "",
            "Person Linkedin Url": f"https://linkedin.com/in/{first.lower()}-{last.lower()}-{rng.randint(10,99)}",
            "List Name": f"{bdr.split()[0]} Monday pull",
            "Exported By": bdr,
        }

    # 120 rows per BDR = 360 total. 90 dirty rows = 25%.
    dirty_budget = {bdr: 30 for bdr in BDRS}
    customer_mix = customers[:12]

    for bdr in BDRS:
        pool = prospects[:]
        rng.shuffle(pool)
        for i in range(120):
            first, last = _person(rng)
            dirty = dirty_budget[bdr] > 0 and (i < 30)
            if dirty:
                dirty_budget[bdr] -= 1
                company = rng.choice(pool)
                if i % 2 == 0:
                    email = f"{first.lower()}{rng.randint(10,99)}@{rng.choice(PERSONAL_EMAIL_DOMAINS)}"
                    title = rng.choice(BUYER_TITLES + WRONG_PERSONA_TITLES)
                else:
                    email = _contact_email(first, last, company.domain)
                    title = ""
            elif i % 7 == 0:
                company = rng.choice(pool)
                title = rng.choice(WRONG_PERSONA_TITLES)
                email = _contact_email(first, last, company.domain)
            elif i % 11 == 0:
                company = rng.choice(customer_mix)
                title = rng.choice(BUYER_TITLES)
                email = _contact_email(first, last, company.domain)
            else:
                company = pool[i % len(pool)]
                title = rng.choice(BUYER_TITLES)
                email = _contact_email(first, last, company.domain)
            files[bdr].append(make_row(company, title, email, first, last, bdr))

    return {f"apollo_export_{bdr.split()[0].lower()}.csv": pd.DataFrame(rows) for bdr, rows in files.items()}


def build_inbound_signups(companies: list[Company], rng: random.Random) -> pd.DataFrame:
    customers = [c for c in companies if c.is_customer]
    prospects = [c for c in companies if not c.is_customer]
    rows = []
    # 160 inbound rows, 40 dirty = 25%.
    for i in range(160):
        first, last = _person(rng)
        dirty = i < 40
        if i >= 150:
            company = customers[i - 150]
        else:
            company = prospects[i % len(prospects)]
        if dirty:
            if i % 2 == 0:
                email = f"{first.lower()}.{last.lower()}@{rng.choice(PERSONAL_EMAIL_DOMAINS)}"
                title = rng.choice(BUYER_TITLES + WRONG_PERSONA_TITLES + ("Security Engineer",))
            else:
                email = _contact_email(first, last, company.domain)
                title = ""
        elif i % 6 == 0:
            title = rng.choice(WRONG_PERSONA_TITLES)
            email = _contact_email(first, last, company.domain)
        elif i % 5 == 0:
            title = "Security Engineer"
            email = _contact_email(first, last, company.domain)
        else:
            title = rng.choice(BUYER_TITLES)
            email = _contact_email(first, last, company.domain)
        created = _rand_date(rng, date(2026, 10, 1), AS_OF_DATE)
        rows.append(
            {
                "signup_id": f"INB-{i+1:04d}",
                "created_at": f"{created.isoformat()} {rng.randint(8,18):02d}:{rng.randint(0,59):02d}:00",
                "source": rng.choice(("free_cloud_security_check", "free_trial", "pricing_page", "webinar")),
                "first_name": first,
                "last_name": last,
                "email": email,
                "job_title": title,
                "company_name": company.alias_name if company.alias_name and rng.random() < 0.2 else company.name,
                "company_domain": company.alias_domain if company.alias_domain and rng.random() < 0.2 else company.domain,
                "employee_count": company.employees,
                "notes": rng.choice(("", "ran check on 12 servers", "asked about SOC2", "trial started")),
            }
        )
    return pd.DataFrame(rows)


def build_hubspot(companies: list[Company], rng: random.Random) -> dict[str, pd.DataFrame]:
    company_rows = []
    contact_rows = []
    deal_rows = []

    hs_status_for_customer = ("customer", "opportunity", "SQL")
    hs_status_for_prospect = ("lead", "MQL", "SQL", "opportunity")

    for i, company in enumerate(companies, start=1):
        # HubSpot and Salesforce keep overwriting statuses.
        if company.is_customer:
            hs_status = rng.choice(hs_status_for_customer)
            if i % 4 == 0:
                hs_status = "SQL"  # still a lead in HubSpot after close
        else:
            hs_status = rng.choice(hs_status_for_prospect)
            if i % 5 == 0:
                hs_status = "customer"  # Marketing marked customer too early
        company_rows.append(
            {
                "hs_company_id": f"HSCO-{i:05d}",
                "company_key": company.company_key,
                "name": company.alias_name if company.alias_name and i % 6 == 0 else company.name,
                "domain": company.alias_domain if company.alias_domain and i % 6 == 0 else company.domain,
                "lifecycle_stage": hs_status,
                "industry": company.industry if rng.random() > 0.2 else "",
                "owner": rng.choice(BDRS),
                "last_modified": _rand_date(rng, date(2026, 9, 1), AS_OF_DATE).isoformat(),
                "last_modified_by": rng.choice(("hubspot_user", "salesforce_sync")),
            }
        )

    # 340 qualified leads last month, plus other contacts.
    contact_id = 1
    prospects = [c for c in companies if not c.is_customer]
    customers = [c for c in companies if c.is_customer]
    for i in range(N_HUBSPOT_QUALIFIED_LAST_MONTH):
        company = prospects[i % len(prospects)]
        first, last = _person(rng)
        created = _rand_date(rng, LAST_MONTH_START, LAST_MONTH_END)
        contact_rows.append(
            {
                "hs_contact_id": f"HSC-{contact_id:05d}",
                "company_key": company.company_key,
                "email": _contact_email(first, last, company.domain),
                "first_name": first,
                "last_name": last,
                "job_title": rng.choice(BUYER_TITLES + WRONG_PERSONA_TITLES + ("",)),
                "lead_status": "Qualified",
                "lifecycle_stage": "SQL",
                "created_date": created.isoformat(),
                "original_source": rng.choice(("Paid Search", "Organic", "Apollo", "Webinar", "Direct")),
            }
        )
        contact_id += 1

    for i in range(80):
        company = (prospects + customers)[i % (len(prospects) + len(customers))]
        first, last = _person(rng)
        created = _rand_date(rng, date(2026, 8, 1), AS_OF_DATE)
        contact_rows.append(
            {
                "hs_contact_id": f"HSC-{contact_id:05d}",
                "company_key": company.company_key,
                "email": _contact_email(first, last, company.domain),
                "first_name": first,
                "last_name": last,
                "job_title": rng.choice(BUYER_TITLES + ("",)),
                "lead_status": rng.choice(("New", "Open", "In Progress", "Unqualified")),
                "lifecycle_stage": rng.choice(("lead", "MQL", "customer")),
                "created_date": created.isoformat(),
                "original_source": rng.choice(("Paid Search", "Organic", "Referral")),
            }
        )
        contact_id += 1

    for i, company in enumerate(prospects[:40], start=1):
        deal_rows.append(
            {
                "hs_deal_id": f"HSD-{i:05d}",
                "company_key": company.company_key,
                "deal_name": f"{company.name} - Wardline",
                "deal_stage": rng.choice(("qualifiedtobuy", "presentationscheduled", "decisionmakerboughtin", "closedlost")),
                "amount": rng.choice((18000, 42000, 85000)),
                "close_date": _rand_date(rng, date(2026, 12, 1), date(2027, 3, 1)).isoformat(),
            }
        )

    return {
        "hubspot_companies.csv": pd.DataFrame(company_rows),
        "hubspot_contacts.csv": pd.DataFrame(contact_rows),
        "hubspot_deals.csv": pd.DataFrame(deal_rows),
    }


def build_crm_sync_conflicts(sf_accounts: pd.DataFrame, hs_companies: pd.DataFrame) -> pd.DataFrame:
    merged = sf_accounts.merge(
        hs_companies,
        on="company_key",
        how="inner",
        suffixes=("_sf", "_hs"),
    )
    # Keep primary SF rows only.
    merged = merged[merged["is_duplicate_record"] == False]  # noqa: E712
    rows = []
    for rec in merged.itertuples(index=False):
        sf_status = rec.account_status
        hs_status = rec.lifecycle_stage
        mapped_hs = {
            "customer": "Customer",
            "opportunity": "Opportunity",
            "SQL": "Qualified",
            "MQL": "Working",
            "lead": "Prospect",
        }.get(hs_status, hs_status)
        if mapped_hs != sf_status:
            rows.append(
                {
                    "company_key": rec.company_key,
                    "salesforce_account_id": rec.account_id,
                    "hubspot_company_id": rec.hs_company_id,
                    "salesforce_status": sf_status,
                    "hubspot_status": hs_status,
                    "salesforce_last_modified": rec.last_modified_sf,
                    "hubspot_last_modified": rec.last_modified_hs,
                    "salesforce_last_modified_by": rec.last_modified_by_sf,
                    "hubspot_last_modified_by": rec.last_modified_by_hs,
                    "conflict": "status_mismatch_after_sync_overwrite",
                }
            )
    return pd.DataFrame(rows)


def build_stripe(companies: list[Company], rng: random.Random) -> dict[str, pd.DataFrame]:
    customers_out = []
    subs_out = []
    invoices_out = []
    cid = 1
    for company in companies:
        if not company.is_customer:
            continue
        # Enterprise annual deals are invoiced manually outside Stripe.
        if company.plan == "Enterprise":
            continue
        # Most Growth annual deals are also outside Stripe; a slice started on Team and upgraded.
        in_stripe = company.plan == "Team" or company.stripe_upgrade_unsynced
        if company.plan == "Growth" and not company.stripe_upgrade_unsynced:
            in_stripe = False
        if not in_stripe:
            continue

        stripe_plan = company.plan
        stripe_acv = company.acv
        if company.stripe_upgrade_unsynced:
            # Self-serve upgrade in Stripe; Salesforce still shows the old plan.
            stripe_plan = "Growth" if company.plan == "Team" else "Enterprise"
            stripe_acv = PLAN_ACV.get(stripe_plan, 85000)
            if stripe_plan == "Enterprise":
                stripe_acv = 85000

        stripe_id = f"cus_WL{cid:05d}"
        customers_out.append(
            {
                "stripe_customer_id": stripe_id,
                "company_key": company.company_key,
                "email": f"billing@{company.domain}",
                "name": company.name,
                "domain": company.domain,
            }
        )
        monthly = int(round((stripe_acv or 0) / 12))
        subs_out.append(
            {
                "subscription_id": f"sub_WL{cid:05d}",
                "stripe_customer_id": stripe_id,
                "company_key": company.company_key,
                "plan_tier": stripe_plan,
                "status": "active",
                "interval": "month" if stripe_plan == "Team" else "year",
                "amount_cents": monthly * 100 if stripe_plan == "Team" else (stripe_acv or 0) * 100,
                "annual_contract_value": stripe_acv,
                "current_period_end": (AS_OF_DATE + timedelta(days=rng.randint(5, 28))).isoformat(),
            }
        )
        invoices_out.append(
            {
                "invoice_id": f"in_WL{cid:05d}",
                "stripe_customer_id": stripe_id,
                "company_key": company.company_key,
                "amount_paid_cents": monthly * 100 if stripe_plan == "Team" else (stripe_acv or 0) * 100,
                "status": "paid",
                "invoice_date": _rand_date(rng, date(2026, 11, 1), AS_OF_DATE).isoformat(),
            }
        )
        cid += 1

    return {
        "stripe_customers.csv": pd.DataFrame(customers_out),
        "stripe_subscriptions.csv": pd.DataFrame(subs_out),
        "stripe_invoices.csv": pd.DataFrame(invoices_out),
    }


def build_salesforce_billing_snapshot(companies: list[Company]) -> pd.DataFrame:
    """Salesforce still shows pre-upgrade Team/Growth values for unsynced Stripe changes."""
    rows = []
    for company in companies:
        if not company.is_customer:
            continue
        sf_plan = company.plan
        sf_acv = company.acv
        # Unsynced upgrades: Salesforce lags Stripe.
        rows.append(
            {
                "company_key": company.company_key,
                "account_name": company.name,
                "domain": company.domain,
                "sf_plan_tier": sf_plan,
                "sf_contract_value": sf_acv,
                "billing_source": "stripe" if company.plan == "Team" else "manual_invoice",
            }
        )
    return pd.DataFrame(rows)


def build_snowflake_usage(companies: list[Company], rng: random.Random) -> pd.DataFrame:
    rows = []
    start = AS_OF_DATE - timedelta(days=119)
    customers = [c for c in companies if c.is_customer]
    for company in customers:
        if company.plan == "Team":
            base_servers = 5 if company.expansion_trigger else rng.randint(2, 5)
        elif company.plan == "Growth":
            base_servers = rng.randint(6, 18)
        else:
            base_servers = rng.randint(12, 40)
        base_scans = base_servers * rng.randint(18, 28)
        drop_start = None
        if company.at_risk and company.renewal_date:
            drop_start = company.renewal_date - timedelta(days=60)

        day = start
        servers = base_servers
        while day <= AS_OF_DATE:
            scans = base_scans + rng.randint(-3, 3)
            connected = servers
            if company.expansion_trigger and day >= AS_OF_DATE - timedelta(days=6):
                connected = 6
            if drop_start and day >= drop_start:
                scans = max(1, int(round(base_scans * 0.5)) + rng.randint(-1, 1))
                connected = max(1, base_servers // 2)
            rows.append(
                {
                    "usage_date": day.isoformat(),
                    "company_key": company.company_key,
                    "account_name": company.name,
                    "domain": company.domain,
                    "plan_tier": company.plan,
                    "connected_servers": connected,
                    "daily_scans": scans,
                    "slack_alerts": rng.randint(0, 6),
                    "jira_alerts": rng.randint(0, 3),
                    "renewal_date": company.renewal_date.isoformat() if company.renewal_date else "",
                }
            )
            day += timedelta(days=1)
    return pd.DataFrame(rows)


def build_zendesk(companies: list[Company], rng: random.Random) -> pd.DataFrame:
    rows = []
    ticket_id = 10001
    customers = [c for c in companies if c.is_customer]
    for company in customers:
        n_setup = 24 if company.at_risk else rng.randint(0, 3)
        n_support = rng.randint(0, 4)
        for i in range(n_setup):
            created = _rand_date(rng, date(2026, 10, 15), AS_OF_DATE)
            status = "open" if company.at_risk or i == 0 else rng.choice(("open", "pending", "solved"))
            if company.at_risk:
                status = "open" if i < 22 else rng.choice(("open", "pending"))
            rows.append(
                {
                    "ticket_id": ticket_id,
                    "company_key": company.company_key,
                    "account_name": company.name,
                    "domain": company.domain,
                    "ticket_type": "setup",
                    "status": status,
                    "priority": "high" if company.at_risk else rng.choice(("low", "normal", "high")),
                    "subject": rng.choice(
                        (
                            "Need AWS IAM role for scanner",
                            "GCP project connection failing",
                            "Azure subscription not listing VMs",
                            "SSO setup blocked",
                            "Jira integration waiting on admin",
                        )
                    ),
                    "created_at": created.isoformat(),
                    "requester_email": f"it@{company.domain}",
                }
            )
            ticket_id += 1
        for _ in range(n_support):
            created = _rand_date(rng, date(2026, 9, 1), AS_OF_DATE)
            rows.append(
                {
                    "ticket_id": ticket_id,
                    "company_key": company.company_key,
                    "account_name": company.name,
                    "domain": company.domain,
                    "ticket_type": "support",
                    "status": rng.choice(("open", "pending", "solved", "closed")),
                    "priority": rng.choice(("low", "normal", "high")),
                    "subject": rng.choice(
                        (
                            "False positive on public snapshot",
                            "Slack alert not firing",
                            "Need export of last scan",
                            "Question about coverage",
                        )
                    ),
                    "created_at": created.isoformat(),
                    "requester_email": f"secops@{company.domain}",
                }
            )
            ticket_id += 1
    return pd.DataFrame(rows)


def save_reproducible_workbook(wb: Workbook, path: Path) -> None:
    """Write an xlsx with fixed document properties and zip timestamps."""
    wb.properties.creator = XLSX_CREATOR
    wb.properties.lastModifiedBy = XLSX_CREATOR
    wb.properties.created = XLSX_CREATED
    wb.properties.modified = XLSX_CREATED

    buffer = BytesIO()
    wb.save(buffer)
    buffer.seek(0)

    with ZipFile(buffer, "r") as source, ZipFile(path, "w") as dest:
        for info in source.infolist():
            payload = source.read(info.filename)
            # openpyxl stamps dcterms:modified with the save clock, even when
            # workbook properties were set beforehand.
            if info.filename == "docProps/core.xml":
                text = payload.decode("utf-8")
                payload = _CORE_MODIFIED_RE.sub(
                    rf"\g<1>{XLSX_W3C_TIME}\g<2>",
                    text,
                ).encode("utf-8")
            stamped = ZipInfo(filename=info.filename, date_time=XLSX_ZIP_TIME)
            stamped.compress_type = ZIP_DEFLATED
            stamped.external_attr = info.external_attr
            dest.writestr(stamped, payload)


def write_marcus_tracker(companies: list[Company], raw_dir: Path, rng: random.Random) -> tuple[Path, Path]:
    customers = [c for c in companies if c.is_customer]
    wb = Workbook()
    # Drop the default sheet after creating named tabs.
    default = wb.active
    wb.remove(default)

    header_variants = {
        "Overview": ["Customer", "Plan", "CSM", "Health", "Go Live", "Notes"],
        "Active Onboarding": ["Account Name", "domain", "Kickoff", "Target Go-Live", "Status", "Health", "Owner"],
        "Team Plan": ["company", "Website", "servers connected", "health", "next step"],
        "Growth Plan": ["Customer Name", "Domain", "Onboarding Stage", "Health Score", "Blocker"],
        "Enterprise": ["ACCOUNT", "DOMAIN", "Exec Sponsor", "Security Review", "Health", "Notes"],
        "Waiting on Customer": ["Account", "What's blocked", "Since", "CSM", "Health"],
        "Waiting on IT": ["account name", "IT contact", "waiting since", "ticket #", "health"],
        "Jira Blockers": ["Customer", "Jira ID", "Opened", "Owner", "Health", "Comment"],
        "Go-Live": ["Customer", "Go Live Date", "Scan coverage", "Health", "CSM notes"],
        "At Risk": ["Customer", "Renewal", "Health", "Why", "Last touch"],
        "Renewals": ["Account", "Renewal Date", "Plan", "ACV", "Health", "AE"],
        "CSM Assignments": ["CSM", "Account", "Plan", "Health"],
        "Notes Dump": ["date", "account", "note"],
        "Archive": ["Customer", "Closed onboarding", "Health at close", "Notes"],
    }

    fills = {
        "Red": PatternFill("solid", fgColor="F4CCCC"),
        "Yellow": PatternFill("solid", fgColor="FFF2CC"),
        "Green": PatternFill("solid", fgColor="D9EAD3"),
    }

    csv_rows = []
    csv_headers = ["Account Name", "domain", "Kickoff", "Target Go-Live", "Status", "Health", "Owner", "Notes"]

    for tab in MARCUS_TABS:
        ws = wb.create_sheet(tab)
        headers = header_variants[tab]
        # Title row like a merged Google Sheet header.
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(headers))
        ws.cell(1, 1, f"Marcus Implementation Tracker — {tab} (exported, do not edit)")
        ws.cell(1, 1).font = Font(bold=True, size=14)
        ws.cell(2, 1, "Last updated: sometime last week??")
        for col, header in enumerate(headers, start=1):
            cell = ws.cell(3, col, header)
            cell.font = Font(bold=True)
            cell.alignment = Alignment(wrap_text=True)

        sample = customers[:18] if tab != "CSM Assignments" else customers[:12]
        row_num = 4
        for i, company in enumerate(sample):
            # Merged-style blank rows between records.
            if i % 4 == 0:
                row_num += 1
            health = rng.choice(HEALTH_NOTES)
            messy_date = rng.choice(MESSY_DATES)
            values_by_tab = {
                "Overview": [company.name, company.plan, company.csm, health, messy_date, rng.choice(HEALTH_NOTES)],
                "Active Onboarding": [
                    company.name,
                    company.domain,
                    messy_date,
                    rng.choice(MESSY_DATES),
                    rng.choice(("waiting on IT", "in progress", "blocked", "TBD")),
                    health,
                    company.csm,
                ],
                "Team Plan": [company.name, company.domain, rng.choice((3, 4, 5, 6, "")), health, rng.choice(MESSY_DATES)],
                "Growth Plan": [company.name, company.domain, rng.choice(("SSO", "scans", "Jira", "")), health, rng.choice(("waiting on IT", "TBD", "none?"))],
                "Enterprise": [company.name, company.domain, rng.choice(("CISO", "VP Eng", "")), rng.choice(MESSY_DATES), health, "manual invoice"],
                "Waiting on Customer": [company.name, rng.choice(("server access", "SSO metadata", "legal")), messy_date, company.csm, health],
                "Waiting on IT": [company.name, f"it@{company.domain}", messy_date, rng.choice(("ZD-??", "10442", "")), health],
                "Jira Blockers": [company.name, rng.choice(("SEC-184", "SEC-201", "n/a")), messy_date, company.csm, health, "still open"],
                "Go-Live": [company.name, messy_date, rng.choice(("40%", "half?", "all prod", "")), health, rng.choice(HEALTH_NOTES)],
                "At Risk": [company.name, company.renewal_date.isoformat() if company.renewal_date else "TBD", health, "scans dropped / tickets piled up", messy_date],
                "Renewals": [company.name, messy_date, company.plan, company.acv, health, company.owner_ae],
                "CSM Assignments": [company.csm, company.name, company.plan, health],
                "Notes Dump": [messy_date, company.name, rng.choice(("called, no answer", "champion left", "waiting on IT", "green?"))],
                "Archive": [company.name, messy_date, health, "moved from onboarding"],
            }
            values = values_by_tab[tab]
            for col, value in enumerate(values, start=1):
                cell = ws.cell(row_num, col, value)
                if isinstance(value, str) and value.strip().lower().startswith(("red", "yel", "green", "g")):
                    key = "Red" if "red" in value.lower() else "Yellow" if "yel" in value.lower() else "Green"
                    cell.fill = fills[key]
            if tab == "Active Onboarding":
                csv_rows.append(
                    {
                        "Account Name": company.name,
                        "domain": company.domain,
                        "Kickoff": values[2],
                        "Target Go-Live": values[3],
                        "Status": values[4],
                        "Health": health,
                        "Owner": company.csm,
                        "Notes": rng.choice(("waiting on IT", "TBD", "see sheet", "")),
                    }
                )
                if i % 4 == 0:
                    csv_rows.append({h: "" for h in csv_headers})
            row_num += 1

        for col in range(1, len(headers) + 1):
            ws.column_dimensions[get_column_letter(col)].width = 22

    xlsx_path = raw_dir / "marcus_implementation_tracker.xlsx"
    csv_path = raw_dir / "marcus_implementation_tracker.csv"
    save_reproducible_workbook(wb, xlsx_path)

    # Messy CSV export: extra title rows, inconsistent header casing, blank rows.
    with csv_path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Marcus Implementation Tracker", "", "", "", "", "", "", ""])
        writer.writerow(["exported from Google Sheets", "tab=Active Onboarding"])
        writer.writerow([])
        writer.writerow(csv_headers)
        for row in csv_rows:
            writer.writerow([row.get(h, "") for h in csv_headers])
    return xlsx_path, csv_path


def write_partner_risk_csv(companies: list[Company], raw_dir: Path, rng: random.Random) -> Path:
    path = raw_dir / "partner_risk_weekly_2026-12-21.csv"
    sample = companies[:40]
    with path.open("w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["Wardline partner weekly findings", "week of 12/21/26", "", "CONFIDENTIAL"])
        writer.writerow([])
        writer.writerow(
            [
                "Company Name",
                "Domain??",
                "Risk",
                "Severity (H/M/L)",
                "Found On",
                "Cloud",
                "Notes",
                "",
                "asset",
            ]
        )
        findings = (
            "Public S3 bucket with snapshot exports",
            "Security group open to 0.0.0.0/0 on 22",
            "Unencrypted disk on prod VM",
            "Stale admin key older than 180 days",
            "Kubernetes dashboard exposed",
            "IMDSv1 still enabled",
        )
        for i, company in enumerate(sample):
            name = company.alias_name if company.alias_name and i % 5 == 0 else company.name
            domain = "" if i % 7 == 0 else (company.alias_domain if company.alias_domain and i % 5 == 0 else company.domain)
            writer.writerow(
                [
                    name,
                    domain,
                    rng.choice(findings),
                    rng.choice(("H", "High", "M", "medium", "L", "LOW", "")),
                    rng.choice(("12/21/26", "2026-12-21", "Dec 21", "yesterday", "21/12/2026")),
                    rng.choice(("AWS", "aws", "GCP", "Azure", "azure", "")),
                    rng.choice(("emailed to secops", "new this week", "still open from last week", "")),
                    "",
                    rng.choice(("i-0abc", "vm-prod-1", "bucket-logs", "")),
                ]
            )
            if i % 9 == 0:
                writer.writerow([])
    return path


def generate_pack(raw_dir: Path, seed: int = SEED) -> dict[str, int]:
    rng = random.Random(seed)
    raw_dir.mkdir(parents=True, exist_ok=True)
    from wardline.generate_daily import reset_daily_artifacts

    reset_daily_artifacts(raw_dir)
    companies = build_companies(rng)

    sf_accounts = build_salesforce_accounts(companies, rng)
    sf_opps = build_salesforce_opportunities(companies, rng)
    sf_billing = build_salesforce_billing_snapshot(companies)
    apollo = build_apollo_exports(companies, rng)
    inbound = build_inbound_signups(companies, rng)
    hubspot = build_hubspot(companies, rng)
    conflicts = build_crm_sync_conflicts(sf_accounts, hubspot["hubspot_companies.csv"])
    stripe = build_stripe(companies, rng)
    usage = build_snowflake_usage(companies, rng)
    zendesk = build_zendesk(companies, rng)

    written: dict[str, int] = {}

    def write_csv(name: str, df: pd.DataFrame) -> None:
        path = raw_dir / name
        df.to_csv(path, index=False)
        written[name] = len(df)

    write_csv("salesforce_accounts.csv", sf_accounts)
    write_csv("salesforce_opportunities.csv", sf_opps)
    write_csv("salesforce_billing.csv", sf_billing)
    write_csv("inbound_signups.csv", inbound)
    write_csv("crm_sync_conflicts.csv", conflicts)
    write_csv("snowflake_usage_daily.csv", usage)
    write_csv("zendesk_tickets.csv", zendesk)
    for name, df in apollo.items():
        write_csv(name, df)
    for name, df in hubspot.items():
        write_csv(name, df)
    for name, df in stripe.items():
        write_csv(name, df)

    xlsx_path, csv_path = write_marcus_tracker(companies, raw_dir, rng)
    written[xlsx_path.name] = 14  # tabs
    written[csv_path.name] = sum(1 for _ in csv_path.open()) - 4  # minus title/header junk, approx
    partner_path = write_partner_risk_csv(companies, raw_dir, rng)
    written[partner_path.name] = 40

    # Canonical company key file for later pipelines / tests. Not a source system.
    keys = pd.DataFrame(
        [
            {
                "company_key": c.company_key,
                "canonical_name": c.name,
                "canonical_domain": c.domain,
                "alias_name": c.alias_name or "",
                "alias_domain": c.alias_domain or "",
                "is_customer": c.is_customer,
                "plan": c.plan or "",
                "at_risk": c.at_risk,
                "expansion_trigger": c.expansion_trigger,
                "stripe_upgrade_unsynced": c.stripe_upgrade_unsynced,
            }
            for c in companies
        ]
    )
    keys_path = raw_dir / "_canonical_companies.csv"
    keys.to_csv(keys_path, index=False)
    written[keys_path.name] = len(keys)

    manifest = {
        "seed": seed,
        "as_of_date": AS_OF_DATE.isoformat(),
        "row_counts": written,
        "notes": "Synthetic messy Wardline GTM data pack. Do not clean these source files.",
    }
    (raw_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return written
