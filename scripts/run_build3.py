#!/usr/bin/env python3
"""Run Build 3 against the shared Wardline warehouse and raw pack."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from pipelines.build3.run import print_summary, run_build3

if __name__ == "__main__":
    summary = run_build3()
    print_summary(summary)
    if summary["conflicts_unaccounted"] != 0:
        raise SystemExit("Build 3 left CRM conflicts unaccounted")
    if summary["billing_accounts_unaccounted"] != 0:
        raise SystemExit("Build 3 left billing accounts unaccounted")
    if summary["invalid_patches"] != 0:
        raise SystemExit("Build 3 produced invalid patch payloads")
    if not summary["dry_run"]:
        raise SystemExit("Build 3 patch plan must stay dry-run")
