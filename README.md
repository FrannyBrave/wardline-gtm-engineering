# Wardline GTM Engineering Portfolio

Wardline is a B2B cloud security SaaS sandbox with 160 paying customers and messy CRM, billing, and usage data. This repo has 4 production-style GTM pipelines built on Python, DuckDB, and pytest.

Sales, RevOps, and CS can't trust the numbers. HubSpot and Salesforce overwrite each other, Stripe upgrades never land in Salesforce, BDRs pitch the same company twice, and CS finds churn only after the renewal email. I built a shared dirty dataset, then four pipelines that clean outbound, route buying signals, reconcile ARR, and flag at-risk customers before renewal.

## Headline Results

| Build | What it fixed | Verified result |
| --- | --- | --- |
| Build 1: Enrichment & Outbound | Apollo and inbound lists were full of personal emails, helpdesk titles, and duplicate company branches | 520 raw rows cleaned to **216 verified security buyers** across **96 canonical accounts**, with **0 BDR collisions** |
| Build 2: Signal Router | Trials sat for days, Team accounts hit a 6th cloud server with no owner, and partner risk CSVs landed in a shared inbox | **368/368** source units accounted for, **165 routed Slack alerts**, **3 P1 6th-server Team expansion accounts** (`cinder.com`, `quillstack.com`, `truewire.com`) worth **$72,000 in expansion ARR**, and **0 paying-customer leaks to BDRs** |
| Build 3: CRM & Revenue Reconciliation | Marketing reported 340 qualified leads while Sales saw 65 demos, and Stripe upgrades never synced to Salesforce | **268 dry-run CRM sync patches**, the **340 HubSpot leads vs. 65 Salesforce demos** gap diagnosed (**235 contacts inside demo companies, 105 genuinely missed**), and **$8,264,000 Trustworthy ARR** reconciling **$1,167,000** in Salesforce under-reporting across **32 drifted accounts (20%)** |
| Build 4: Onboarding & Churn Early-Warning | Onboarding lived in a 14-tab sheet, and CS learned about churn from the cancel email | **14/14 tabs** of Marcus's messy Excel tracker normalized (**314 rows**), **160 customers scored** (**18 Red, 111 Yellow, 31 Green**), **8 hard-churn accounts** flagged (20+ open setup tickets, <60% scan drop, 21-day renewal), **$1,139,000 True ARR at Risk** tied to Build 3 with **0 mismatches**, and **74 CSM save-playbook alerts** |

## End-to-End Architecture

```mermaid
flowchart TD
    M0[Milestone 0: seed-42 synthetic pack] --> RAW[data/raw CSVs and Marcus workbook]
    RAW --> DB[(DuckDB raw schema)]
    RAW --> B1[Build 1: Enrichment and Outbound]
    DB --> B1
    B1 --> P1[data/processed Build 1 CSVs]
    B1 --> D1[(DuckDB processed Build 1 tables)]
    RAW --> B2[Build 2: Signal Router]
    DB --> B2
    P1 --> B2
    B2 --> P2[data/processed Build 2 CSVs]
    B2 --> J2[build2_slack_alerts.json]
    B2 --> D2[(DuckDB processed Build 2 tables)]
    RAW --> B3[Build 3: CRM and Revenue Reconciliation]
    DB --> B3
    B3 --> P3[data/processed Build 3 CSVs]
    B3 --> J3[build3_sync_patch_plan.json]
    B3 --> D3[(DuckDB processed Build 3 tables)]
    RAW --> B4[Build 4: Onboarding and Churn Early-Warning]
    DB --> B4
    P3 --> B4
    B4 --> P4[data/processed Build 4 CSVs]
    B4 --> J4[build4_churn_alerts.json]
    B4 --> D4[(DuckDB processed Build 4 tables)]
```

## Repository Structure

```
src/wardline/          Milestone 0 generator, validator, DuckDB loader
pipelines/build1/      Enrichment and outbound
pipelines/build2/      Signal router and alerting
pipelines/build3/      CRM and revenue reconciliation
pipelines/build4/      Onboarding tracker and churn early-warning
scripts/               generate_synthetic_data.py, run_build1.py to run_build4.py
data/raw/              Shared messy source pack
data/processed/        Pipeline CSVs and JSON payloads
data/reference/        Canonical domain alias map
data/wardline.duckdb   Local warehouse, rebuilt by the scripts
docs/                  Company brief, data dictionary, milestone notes
tests/                 Milestone 0 and Builds 1 through 4 checks
```

## Quick Start

```bash
python3 -m pip install -r requirements.txt
python3 scripts/generate_synthetic_data.py --seed 42
python3 scripts/run_build1.py
python3 scripts/run_build2.py
python3 scripts/run_build3.py
python3 scripts/run_build4.py
python3 -m pytest -q
```

`pytest` should report 34 passed.

## Design Principles

- Re-runs are idempotent. The same seed and the same inputs produce the same files, signal IDs, and patch IDs.
- Raw data stays immutable. Pipelines read `data/raw/` and write only to `data/processed/` and DuckDB `processed` tables.
- Every source row is accounted for. Drops, suppressions, and non-triggers get a reason code. Nothing disappears silently.
- CRM writes stay dry-run. Build 3 emits the exact field patches, and nothing is written back to HubSpot or Salesforce.
- Canonical domain matching is deterministic. Alias domains like `acme-labs.io` and `oaklinepay.com` resolve to one account before routing, suppression, or scoring.

Built by Francesca Winnie (`FrannyBrave`).
