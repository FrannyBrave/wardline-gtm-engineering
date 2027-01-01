# Pipelines

Pipelines read the shared Milestone 0 pack in `data/raw/` and write cleaned outputs to `data/processed/`.

## Build 1 — enrichment and outbound

Entrypoint:

```bash
python3 scripts/run_build1.py
```

What it does:

1. Ingest and normalize the Maya, Owen, and Sofia Apollo exports plus `inbound_signups.csv`
2. Drop personal emails and log every dropped row with a reason code
3. Canonicalize domains and collapse parent/subsidiary aliases from Salesforce
4. Suppress existing customers on canonical domain
5. Fill remaining gaps from Salesforce, then a mock Apollo, Clearbit, and ZoomInfo waterfall. Live Apollo runs only when APOLLO_API_KEY is set.
6. Verify emails, drop non-buyer personas, score ICP fit, and assign one BDR owner per canonical account
7. Write Instantly and HubSpot files, a rejection/suppression audit log, and DuckDB `processed` tables

## Build 2 — signal router and alerting

Entrypoint:

```bash
python3 scripts/run_build2.py
```

What it does:

1. Ingest inbound security-check/trial signups, Snowflake usage, and the weekly partner risk CSV
2. Resolve every signal to a canonical account using Build 1 domain aliases
3. Score priority (`P1`/`P2`/`P3`) and route with deterministic `signal_id` keys
4. Send customer expansion and partner-risk spikes to AE/CSM, never to cold BDR outbound
5. Write routed signals, Slack alert payloads, a suppression log, and a dry-run Salesforce Task for each P1 signal

## Build 3 — CRM and revenue reconciliation

Entrypoint:

```bash
python3 scripts/run_build3.py
```

What it does:

1. Reconcile HubSpot and Salesforce on canonical domains and categorize conflicts
2. Apply system-of-record rules and emit a dry-run sync patch plan
3. Audit the HubSpot qualified-lead vs Salesforce demo funnel
4. Reconcile Stripe vs Salesforce tiers, ACV, and ARR drift
5. Write idempotent CRM, revenue, funnel, and patch outputs

## Build 4 — onboarding tracker and churn early-warning

Entrypoint:

```bash
python3 scripts/run_build4.py
```

What it does:

1. Parse all 14 Marcus tracker tabs, including messy dates and Red/Yellow/Green notes
2. Map every customer row to a canonical account
3. Aggregate Zendesk open/setup tickets and detect Snowflake scan decay
4. Score Red/Yellow/Green health and True ARR at Risk from Build 3 reconciled billing
5. Write onboarding, health, and CSM save-playbook alert outputs

## Later builds

Further builds can land in this folder after Build 4 is accepted.
