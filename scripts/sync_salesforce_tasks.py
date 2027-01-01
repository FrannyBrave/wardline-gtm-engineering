#!/usr/bin/env python3
"""Create Salesforce Tasks for P1 routed signals. Dry-run is the default."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.salesforce_tasks import sync_p1_followup_tasks
from wardline.sandbox_demo import sandbox_max_writes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P1 Salesforce follow-up tasks. Dry-run is the default.")
    parser.add_argument("--apply", action="store_true", help="Write tasks if credentials and the write flag are set")
    parser.add_argument("--max-writes", type=int, default=None, help="Cap Salesforce task writes for this run")
    args = parser.parse_args(argv)
    max_writes = sandbox_max_writes() if args.max_writes is None else args.max_writes
    if max_writes < 0:
        parser.error("--max-writes must be 0 or more")

    summary = sync_p1_followup_tasks(apply=args.apply, max_writes=max_writes)
    print("Salesforce P1 follow-up tasks. Synthetic data only.")
    for key, value in summary.items():
        if key == "owners":
            print("  owners:")
            for item in value:
                print(
                    f"    {item['signal_id']}: {item['owner']} -> {item['owner_id']} ({item['owner_source']})"
                )
            continue
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
