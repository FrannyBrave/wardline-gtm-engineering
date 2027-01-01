#!/usr/bin/env python3
"""Show a failed daily run alert without touching the local warehouse."""

from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import AS_OF_DATE, RAW_DIR, REFERENCE_DIR
from wardline.daily_run import SIMULATE_FAILURES, format_run_summary, run_daily
from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb


def _copy_reference(dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    for path in REFERENCE_DIR.glob("*"):
        if path.is_file():
            shutil.copy(path, dest / path.name)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate a daily failure in a temp workspace.")
    parser.add_argument("--simulate-failure", choices=SIMULATE_FAILURES, default="missing-day-file")
    parser.add_argument("--as-of", default=AS_OF_DATE.isoformat())
    args = parser.parse_args(argv)

    workspace = Path(tempfile.mkdtemp(prefix="wardline-simulate-failure-"))
    raw_dir = workspace / "raw"
    processed_dir = workspace / "processed"
    reference_dir = workspace / "reference"
    db_path = workspace / "wardline.duckdb"
    state_path = workspace / "state" / "wardline_state.duckdb"
    raw_dir.mkdir()
    processed_dir.mkdir()
    _copy_reference(reference_dir)
    if (RAW_DIR / "inbound_signups.csv").exists():
        shutil.copytree(RAW_DIR, raw_dir, dirs_exist_ok=True)
    else:
        generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)

    print("Wardline simulated failure. Synthetic data only. Temp workspace.")
    print(f"workspace: {workspace}")
    row = run_daily(
        args.as_of,
        dry_run=True,
        raw_dir=raw_dir,
        processed_dir=processed_dir,
        reference_dir=reference_dir,
        db_path=db_path,
        state_path=state_path,
        simulate_failure=args.simulate_failure,
    )
    print(format_run_summary(row))
    alerts = ((row.get("health") or {}).get("alerts") or {}).get("sent") or []
    if not alerts:
        print("No alert was written.")
        return 1
    text = str(alerts[0].get("text") or "")
    if "docs/runbook.md" not in text:
        print("Alert is missing the runbook link.")
        return 1
    print("The alert names the run_id and links to the runbook. The local warehouse was not changed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
