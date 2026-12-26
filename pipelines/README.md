# Pipelines

This folder is reserved for GTM pipelines that run against the shared Milestone 0 data pack in `data/raw/`.

## Planned next: Build 1

Multi-provider enrichment and outbound:

1. Ingest and normalize raw Apollo exports and inbound signup lists
2. Drop personal emails
3. Canonicalize domains
4. Dedupe parent/subsidiary accounts
5. Suppress current customers
6. Run a mock multi-provider waterfall enrichment for missing titles, cloud provider (AWS/GCP/Azure), and tech team size
7. Emit a clean, verified security-buyer list for Instantly and HubSpot

Do not start Build 1 until Milestone 0 row counts and baked-in flaws have been checked.
