# Data dictionary (Milestone 0)

All files below are synthetic and intentionally dirty. `_canonical_companies.csv` is a generator key used by tests; it is not a Wardline source system.

| File | System | What it contains |
| --- | --- | --- |
| `salesforce_accounts.csv` | Salesforce | Customers, prospects, and duplicate company records |
| `salesforce_opportunities.csv` | Salesforce | Demo and pipeline opportunities |
| `salesforce_billing.csv` | Salesforce | Plan tier and contract value as Sales/Finance see them |
| `hubspot_companies.csv` | HubSpot | Company lifecycle stages used by Marketing and BDRs |
| `hubspot_contacts.csv` | HubSpot | Leads, including last month's qualified count |
| `hubspot_deals.csv` | HubSpot | Marketing-side deals |
| `crm_sync_conflicts.csv` | HubSpot ↔ Salesforce | Status mismatches after the two CRMs overwrite each other |
| `apollo_export_maya.csv` | Apollo | BDR list pull |
| `apollo_export_owen.csv` | Apollo | BDR list pull |
| `apollo_export_sofia.csv` | Apollo | BDR list pull |
| `inbound_signups.csv` | Product / Marketing | Free Cloud Security Check, trials, pricing-page signups |
| `stripe_customers.csv` | Stripe | Self-serve billing customers |
| `stripe_subscriptions.csv` | Stripe | Plan tier and ACV after self-serve changes |
| `stripe_invoices.csv` | Stripe | Paid invoices |
| `snowflake_usage_daily.csv` | Snowflake | Daily connected servers and cloud scans |
| `zendesk_tickets.csv` | Zendesk | Setup and support tickets |
| `marcus_implementation_tracker.xlsx` | Google Sheet export | 14-tab onboarding tracker |
| `marcus_implementation_tracker.csv` | Google Sheet export | Messy CSV of the Active Onboarding tab |
| `partner_risk_weekly_2026-12-21.csv` | Email attachment | Weekly partner cloud-risk findings |

## Baked-in flaws

- About one third of Salesforce accounts are missing cloud provider, tech team size, or industry.
- Duplicate companies appear under different domains or brand names, including `acmehealth.com` and `acme-labs.io`.
- About 25% of Apollo and inbound rows use personal emails or have blank titles, with IT helpdesk personas mixed in beside CISOs and other buyers, plus existing customers.
- HubSpot and Salesforce disagree on lead and account status. Marketing shows 340 qualified leads last month; Sales shows 65 demos.
- About 20% of paying accounts disagree with Stripe on plan tier or contract value. Enterprise annual deals are absent from Stripe.
- Snowflake includes at-risk accounts whose scans dropped by about half two months before renewal, and Team customers that connected a 6th cloud server.
- Zendesk includes at-risk accounts with 20+ open setup tickets.
- Marcus's tracker has 14 tabs, inconsistent headers, blank rows, messy dates (`waiting on IT`, `TBD`, `10/4`), and hand-typed Red/Yellow/Green notes.
- The partner risk file is a weekly email CSV with no clean account-id schema.

## Build 1 outputs

| File | What it contains |
| --- | --- |
| `data/processed/verified_security_buyers.csv` | Full verified ICP buyer records with enrichment provenance |
| `data/processed/instantly_outbound_buyers.csv` | Instantly-ready outbound list |
| `data/processed/hubspot_outbound_buyers.csv` | HubSpot-ready outbound list |
| `data/processed/build1_rejection_suppression_log.csv` | Every dropped or suppressed row and its reason code |
| `data/processed/build1_row_decisions.csv` | Disposition for every ingested source row |
| `data/processed/build1_funnel_summary.json` | Before-and-after counts |
| `data/reference/domain_aliases.csv` | Salesforce-derived alias to canonical domain map |

## Build 2 outputs

| File | What it contains |
| --- | --- |
| `data/processed/build2_routed_signals.csv` | Deduped, scored, and routed buying/expansion signals |
| `data/processed/build2_slack_alerts.json` | Mock Slack payloads for every routed signal |
| `data/processed/build2_followup_tasks.csv` | Dry-run Salesforce Tasks for every P1 routed signal |
| `data/processed/build2_suppression_log.csv` | Personal emails, non-ICP noise, unmatchable rows, and non-trigger usage evaluations |

## Build 3 outputs

| File | What it contains |
| --- | --- |
| `data/processed/build3_crm_reconciliation.csv` | Categorized HubSpot/Salesforce conflicts and alias mismatches |
| `data/processed/build3_revenue_reconciliation.csv` | Per-account Stripe vs Salesforce tier, ACV, and dollar variance |
| `data/processed/build3_funnel_audit.csv` | Every HubSpot contact/deal and Salesforce opportunity with a funnel reason code |
| `data/processed/build3_sync_patch_plan.json` | Deterministic dry-run field patches; nothing is written back to the CRMs |

## Build 4 outputs

| File | What it contains |
| --- | --- |
| `data/processed/build4_onboarding_normalized.csv` | Every Marcus tracker row, including accounted blank rows, with normalized status, blocker, health, and go-live date |
| `data/processed/build4_customer_health.csv` | One row per paying customer with health score, risk drivers, and True ARR at Risk |
| `data/processed/build4_churn_alerts.json` | CSM save-playbook Slack payloads for Red and high-priority Yellow accounts |
