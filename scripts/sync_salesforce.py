#!/usr/bin/env python3
"""Apply approved Build 3 Salesforce patches to a Developer Edition org."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.salesforce_sync import sync_approved_salesforce_patches
from wardline.sandbox_demo import sandbox_max_writes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Salesforce sandbox sync. Dry-run is the default.")
    parser.add_argument("--apply", action="store_true", help="Write approved patches if credentials and the write flag are set")
    parser.add_argument("--max-writes", type=int, default=None, help="Cap Salesforce patch writes for this run")
    args = parser.parse_args(argv)
    max_writes = sandbox_max_writes() if args.max_writes is None else args.max_writes
    if max_writes < 0:
        parser.error("--max-writes must be 0 or more")

    summary = sync_approved_salesforce_patches(apply=args.apply, max_writes=max_writes)
    print("Salesforce approved patch sync")
    for key, value in summary.items():
        if key == "preview":
            print("  preview:")
            if not value:
                print("    none")
            for item in value:
                print(
                    f"    {item['patch_id']}: {item['object_id']} {item['field']} "
                    f"{item['approved_before']} -> {item['after_value']}"
                )
            continue
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
