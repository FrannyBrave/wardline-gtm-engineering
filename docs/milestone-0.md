# Milestone 0

Rebuild the pack:

```bash
python3 scripts/generate_synthetic_data.py
python3 -m pytest -q
```

The generator uses seed `42` and as-of date `2026-12-22`. Re-running it replaces `data/raw/` files and rebuilds `data/wardline.duckdb`.

Validation output is printed to the terminal and written to `data/raw/milestone0_validation.json`.
