# Wardline GTM Engineering Portfolio

![CI](https://github.com/FrannyBrave/wardline-gtm-engineering/actions/workflows/ci.yml/badge.svg)
![Tests](https://img.shields.io/badge/tests-75%20passed-brightgreen)
![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-All%20rights%20reserved-lightgrey)

Wardline is a B2B cloud security SaaS sandbox with 160 paying customers and messy CRM, billing, and usage data. This repo has 4 production-style GTM pipelines built on Python, DuckDB, and pytest. All source data is synthetic.

Sales, RevOps, and CS can't trust the numbers. HubSpot and Salesforce overwrite each other, Stripe upgrades never land in Salesforce, BDRs pitch the same company twice, and CS finds churn only after the renewal email. I built a shared dirty dataset, then four pipelines that clean outbound, route buying signals, reconcile ARR, and flag at-risk customers before renewal.

Live demo: https://wardline-gtm-portfolio.streamlit.app

![Wardline demo walkthrough](docs/screenshots/demo.gif)

The demo shows the four GTM pipelines running on a synthetic B2B SaaS dataset: enrichment and outbound cleanup, buying-signal routing, CRM reconciliation, and churn risk scoring.

## How a GTM team would use this

- RevOps runs Build 1 before a BDR sequence starts. The output is a verified buyer list, plus a drop log that shows why each rejected row left the funnel.
- The SDR lead uses Build 1 as well. One owner per canonical account is the check that two reps will not pitch the same company.
- RevOps or the SDR lead runs Build 2 when a trial, usage spike, or partner risk file arrives. The route names the owner, the SLA, and why that signal went there.
- RevOps runs Build 3 before a forecast or board pack. The dry-run patch plan shows which CRM field to trust, and the ARR table shows where Stripe and Salesforce drifted.
- CS runs Build 4 in the weekly health review. Red accounts come with the drivers behind the score, so a CSM can pick a save play before renewal.

## Headline Results

| Build | What it fixed | Verified result |
| --- | --- | --- |
| Build 1: Enrichment & Outbound | Apollo and inbound lists were full of personal emails, helpdesk titles, and duplicate company branches | 520 raw rows cleaned to **216 verified security buyers** across **96 canonical accounts**, with **0 BDR collisions** |
| Build 2: Signal Router | Trials sat for days, Team accounts hit a 6th cloud server with no owner, and partner risk CSVs landed in a shared inbox | **368/368** source units accounted for, **165 routed Slack alerts**, **3 P1 6th-server Team expansion accounts** (`cinder.com`, `quillstack.com`, `truewire.com`) worth **$72,000 in expansion ARR**, and **0 paying-customer leaks to BDRs** |
| Build 3: CRM & Revenue Reconciliation | Marketing reported 340 qualified leads while Sales saw 65 demos, and Stripe upgrades never synced to Salesforce | **268 dry-run CRM sync patches**, the **340 HubSpot leads vs. 65 Salesforce demos** gap diagnosed (**235 contacts inside demo companies, 105 genuinely missed**), and **$8,264,000 Trustworthy ARR** reconciling **$1,167,000** in Salesforce under-reporting across **32 drifted accounts (20%)** |
| Build 4: Onboarding & Churn Early-Warning | Onboarding lived in a 14-tab sheet, and CS learned about churn from the cancel email | **14/14 tabs** of Marcus's messy Excel tracker normalized (**314 rows**), **160 customers scored** (**18 Red, 111 Yellow, 31 Green**), **8 hard-churn accounts** flagged (20+ open setup tickets, <60% scan drop, 21-day renewal), **$1,139,000 True ARR at Risk** tied to Build 3 with **0 mismatches**, and **74 CSM save-playbook alerts** |

## Screenshots

![Overview](docs/screenshots/00-overview.png)

![Outbound funnel](docs/screenshots/01-outbound-funnel.png)

![Routed signals](docs/screenshots/02-routed-signals.png)

![CRM patch plan](docs/screenshots/03-crm-patch-plan.png)

![Churn health](docs/screenshots/04-churn-health.png)

![Quality](docs/screenshots/05-quality.png)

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
scripts/               generate, builds, quality gates, webhook intake, CRM approve, HubSpot sync, Salesforce sync
data/raw/              Shared messy source pack
data/processed/        Pipeline CSVs and JSON payloads
data/reference/        Canonical domain alias map
data/wardline.duckdb   Local warehouse, rebuilt by the scripts
docs/                  Company brief, data dictionary, milestone notes
docs/screenshots/      Screenshots and a short GIF of the Streamlit demo
app.py                 Streamlit demo over the DuckDB warehouse
tests/                 Milestone 0, Builds 1 through 4, quality gates, and webhook checks
```

## Quick Start

```bash
python3 -m pip install -r requirements.txt
python3 scripts/generate_synthetic_data.py --seed 42
python3 scripts/run_build1.py
python3 scripts/run_build2.py
python3 scripts/run_build3.py
python3 scripts/run_build4.py
python3 scripts/run_quality_gates.py
python3 -m pytest -q
```

`pytest` builds the DuckDB warehouse if it is missing, so a fresh clone can run tests without a separate generate step. After a full run, pytest should report 75 passed. The quality gate script writes `data/processed/quality_report.json` and exits with a nonzero code if any gate fails.

Copy `.env.example` to `.env` only if you later add a live key. The pipelines stay on mocks when those names are empty.

## Streamlit demo

```bash
python3 -m pip install -r requirements.txt
python3 -m streamlit run app.py
```

The app reads the DuckDB warehouse. On first load it generates the synthetic pack if the warehouse is missing, then caches it. No keys are required. Approve and Reject on the CRM tab write an append-only local log. Demo mode never sends a patch to HubSpot or Salesforce. The Quality tab shows the named gates and whether each one passed.

To deploy on Streamlit Community Cloud, point the app at this repo and `app.py`. Leave secrets empty. The live demo URL is at the top of this README.

## Sandbox CRM connectors

These connectors stay off unless you add keys to `.env`. Dry-run is the default. CI never calls HubSpot or Salesforce.

```bash
python3 scripts/sync_hubspot.py
python3 scripts/approve_patch.py --list
python3 scripts/sync_salesforce.py
```

The HubSpot Build 1 load writes contacts and companies. It does not need a patch approval. Build 3 patches still need an approval before either CRM writes them.

```bash
python3 scripts/approve_patch.py --patch-id patch:xxxx --approve
python3 scripts/sync_hubspot.py --apply
python3 scripts/sync_hubspot.py --patches --apply
python3 scripts/sync_salesforce.py --apply
```

HubSpot upserts on company domain and contact email, so a rerun updates the same records. Salesforce writes only patches whose latest approval is `approved`. After each write the connector reads the record back and logs whether the fields match. The sync log is append-only.

### HubSpot developer test account

1. Create a free HubSpot account, then create a developer test account from the HubSpot developer portal.
2. In the test account, create a private app or service key.
3. Give it `crm.objects.contacts.read`, `crm.objects.contacts.write`, `crm.objects.companies.read`, and `crm.objects.companies.write`.
4. Create these custom contact properties, all single-line text unless noted: `cloud_provider`, `tech_team_size` (number), `bdr_owner`, `icp_score` (number), `email_verification`, `wardline_lead_status`.
5. Create one custom company property: `wardline_industry` (single-line text). The company load also uses the standard `name`, `domain`, and `numberofemployees` properties. Approved Build 3 HubSpot patches write `lifecyclestage` and `domain`. Wardline values `MQL` and `SQL` are mapped to HubSpot `marketingqualifiedlead` and `salesqualifiedlead`.
6. Copy `.env.example` to `.env`. Set `HUBSPOT_ACCESS_TOKEN`. Leave `HUBSPOT_ALLOW_WRITES=false` until you are ready to write.
7. Run `python3 scripts/sync_hubspot.py` first. Then set `HUBSPOT_ALLOW_WRITES=true` and run `python3 scripts/sync_hubspot.py --apply`.

### Salesforce Developer Edition org

1. Sign up for a free Salesforce Developer Edition org.
2. Create these Account custom fields: `Company_Key__c` (text, external ID, unique), `Plan_Tier__c` (text), `Contract_Value__c` (number, 18 digits, 2 decimal places).
3. Reset your security token from Settings if the org asks for one.
4. Copy `.env.example` to `.env`. Set `SALESFORCE_USERNAME`, `SALESFORCE_PASSWORD`, and `SALESFORCE_SECURITY_TOKEN`. Leave `SALESFORCE_ALLOW_WRITES=false` until you are ready to write.
5. Approve one Salesforce patch in the Streamlit demo or with `python3 scripts/approve_patch.py --patch-id patch:xxxx --approve`.
6. Run `python3 scripts/sync_salesforce.py`. Then set `SALESFORCE_ALLOW_WRITES=true` and run `python3 scripts/sync_salesforce.py --apply`.

## Signed webhook intake

Build 2 can also accept one event at a time. The local service checks an HMAC-SHA256 signature, rejects a stale timestamp, and rejects a duplicate idempotency key. An accepted event uses the same Build 2 routing rules. Batch Build 2 files stay unchanged. Webhook rows go to `processed.webhook_routed_signals`.

Set `WEBHOOK_HMAC_SECRET` in `.env` before you start the service. If that name is empty, the service refuses intake.

```bash
python3 scripts/run_webhook.py
python3 scripts/send_signed_events.py
```

The sample script sends a prospect signup, a Team sixth-server usage event, and a pricing-page visit. The usage event stays with CS and AE. It does not go to a BDR.

## Quality gates

After Builds 1 through 4, run:

```bash
python3 scripts/run_quality_gates.py
```

The script checks the headline numbers from the synthetic seed-42 pack. Build 1 must keep 520 rows in, 216 verified buyers, 96 accounts, 0 BDR collisions, and a reason code on every decision. Build 2 must account for 368 of 368 source units and send 0 paying customers to a BDR. Build 3 must keep 268 dry-run patches, $8,264,000 Trustworthy ARR, and 32 drifted accounts. Build 4 must score 160 customers, report $1,139,000 True ARR at Risk, and match Build 3 with 0 ARR mismatches.

CI runs the same gates after the four builds and before pytest. The Streamlit Quality tab shows the same pass or fail table. All of this stays offline.

After a GitHub push lands, pull the repo and run the quality gates again:

```bash
python3 scripts/run_quality_gates.py
```

## Design Principles

- Re-runs are idempotent. The same seed and the same inputs produce the same files, signal IDs, and patch IDs.
- Raw data stays immutable. Pipelines read `data/raw/` and write only to `data/processed/` and DuckDB `processed` tables.
- Every source row is accounted for. Drops, suppressions, and non-triggers get a reason code. Nothing disappears silently.
- CRM writes stay dry-run by default. Build 3 emits the exact field patches. A sandbox patch write needs keys, an allow-writes flag, and an approval. The HubSpot Build 1 load needs keys and the allow-writes flag.
- Canonical domain matching is deterministic. Alias domains like `acme-labs.io` and `oaklinepay.com` resolve to one account before routing, suppression, or scoring.

Built by Francesca Winnie (`FrannyBrave`).
