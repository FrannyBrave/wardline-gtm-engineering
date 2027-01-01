#!/usr/bin/env python3
"""Restore Salesforce fields from the sync log. Dry-run is the default."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.salesforce_rollback import rollback_salesforce_writes
from wardline.sandbox_demo import sandbox_max_writes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Salesforce rollback. Dry-run is the default.")
    parser.add_argument("--run-id", default="", help="Sync run ID whose writes should be restored")
    parser.add_argument("--patch-id", default="", help="Patch ID whose write should be restored")
    parser.add_argument("--apply", action="store_true", help="Restore values if credentials and the write flag are set")
    parser.add_argument("--max-writes", type=int, default=None, help="Cap Salesforce rollback writes for this run")
    args = parser.parse_args(argv)
    if not args.run_id and not args.patch_id:
        parser.error("pass --run-id or --patch-id")
    max_writes = sandbox_max_writes() if args.max_writes is None else args.max_writes
    if max_writes < 0:
        parser.error("--max-writes must be 0 or more")

    summary = rollback_salesforce_writes(
        apply=args.apply,
        run_id=args.run_id,
        patch_id=args.patch_id,
        max_writes=max_writes,
    )
    print("Salesforce rollback")
    for key, value in summary.items():
        if key == "planned":
            print("  planned:")
            for item in value:
                print(
                    f"    {item['patch_id']}: restore {item['before_values']} "
                    f"if live still equals {item['after_values']}"
                )
            continue
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
