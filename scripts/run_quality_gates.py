#!/usr/bin/env python3
"""Check named quality gates against the processed Wardline outputs."""

from argparse import ArgumentParser
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.config import PROCESSED_DIR, RAW_DIR
from wardline.quality import format_quality_report, run_quality_gates, write_quality_report


def parse_args() -> ArgumentParser:
    parser = ArgumentParser(description="Run Wardline quality gates on processed outputs.")
    parser.add_argument("--processed-dir", type=Path, default=PROCESSED_DIR)
    parser.add_argument("--raw-dir", type=Path, default=RAW_DIR)
    return parser


if __name__ == "__main__":
    args = parse_args().parse_args()
    report = run_quality_gates(processed_dir=args.processed_dir, raw_dir=args.raw_dir)
    print(format_quality_report(report))
    path = write_quality_report(report, processed_dir=args.processed_dir)
    print(f"Wrote {path}")
    if not report["passed"]:
        raise SystemExit(1)
