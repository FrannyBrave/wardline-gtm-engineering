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
5. Fill remaining gaps from Salesforce, then a mock Apollo → Clearbit → ZoomInfo waterfall
6. Verify emails, drop non-buyer personas, score ICP fit, and assign one BDR owner per canonical account
7. Write Instantly and HubSpot files, a rejection/suppression audit log, and DuckDB `processed` tables

Build 2 is not started.

## Later builds

Build 2+ will land in this folder after Build 1 is accepted.
