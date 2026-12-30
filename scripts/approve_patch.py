#!/usr/bin/env python3
"""Approve or reject one Build 3 CRM patch in the local approvals table."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.demo import approval_log, prepare_demo_warehouse, record_approval


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Approve or reject a CRM patch. Nothing is sent to a CRM.")
    parser.add_argument("--patch-id", help="Patch ID from the Build 3 plan")
    parser.add_argument("--approve", action="store_true")
    parser.add_argument("--reject", action="store_true")
    parser.add_argument("--list", action="store_true", help="Print the approvals log")
    args = parser.parse_args(argv)

    prepare_demo_warehouse()
    if args.list:
        log = approval_log()
        if log.empty:
            print("No approvals yet.")
            return 0
        print(log.to_string(index=False))
        return 0
    if not args.patch_id or args.approve == args.reject:
        parser.error("pass --patch-id and exactly one of --approve or --reject, or pass --list")
    decision = "approved" if args.approve else "rejected"
    row = record_approval(args.patch_id, decision, actor="cli", note="CLI decision. Not sent until a sandbox sync.")
    print(f"{row['decision']} {row['patch_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
