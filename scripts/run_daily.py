#!/usr/bin/env python3
"""Run the daily synthetic feed and the four pipelines. Dry-run is the default."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import AS_OF_DATE, PROCESSED_DIR
from wardline.daily_run import format_run_summary, run_daily, write_run_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Wardline daily. Dry-run is the default.")
    parser.add_argument("--as-of", dest="as_of", default=AS_OF_DATE.isoformat(), help="As-of date YYYY-MM-DD")
    parser.add_argument("--dry-run", dest="dry_run", action="store_true", default=True)
    parser.add_argument("--summary-path", type=Path, default=PROCESSED_DIR / "daily_run_summary.json")
    args = parser.parse_args(argv)
    as_of = date.fromisoformat(args.as_of)
    row = run_daily(as_of, dry_run=True)
    print(format_run_summary(row))
    write_run_summary(row, args.summary_path)
    print(f"  summary: {args.summary_path}")
    return 0 if row["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
