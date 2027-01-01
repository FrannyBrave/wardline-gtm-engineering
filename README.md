# Wardline GTM Engineering Portfolio

![CI](https://github.com/FrannyBrave/wardline-gtm-engineering/actions/workflows/ci.yml/badge.svg)
![Tests](https://img.shields.io/badge/tests-138%20passed-brightgreen)
![Python](https://img.shields.io/badge/python-3.12-blue)
![License](https://img.shields.io/badge/license-All%20rights%20reserved-lightgrey)

Wardline is a B2B cloud security SaaS sandbox with 160 paying customers and messy CRM, billing, and usage data. This repo has 4 production-style GTM pipelines built on Python, DuckDB, and pytest. All source data is synthetic.

Sales, RevOps, and CS can't trust the numbers. HubSpot and Salesforce overwrite each other, Stripe upgrades never land in Salesforce, BDRs pitch the same company twice, and CS finds churn only after the renewal email. I built a shared dirty dataset, then four pipelines that clean outbound, route buying signals, reconcile ARR, and flag at-risk customers before renewal.

## What it found

Salesforce was under-reporting $1,167,000 in ARR, and nobody could see it until the systems were reconciled.

- Build 3: $1,167,000 in Salesforce under-reporting across 32 drifted accounts, reconciled to $8,264,000 Trustworthy ARR.
- Build 2: 3 P1 expansion accounts worth $72,000 in expansion ARR, with 0 paying-customer leaks to BDRs.
- Build 4: $1,139,000 True ARR at Risk, 18 Red accounts, and 8 hard-churn accounts flagged before renewal.
- Build 1: 520 raw rows cleaned to 216 verified security buyers with 0 BDR collisions.

All data is synthetic.

Start here: [live demo](https://wardline-gtm-portfolio.streamlit.app), [company brief](docs/company-brief.md), and the [full results table](#headline-results).

Live demo: https://wardline-gtm-portfolio.streamlit.app

![Wardline demo walkthrough](docs/screenshots/demo.gif)

The demo shows the four GTM pipelines running on a synthetic B2B SaaS dataset: enrichment and outbound cleanup, buying-signal routing, CRM reconciliation, and churn risk scoring.

## Live sandbox run

A sandbox run takes 5 synthetic accounts through enrichment, signal routing, and a CRM patch preview. The live run then writes to a HubSpot test account, a Salesforce Developer Edition org, and a Slack test channel. All records are synthetic. Real writes happen only with `--apply` and keys in `.env`. Setup steps are in [docs/sandbox-run.md](docs/sandbox-run.md).

Dry run:

```bash
python3 scripts/run_sandbox_demo.py
```

Live run:

```bash
python3 scripts/run_sandbox_demo.py --apply --max-writes 20
```

Full dry-run log: [docs/sandbox-run/dry-run-log.txt](docs/sandbox-run/dry-run-log.txt)

![Dry-run terminal](docs/sandbox-run/dry-run-log.png)

The dry run previews patches with zero CRM writes.

![Apply terminal](docs/sandbox-run/apply-terminal.png)

The apply run writes with approvals logged and a write cap, and every write is read back.

![HubSpot company](docs/sandbox-run/hubspot-company.png)

The HubSpot company has the custom `wardline_industry` property set.

![HubSpot contact](docs/sandbox-run/hubspot-contact.png)

The HubSpot contact has the custom properties set and is linked to its company.

![Salesforce account](docs/sandbox-run/salesforce-account.png)

The Salesforce account was upserted on the `Company_Key__c` external ID with Plan Tier and Contract Value.

![Slack test channel](docs/sandbox-run/slack-test.png)

The alert reached the Slack test channel.

What broke and how I fixed it:

- The HubSpot association endpoint was swapped for the v4 default association.
- The external ID was removed from the Salesforce upsert body, since it is already in the URL.
- SOAP `login()` is disabled by default in new Salesforce orgs and now needs the Use Any API Auth permission, with OAuth client credentials as the planned replacement.
- The write cap was raised so Salesforce was not starved after HubSpot used it up.

## How a GTM team would use this

- RevOps runs Build 1 before a BDR sequence starts. The output is a verified buyer list, plus a drop log that shows why each rejected row left the funnel.
- The SDR lead uses Build 1 as well. One owner per canonical account is the check that two reps will not pitch the same company.
- RevOps or the SDR lead runs Build 2 when a trial, usage spike, or partner risk file arrives. The route names the owner, the SLA, and why that signal went there. Each P1 signal can become a Salesforce Task in the owner's queue. A missed SLA is flagged to the owner's manager.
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

## Product summary

- **Problem:** Sales, revenue operations (RevOps), marketing, and customer success teams can't agree on their numbers when HubSpot and Salesforce overwrite each other, billing changes never reach the CRM, and usage and support data sit in separate tools.
- **User:** RevOps, SDRs, BDRs, and the sales managers who assign accounts. Account executives use the reconciled records, and customer success managers use the health scores.
- **First version:** Four Python pipelines that clean outbound prospect lists, route buying and usage signals to an owner, reconcile CRM and billing records, and score customer health. The repo has 138 automated tests, and there's a [live Streamlit demo](https://wardline-gtm-portfolio.streamlit.app).
- **Key decision:** CRM corrections are written as a dry-run list of field-by-field changes, and each one needs a person's approval before it can be sent to HubSpot or Salesforce. In the scenario this project is based on, the two CRMs kept overwriting each other, so another automatic sync would have made that worse. Reviewing changes takes longer, but RevOps can reject a bad one before it reaches either CRM.
- **Data:** All source data is synthetic, generated with a fixed seed for a fictional cloud security company with 160 paying customers. Enrichment, email verification, and Slack alerts are simulated.
- **Architecture:** Four Python pipelines read the raw data and write their results to files and DuckDB. Quality gates check the output files, and the Streamlit demo displays the DuckDB tables for review.

### Why I made CRM corrections reviewable

Each proposed correction shows the current value, the new value, which system it's based on, and the reason. Re-running the pipeline on the same inputs produces the same correction IDs. The connectors only send corrections whose latest decision is approved, and even then they need credentials and a flag that allows writes. After a successful write, the connector reads the record back and logs whether the fields match.

There's one exception. The optional initial load of cleaned outbound contacts and companies into HubSpot doesn't need individual approvals. It still runs as a dry run by default, and it needs credentials and the write flag before sending anything.

### How the pieces fit together

The pipelines share the same raw data, and Builds 2 and 4 also reuse results from earlier pipelines.

- **Shared data:** The generator creates the raw CSV files and an onboarding workbook, then loads the raw data into DuckDB. The pipelines leave those source files unchanged. All four pipelines match companies using one main domain per account and a map of alias domains, so branches and renamed companies are treated as the same account.
- **Outbound cleanup (Build 1):** Removes personal emails, duplicates, existing customers, and contacts who aren't buyers, then fills in missing company details using simulated enrichment and assigns one BDR to each account. It exports separate files for Instantly and HubSpot.
- **Signal routing (Build 2):** Reuses Build 1's BDR assignments to route trials, usage changes, and partner risk reports. Each routed signal gets a priority, an owner, and a follow-up deadline, and paying customers aren't sent to BDRs. It mainly runs on batches of files. A separate local service accepts one signed event at a time and uses the same routing rules.
- **CRM and ARR reconciliation (Build 3):** Compares HubSpot with Salesforce and finds differences in billing. It uses Stripe's contract value when the customer has a Stripe subscription and keeps Salesforce's value for customers invoiced manually.
- **Customer health (Build 4):** Combines the onboarding workbook, Zendesk tickets, and product usage into red, yellow, or green health ratings. It takes ARR from Build 3, so the revenue reported at risk matches the reconciled numbers.
- **Storage:** Each pipeline saves its results as CSV or JSON files in `data/processed/` and loads them into DuckDB's processed tables. Dropped rows and suppressed signals get a reason code, which lets someone check why a record didn't go further.
- **Quality gates and CI:** After all four pipelines run, 17 checks look at their output files. They include checks for duplicate BDR ownership, paying customers routed to BDRs, missing reason codes, dry-run status, and ARR mismatches between Builds 3 and 4. Several checks compare results to the expected totals for the fixed synthetic dataset. CI runs them before the tests, and a failed check fails the build.
- **Streamlit demo:** The [demo](https://wardline-gtm-portfolio.streamlit.app) reads DuckDB and builds the dataset and warehouse on first load if they're missing. It has tabs for the outbound funnel, routed signals, CRM changes, customer health, and quality, and its quality tab runs the same checks. Approving or rejecting a change in the demo only adds an entry to a local DuckDB log. The demo doesn't send anything to HubSpot or Salesforce.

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
src/wardline/          Milestone 0 generator, validator, DuckDB loader, read-only MCP server
pipelines/build1/      Enrichment and outbound
pipelines/build2/      Signal router and alerting
pipelines/build3/      CRM and revenue reconciliation
pipelines/build4/      Onboarding tracker and churn early-warning
scripts/               generate, builds, quality gates, daily run, webhook intake, MCP server, CRM approve, HubSpot sync, Salesforce sync, Salesforce rollback, P1 tasks, SLA escalation, sandbox demo
data/raw/              Shared messy source pack
data/processed/        Pipeline CSVs and JSON payloads
data/reference/        Canonical domain alias map
data/wardline.duckdb   Local warehouse, rebuilt by the scripts
data/state/            Durable approvals, sync log, follow-up state, and run history
docs/                  Company brief, data dictionary, milestone notes, sandbox run, runbook
docs/screenshots/      Screenshots and a short GIF of the Streamlit demo
app.py                 Streamlit demo over the DuckDB warehouse
tests/                 Milestone 0, Builds 1 through 4, quality gates, webhook checks, MCP tools, Apollo adapter, and sandbox run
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

`pytest` builds the DuckDB warehouse if it is missing, so a fresh clone can run tests without a separate generate step. After a full run, pytest should report 138 passed. The quality gate script writes `data/processed/quality_report.json` and exits with a nonzero code if any gate fails.

Copy `.env.example` to `.env` only if you later add a live key. The pipelines stay on mocks when those names are empty.

## Optional Apollo enrichment

Build 1 stays on the mock Apollo, Clearbit, and ZoomInfo waterfall unless `APOLLO_API_KEY` is set. With a key, Apollo People Match runs only for a row that still has a blank field after Salesforce. Clearbit and ZoomInfo stay mocked. `WATERFALL_PROVIDERS` sets the order. `APOLLO_MAX_CALLS_PER_RUN` defaults to 25. After that cap, later rows stay on the mock. Each filled field is written to `data/processed/build1_enrichment_log.csv` with the provider, time, and Apollo call count. Tests and CI never call Apollo. A live run can change titles, so buyer counts can differ from the seed-42 mock totals.

## Streamlit demo

```bash
python3 -m pip install -r requirements.txt
python3 -m streamlit run app.py
```

The app reads the DuckDB warehouse. On first load it generates the synthetic pack if the warehouse is missing, then caches it. No keys are required. Each tab starts with a plain-English caption. Approve and Reject on the CRM tab write an append-only local log. Demo mode never sends a patch to HubSpot or Salesforce. The Quality tab shows the named day 0 gates and whether each one passed. The Daily runs tab shows run history. The System health tab shows the latest health checks and a runbook link. If the local state store is empty, those tabs use the bundled dry-run examples.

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

HubSpot upserts on company domain and contact email, so a rerun updates the same records. Salesforce writes only patches whose latest approval is `approved`. After each write the connector reads the record back and logs whether the fields match. The sync log is append-only. Standalone HubSpot and Salesforce sync commands default to a write cap of 10. Pass `--max-writes` to change it.

### Safe writes and rollback

Approval stores the before value the reviewer saw. Before a Salesforce write, the connector reads the live Account. If that field no longer matches the approved before value, the patch is marked stale with reason `STALE_LIVE_VALUE`. The write is skipped, the miss is logged, and a new approval is required. The CRM patch plan tab lists stale patches. The connector writes only the approved field. It does not set Name or Website unless that field is the approved field. If the live value already equals the approved after value, the patch is skipped, so a rerun does not write it again. A failed Salesforce call is logged for that record with a retryable flag, and the run continues.

Rollback reads the sync log and restores the logged before values for one run ID or one patch ID. Dry-run is the default. A restore happens only when the live value still equals what Wardline wrote. If the live value changed after the write, the row is logged as `ROLLBACK_CONFLICT` and left unchanged. Rollback uses the same write cap, reads the record back, and logs each result.

The Salesforce Account must already exist, with `Company_Key__c` set. The connector updates that Account. It does not create one.

Dry-run sync:

```bash
python3 scripts/approve_patch.py --patch-id patch:2faf2e04430f98ae --approve
python3 scripts/sync_salesforce.py
```

```
Salesforce approved patch sync
  mode: dry_run
  run_id: 479e2caa-da7f-4ac0-a0dd-7752b2568483
  approved_patches: 1
  written: 0
  matched: 0
  mismatched: 0
  skipped_applied: 0
  stale: 0
  failed: 0
  missing: 0
  max_writes: 10
  skipped_reason: dry-run default. Pass --apply to write.
  preview:
    patch:2faf2e04430f98ae: amberly contract_value 42000.0 -> 85000.0
```

The preview shows the stored before value that the live read will check. Dry-run makes no Salesforce calls.

Dry-run rollback, after a logged write for that run:

```bash
python3 scripts/rollback_salesforce.py --run-id <run-id-from-the-sync>
python3 scripts/rollback_salesforce.py --patch-id patch:2faf2e04430f98ae
```

```
Salesforce rollback
  mode: dry_run
  run_id: c111dfbb-7f8d-4aa8-bc23-dd256a225b5c
  source_run_id: 
  patch_id: patch:2faf2e04430f98ae
  candidates: 1
  planned:
    patch:2faf2e04430f98ae: restore {'Contract_Value__c': '42000.0'} if live still equals {'Contract_Value__c': '85000.0'}
  written: 0
  matched: 0
  mismatched: 0
  conflicts: 0
  skipped_restored: 0
  failed: 0
  max_writes: 10
  skipped_reason: dry-run default. Pass --apply to restore.
```

To restore for real, set `SALESFORCE_ALLOW_WRITES=true` and pass `--apply`.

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
2. Create these Account custom fields: `Company_Key__c` (text, external ID, unique), `Plan_Tier__c` (text), `Contract_Value__c` (number, 18 digits, 2 decimal places). For P1 follow-up Tasks, also create `Wardline_Signal_Key__c` on Task (text, external ID, unique).
3. Reset your security token from Settings if the org asks for one.
4. Copy `.env.example` to `.env`. Set `SALESFORCE_USERNAME`, `SALESFORCE_PASSWORD`, and `SALESFORCE_SECURITY_TOKEN`. Leave `SALESFORCE_ALLOW_WRITES=false` until you are ready to write.
5. Approve one Salesforce patch in the Streamlit demo or with `python3 scripts/approve_patch.py --patch-id patch:xxxx --approve`.
6. Load the synthetic Accounts into the org first. Each Account needs `Company_Key__c`, `Plan_Tier__c`, and `Contract_Value__c` set to the current synthetic values. The patch sync updates an existing Account. It does not create one.
7. Run `python3 scripts/sync_salesforce.py`. Then set `SALESFORCE_ALLOW_WRITES=true` and run `python3 scripts/sync_salesforce.py --apply`.

## Rep follow-up and SLA escalation

Each P1 routed signal can become a Salesforce Task. The owner sees it in their Salesforce task queue. The Subject is `P1: <signal_type> at <account> (rep: <name>)`. The Description starts with the assigned rep name and role, then why it routed, the signal details, and the expected action. The due date comes from the SLA. Priority is High. Status starts as Not Started. The Task is linked to the matching Account when that Account exists.

`data/reference/salesforce_owner_map.json` maps each Wardline owner name to a Salesforce user Id, with the rep role and manager used on the Task and for SLA escalation. Leave `salesforce_user_id` blank in a sandbox and the Task falls back to `SALESFORCE_DEFAULT_USER_ID`, while the Subject and Description still name the Wardline rep. To map a real user, create a Salesforce Platform user in the Developer Edition org under Setup, Users, Users, New User, then paste that user's Id into the map.

Reruns use `Wardline_Signal_Key__c` on Task, so the same signal does not create a second Task. After each write the connector reads the Task back and logs the result. Dry-run is the default. Writes need `--apply`, credentials, and `SALESFORCE_ALLOW_WRITES=true`. The write cap still applies.

When a P1 Task exists, the Slack alert payload includes the Task link.

If a Task is still open after its due date, the escalation script lists it and writes a manager alert. The manager comes from the same config map. If no manager is mapped, the alert goes to `#gtm-sla-escalation`. Use `--as-of` to simulate today.

Create this Task field by hand before a live write: `Wardline_Signal_Key__c` (text, external ID, unique).

```bash
python3 scripts/run_build2.py
python3 scripts/sync_salesforce_tasks.py
python3 scripts/sync_salesforce_tasks.py --apply --max-writes 10
python3 scripts/escalate_overdue_tasks.py --as-of 2026-12-23
```

The Streamlit Routed signals tab shows a Follow-up status column from the dry-run Task list, including the Wardline rep name. It needs no keys.

## Signed webhook intake

Build 2 can also accept one event at a time. The local service checks an HMAC-SHA256 signature, rejects a stale timestamp, and rejects a duplicate idempotency key. An accepted event uses the same Build 2 routing rules. Batch Build 2 files stay unchanged. Webhook rows go to `processed.webhook_routed_signals`.

Set `WEBHOOK_HMAC_SECRET` in `.env` before you start the service. If that name is empty, the service refuses intake.

```bash
python3 scripts/run_webhook.py
python3 scripts/send_signed_events.py
```

The sample script sends a prospect signup, a Team sixth-server usage event, and a pricing-page visit. The usage event stays with CS and AE. It does not go to a BDR.

## Read-only MCP server

The MCP server lets Claude Desktop or Claude Code ask questions about the local warehouse. It speaks JSON-RPC 2.0 over stdio. Every tool opens DuckDB read-only. No tool writes the warehouse, the approvals log, or a CRM. Build the warehouse first with the Quick Start commands.

```bash
python3 scripts/run_mcp_server.py
```

Claude Desktop config, using the full path to this clone:

```json
{
  "mcpServers": {
    "wardline": {
      "command": "python3",
      "args": ["/absolute/path/to/wardline-gtm-engineering/scripts/run_mcp_server.py"]
    }
  }
}
```

Claude Code:

```bash
claude mcp add wardline -- python3 /absolute/path/to/wardline-gtm-engineering/scripts/run_mcp_server.py
```

Example questions:

- Show the account 360 for Aperture Pay.
- List the Red customers with the most ARR at risk.
- Which routed signals belong to Camila Ruiz since Dec 22, 2026?

## Daily run

The daily job keeps the four pipelines running on fresh synthetic data. Day 0 is the Dec 22, 2026 snapshot. Each later day adds a small seeded batch: new inbound leads, usage events, a partner file for that date, a few Stripe and Salesforce drifts, and a few new tickets. Day 0 quality gates still use the fixed synthetic totals. Later days use invariant checks and the any-day health checks.

Approvals, the sync log, follow-up task state, watermarks, and run history live in `data/state/wardline_state.duckdb`. Regenerating the warehouse does not delete that file.

Each build records the keys it already processed. The next run handles only new or changed records. Build 2 picks up the partner file for the as-of date. A signal that was already routed is not alerted again. A patch that was already approved or applied is not proposed again. Rerunning the same day is a no-op.

GitHub Actions runs `.github/workflows/daily-run.yml` every day at 12:00 UTC. You can also start it by hand and pass an as-of date. The scheduled job is dry-run only and needs no secrets. It uploads the run summary and writes it to the job summary.

Run three days locally:

```bash
python3 scripts/run_daily_demo.py
```

That script uses a temp workspace. Day 0 processes the snapshot. Day 1 and day 2 process only the delta. A rerun of day 2 adds no duplicate alerts, tasks, or patches.

To run one day against the local pack:

```bash
python3 scripts/run_daily.py --as-of 2026-12-22 --dry-run
python3 scripts/run_daily.py --as-of 2026-12-23 --dry-run
```

Run history is stored in the state store. The Streamlit Daily runs tab reads that store, or the bundled dry-run file `data/processed/daily_runs_demo.json` when the store is empty.

## Monitoring and runbook

Each daily run records the run ID, status, duration, row counts, alerts, patches, and error details in the state store. After the run, health checks look at freshness, row-count change, CRM match rate, stale approvals, overdue follow-up tasks, and sync failure rate. Thresholds are in `data/reference/health_checks.yaml`.

If a run fails, a check hits a fail line, or there is no successful run in 26 hours, Wardline writes one alert. Slack is used only when `SLACK_WEBHOOK_URL` or `SLACK_BOT_TOKEN` is set. Otherwise the alert goes to `data/processed/health_alerts.jsonl` and the job summary. The same problem does not alert on every run. A recovery message is sent when it clears.

```bash
python3 scripts/run_daily.py --as-of 2026-12-22 --dry-run
python3 scripts/run_health_checks.py --as-of 2026-12-22
python3 scripts/simulate_failure.py --simulate-failure missing-day-file
```

The simulate script uses a temp workspace. It prints the alert and the runbook link. The runbook is [docs/runbook.md](docs/runbook.md). The Streamlit System health tab shows the latest checks. If the state store is empty, it uses `data/processed/system_health_demo.json`.

## Quality gates

After Builds 1 through 4, run:

```bash
python3 scripts/run_quality_gates.py
```

These gates are for day 0 only. They check the headline numbers from the synthetic seed-42 pack. Build 1 must keep 520 rows in, 216 verified buyers, 96 accounts, 0 BDR collisions, and a reason code on every decision. Build 2 must account for 368 of 368 source units and send 0 paying customers to a BDR. Build 3 must keep 268 dry-run patches, $8,264,000 Trustworthy ARR, and 32 drifted accounts. Build 4 must score 160 customers, report $1,139,000 True ARR at Risk, and match Build 3 with 0 ARR mismatches. Later daily runs use invariant checks and the health checks in the monitoring section.

CI runs the same gates after the four builds and before pytest. The Streamlit Quality tab shows the same pass or fail table. All of this stays offline.

After a GitHub push lands, pull the repo and run the quality gates again:

```bash
python3 scripts/run_quality_gates.py
```

## Proposed pilot metrics

A proposed pilot would track:

- The share of matched accounts that RevOps confirms refer to the same company, and the number of companies assigned to more than one BDR.
- The share of routed signals that the assigned owner agrees are theirs, and the median time between a signal arriving and someone following up.
- The share of proposed CRM corrections that reviewers approve or reject, and the time RevOps spends reconciling ARR before a forecast compared with their current process.
- The share of red customer health flags that customer success managers find useful, and how many of those customers they contact before renewal.

## Proposed roadmap

These steps are proposed and haven't started. The order may change depending on which problems users raise first.

1. **Talk to real users.** Interview RevOps, sales, and customer success staff at a company that uses both HubSpot and Salesforce. Ask which disagreements cost them the most time, which system they trust for each CRM and billing field, and how many alerts their reps can reasonably handle. Also ask who would be responsible for approving CRM corrections. Use their answers to pick the first pipeline to pilot.

2. **Run a careful pilot.** Start with a read-only copy of one team's data and run the CRM and ARR reconciliation, or whichever pipeline the interviews point to. Keep all corrections in dry-run mode and compare the results with the team's own records. Add quality checks that work on any dataset, such as matching rates and missing required fields, since the current checks rely in part on the synthetic dataset's fixed totals. Only after reviewers agree with the results, apply a small batch of approved corrections in a sandbox CRM. Before starting, agree with the team on what results would justify moving to the next step, and pause if the pipelines drop records without a reason or send existing customers to a BDR.

3. **Build the next version.** Replace the manual file exports used for this pilot with scheduled imports from the team's actual systems, including their onboarding tracker. Connect routed alerts to a Slack test channel before sending any to the whole team. Add a way to record which alerts people act on or dismiss, such as a customer success manager marking a churn warning as a false alarm. Use that feedback to adjust routing and customer health rules. Extend the pilot to the other pipelines only once the first one is running reliably and the team agrees on who maintains it.

## Design Principles

- Re-runs are idempotent. The same seed and the same inputs produce the same files, signal IDs, and patch IDs.
- Raw data stays immutable. Pipelines read `data/raw/` and write only to `data/processed/` and DuckDB `processed` tables.
- Every source row is accounted for. Drops, suppressions, and non-triggers get a reason code. Nothing disappears silently.
- CRM writes stay dry-run by default. Build 3 emits the exact field patches. A sandbox patch write needs keys, an allow-writes flag, and an approval. The HubSpot Build 1 load needs keys and the allow-writes flag. A Salesforce write also checks that the live value still matches the approved before value.
- Canonical domain matching is deterministic. Alias domains like `acme-labs.io` and `oaklinepay.com` resolve to one account before routing, suppression, or scoring.

Built by Francesca Winnie (`FrannyBrave`).
