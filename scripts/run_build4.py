#!/usr/bin/env python3
"""Run Build 4 against the shared Wardline warehouse and raw pack."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from pipelines.build4.run import print_summary, run_build4

if __name__ == "__main__":
    summary = run_build4()
    print_summary(summary)
    if summary["tabs_parsed"] != 14 or not summary["expected_tabs_present"]:
        raise SystemExit("Build 4 did not parse all 14 Marcus tabs")
    if summary["marcus_unmapped_rows"] != 0:
        raise SystemExit("Build 4 left Marcus customer rows unmapped")
    if summary["arr_mismatches"] != 0:
        raise SystemExit("Build 4 True ARR does not match Build 3")
    if summary["invalid_alerts"] != 0:
        raise SystemExit("Build 4 produced invalid churn alerts")
