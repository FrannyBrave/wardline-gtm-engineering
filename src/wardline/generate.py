"""CLI for Milestone 0: generate the messy Wardline data pack and load DuckDB."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from datetime import date

from wardline.config import AS_OF_DATE, DUCKDB_PATH, RAW_DIR, SEED
from wardline.generate_daily import generate_day
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb, reload_raw_into_duckdb
from wardline.validate import write_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Wardline's messy synthetic GTM data pack.")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    parser.add_argument("--db-path", type=Path, default=DUCKDB_PATH)
    parser.add_argument("--skip-duckdb", action="store_true")
    parser.add_argument("--as-of", dest="as_of", default=None, help="Generate the daily feed for YYYY-MM-DD")
    args = parser.parse_args(argv)

    if args.as_of:
        as_of = date.fromisoformat(args.as_of)
        summary = generate_day(args.raw_dir, as_of=as_of, seed=args.seed)
        if not args.skip_duckdb:
            if as_of == AS_OF_DATE and not args.db_path.exists():
                load_raw_into_duckdb(args.raw_dir, args.db_path)
            else:
                reload_raw_into_duckdb(args.raw_dir, args.db_path)
        print("Wardline daily synthetic feed")
        print(f"as_of={as_of.isoformat()} raw_dir={args.raw_dir}")
        for key, value in summary.items():
            print(f"  {key}: {value}")
        return 0

    generate_pack(args.raw_dir, seed=args.seed)
    if not args.skip_duckdb:
        load_raw_into_duckdb(args.raw_dir, args.db_path)
    summary = write_summary(args.raw_dir)

    print("Wardline Milestone 0 data pack")
    print(f"seed={args.seed} raw_dir={args.raw_dir}")
    print("\nRow counts")
    for name, count in summary["row_counts"].items():
        print(f"  {name}: {count}")
    print("\nFlaw checks")
    for name, result in summary["flaws"].items():
        status = "PRESENT" if result["ok"] else "MISSING"
        print(f"  [{status}] {name}: {json.dumps(result['detail'])}")
    if not summary["all_flaws_present"]:
        print("\nOne or more baked-in flaws were not detected.")
        return 1
    print("\nAll Milestone 0 flaws are present.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
