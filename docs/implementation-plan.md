# Implementation plan

## Milestone 0 — messy synthetic data pack (done)

Repeatable generator for Wardline's shared dirty source files, DuckDB load, and flaw checks.

## Build 1 — enrichment and outbound (done)

Ingest Apollo and inbound lists, drop personal emails with an audit log, canonicalize domains, collapse parent/subsidiary accounts, suppress customers, run Salesforce plus mock Apollo → Clearbit → ZoomInfo enrichment, verify emails, score ICP fit, assign one BDR owner per account, and write Instantly/HubSpot files.

## Build 2 — signal router and alerting (done)

Ingest inbound buying signals, Snowflake expansion/high-usage triggers, and weekly partner risk findings. Resolve each signal to a canonical account, assign priority and owner, and emit routed alerts plus a suppression log.

## Build 3 — CRM and revenue reconciliation (done)

Reconcile HubSpot vs Salesforce, audit the lead-to-demo funnel, and reconcile Stripe vs Salesforce ARR with dry-run sync patches.

## Build 4 — onboarding tracker and churn early-warning (done)

Parse Marcus's 14-tab tracker, combine Zendesk and Snowflake risk signals, score customer health, and calculate True ARR at Risk from Build 3 reconciled billing.
