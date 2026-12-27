#!/usr/bin/env python3
"""Run Build 2 against the shared Wardline warehouse and raw pack."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from pipelines.build2.run import print_summary, run_build2

if __name__ == "__main__":
    summary = run_build2()
    print_summary(summary)
    if summary["unaccounted_source_units"] != 0:
        raise SystemExit("Build 2 left source rows unaccounted")
    if summary["owner_collisions"] != 0:
        raise SystemExit("Build 2 produced owner collisions")
    if summary["duplicate_signal_ids"] != 0:
        raise SystemExit("Build 2 produced duplicate signal IDs")
    if summary["invalid_slack_alerts"] != 0:
        raise SystemExit("Build 2 produced invalid Slack alerts")
