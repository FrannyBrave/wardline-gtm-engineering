# Implementation plan

## Milestone 0 — messy synthetic data pack (this slice)

Build a repeatable generator that writes Wardline's shared source files with the real-world flaws later pipelines must survive.

Deliverables:

- Python repo with `data/`, `pipelines/`, `docs/`, and `tests/`
- Local DuckDB warehouse loaded from the raw pack
- `scripts/generate_synthetic_data.py` as the rebuild entrypoint
- Validation that row counts and each flaw are present

## Build 1 — enrichment and outbound (not started)

Ingest and normalize raw Apollo exports and inbound lists, drop personal emails, canonicalize domains, dedupe parent/subsidiary accounts, suppress current customers, and run a mock multi-provider waterfall enrichment to fill missing titles, cloud provider, and tech team size. Output a verified security-buyer list for Instantly and HubSpot.

Build 1 should read `data/raw/` and write cleaned tables to `data/processed/` plus DuckDB. Do not start it until Milestone 0 checks pass.
