#!/usr/bin/env python3
"""Upsert Build 1 HubSpot-ready contacts and companies into a HubSpot test account."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.hubspot_sync import sync_approved_hubspot_patches, sync_build1_to_hubspot
from wardline.sandbox_demo import sandbox_max_writes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="HubSpot sandbox sync. Dry-run is the default.")
    parser.add_argument("--apply", action="store_true", help="Write to HubSpot if the token and write flag are set")
    parser.add_argument("--patches", action="store_true", help="Apply approved Build 3 HubSpot patches instead of the Build 1 load")
    parser.add_argument("--max-writes", type=int, default=None, help="Cap HubSpot writes for this run")
    args = parser.parse_args(argv)
    max_writes = sandbox_max_writes() if args.max_writes is None else args.max_writes
    if max_writes < 0:
        parser.error("--max-writes must be 0 or more")

    if args.patches:
        summary = sync_approved_hubspot_patches(apply=args.apply, max_writes=max_writes)
        print("HubSpot approved patch sync")
    else:
        summary = sync_build1_to_hubspot(apply=args.apply, max_writes=max_writes)
        print("HubSpot Build 1 load")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
