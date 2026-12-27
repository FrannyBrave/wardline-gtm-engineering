# Wardline GTM engineering

Local workspace for Wardline go-to-market data work. Milestone 0 builds a repeatable, intentionally messy synthetic data pack that later pipelines share.

Wardline sells cloud security software to mid-market SaaS and fintech teams. Source systems disagree with each other on purpose: Salesforce, HubSpot, Apollo, inbound signups, Stripe, Snowflake, Zendesk, Marcus's Implementation Tracker, and a weekly partner risk CSV.

## Layout

```
data/raw/          generated source files (Milestone 0)
data/processed/    cleaned outputs from later pipelines
data/reference/    lookup tables and mapping files
data/wardline.duckdb   local warehouse (rebuildable, gitignored)
pipelines/         Build 1+ pipeline code
docs/              company brief, data dictionary, milestone notes
scripts/           repeatable entrypoints
src/wardline/      generator, validator, DuckDB loader
tests/             flaw and row-count checks
```

## Setup

```bash
python3 -m pip install -r requirements.txt
```

## Generate the Milestone 0 data pack

```bash
python3 scripts/generate_synthetic_data.py
```

This writes CSVs and Marcus's Excel tracker to `data/raw/`, loads `data/wardline.duckdb`, and prints row counts plus a check that each baked-in flaw is present.

Optional flags:

```bash
python3 scripts/generate_synthetic_data.py --seed 42
python3 scripts/generate_synthetic_data.py --skip-duckdb
```

## Tests

```bash
python3 -m pytest -q
```

## Run Build 1

```bash
python3 scripts/run_build1.py
```

This writes Instantly and HubSpot outbound files, a rejection/suppression audit log, and verified buyers to `data/processed/`, then loads those tables into DuckDB.

## Run Build 2

```bash
python3 scripts/run_build2.py
```

This routes inbound, usage, and partner-risk signals, writes alert outputs to `data/processed/`, and loads the Build 2 tables into DuckDB.

## Run Build 3

```bash
python3 scripts/run_build3.py
```

This reconciles HubSpot, Salesforce, and Stripe, writes CRM/revenue/funnel outputs to `data/processed/`, and loads the Build 3 tables into DuckDB.

## Run Build 4

```bash
python3 scripts/run_build4.py
```

This normalizes Marcus's onboarding tracker, scores customer health from Zendesk and Snowflake, and writes True ARR at Risk plus CSM save-playbook alerts.

## What comes next

Build 4 is the current completed slice. See `pipelines/README.md` and `docs/implementation-plan.md`.
