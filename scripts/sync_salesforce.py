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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Salesforce sandbox sync. Dry-run is the default.")
    parser.add_argument("--apply", action="store_true", help="Write approved patches if credentials and the write flag are set")
    args = parser.parse_args(argv)

    summary = sync_approved_salesforce_patches(apply=args.apply)
    print("Salesforce approved patch sync")
    for key, value in summary.items():
        print(f"  {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
