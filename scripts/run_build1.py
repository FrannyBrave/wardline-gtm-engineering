#!/usr/bin/env python3
"""Run Build 1 against the shared Wardline raw data pack."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from pipelines.build1.run import print_summary, run_build1

if __name__ == "__main__":
    summary = run_build1()
    print_summary(summary)
    if summary["bdr_collisions"] != 0:
        raise SystemExit("BDR owner collisions detected")
    if summary["outbound_ready_buyers"] <= 0:
        raise SystemExit("No outbound-ready buyers produced")
