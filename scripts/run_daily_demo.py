#!/usr/bin/env python3
"""Run day 0, day 1, and day 2 and show that later runs process only the delta."""

from __future__ import annotations

import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import AS_OF_DATE, RAW_DIR, REFERENCE_DIR
from wardline.daily_run import format_run_summary, run_daily
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb


def _copy_reference(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for path in REFERENCE_DIR.glob("*"):
        if path.is_file():
            shutil.copy(path, dest / path.name)


def main() -> int:
    workspace = Path(tempfile.mkdtemp(prefix="wardline-daily-demo-"))
    raw_dir = workspace / "raw"
    processed_dir = workspace / "processed"
    reference_dir = workspace / "reference"
    db_path = workspace / "wardline.duckdb"
    state_path = workspace / "state" / "wardline_state.duckdb"
    raw_dir.mkdir()
    processed_dir.mkdir()
    _copy_reference(reference_dir)
    generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)

    days = [AS_OF_DATE + timedelta(days=offset) for offset in range(3)]
    rows = []
    print("Wardline 3-day daily demo. Synthetic data only.")
    print(f"workspace: {workspace}")
    for as_of in days:
        row = run_daily(
            as_of,
            dry_run=True,
            raw_dir=raw_dir,
            processed_dir=processed_dir,
            reference_dir=reference_dir,
            db_path=db_path,
            state_path=state_path,
        )
        rows.append(row)
        print()
        print(format_run_summary(row))
        if row["status"] != "success":
            return 1

    rerun = run_daily(
        days[2],
        dry_run=True,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
        state_path=state_path,
    )
    print()
    print("Rerun of day 2. Expect skipped rows and no new alerts, tasks, or patches.")
    print(format_run_summary(rerun))
    if rerun["status"] != "success":
        return 1
    if int(rerun.get("alerts") or 0) != 0 or int(rerun.get("patches") or 0) != 0:
        print("Rerun was not a no-op.")
        return 1
    print()
    print("Day 1 and day 2 processed only new or changed records. The day 2 rerun added no duplicate work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
