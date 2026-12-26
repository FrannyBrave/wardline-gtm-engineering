"""CLI for Milestone 0: generate the messy Wardline data pack and load DuckDB."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from wardline.config import DUCKDB_PATH, RAW_DIR, SEED
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb
from wardline.validate import write_summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Wardline's messy synthetic GTM data pack.")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    parser.add_argument("--db-path", type=Path, default=DUCKDB_PATH)
    parser.add_argument("--skip-duckdb", action="store_true")
    args = parser.parse_args(argv)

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
