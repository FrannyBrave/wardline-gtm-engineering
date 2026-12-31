#!/usr/bin/env python3
"""Run a small synthetic sandbox batch. Dry run is the default."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.sandbox_demo import DEFAULT_ACCOUNT_LIMIT, print_sandbox_summary, run_sandbox_demo, sandbox_max_writes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a small Wardline sandbox batch. Dry run is the default.")
    parser.add_argument("--accounts", type=int, default=DEFAULT_ACCOUNT_LIMIT, help="How many synthetic accounts to run")
    parser.add_argument("--max-writes", type=int, default=None, help="Cap CRM writes for this run")
    parser.add_argument("--apply", action="store_true", help="Write to HubSpot and Salesforce if keys and write flags are set")
    args = parser.parse_args(argv)
    if args.accounts < 1:
        parser.error("--accounts must be 1 or more")
    max_writes = sandbox_max_writes() if args.max_writes is None else args.max_writes
    if max_writes < 0:
        parser.error("--max-writes must be 0 or more")
    summary = run_sandbox_demo(apply=args.apply, account_limit=args.accounts, max_writes=max_writes)
    print_sandbox_summary(summary)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
