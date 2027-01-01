#!/usr/bin/env python3
"""Run any-day health checks and write the local report."""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import AS_OF_DATE, PROCESSED_DIR, RAW_DIR, STATE_DB_PATH
from wardline.health import format_health_report, run_health_checks, write_health_report
from wardline.monitor import health_exit_code, monitor_run
from wardline.state import read_daily_runs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Wardline health checks.")
    parser.add_argument("--as-of", dest="as_of", default=AS_OF_DATE.isoformat())
    parser.add_argument("--report-path", type=Path, default=PROCESSED_DIR / "health_report.json")
    args = parser.parse_args(argv)
    as_of = date.fromisoformat(args.as_of)
    runs = read_daily_runs(STATE_DB_PATH)
    if runs.empty:
        report = run_health_checks(as_of=as_of, raw_dir=RAW_DIR, processed_dir=PROCESSED_DIR)
        print(format_health_report(report))
        write_health_report(report, args.report_path)
        return 1 if report.get("fail_count") or (report.get("staleness") or {}).get("stale") else 0
    last = runs.sort_values(["finished_at", "run_id"]).iloc[-1].to_dict()
    last["summary"] = {}
    report = monitor_run(last, raw_dir=RAW_DIR, processed_dir=PROCESSED_DIR, state_path=STATE_DB_PATH)
    print(report.get("formatted") or format_health_report(report))
    return health_exit_code(last, report)


if __name__ == "__main__":
    raise SystemExit(main())
