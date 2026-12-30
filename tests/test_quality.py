from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

from wardline.config import PROCESSED_DIR, RAW_DIR
from wardline.quality import REPORT_NAME, run_quality_gates, write_quality_report

REPO = Path(__file__).resolve().parents[1]


def _copy_processed(tmp_path: Path) -> Path:
    processed = tmp_path / "processed"
    shutil.copytree(PROCESSED_DIR, processed)
    return processed


def test_seed42_quality_gates_pass() -> None:
    report = run_quality_gates()
    failed = [gate["name"] for gate in report["gates"] if not gate["pass"]]
    assert report["passed"], failed
    assert report["failed_count"] == 0
    assert report["synthetic"] is True
    names = {gate["name"] for gate in report["gates"]}
    assert "build1_outbound_ready_buyers" in names
    assert "build2_customer_leaks" in names
    assert "build3_trustworthy_arr" in names
    assert "build4_arr_mismatches" in names
    assert "build3_dry_run" in names


def test_quality_report_json_has_required_fields(tmp_path: Path) -> None:
    report = run_quality_gates()
    path = write_quality_report(report, tmp_path)
    payload = json.loads(path.read_text())
    assert path.name == REPORT_NAME
    assert payload["gates"]
    for gate in payload["gates"]:
        assert set(gate) >= {"name", "expected", "actual", "pass"}


def test_broken_buyer_count_fails_matching_gate(tmp_path: Path) -> None:
    processed = _copy_processed(tmp_path)
    buyers_path = processed / "verified_security_buyers.csv"
    buyers = pd.read_csv(buyers_path)
    buyers.iloc[:-1].to_csv(buyers_path, index=False)
    summary_path = processed / "build1_funnel_summary.json"
    summary = json.loads(summary_path.read_text())
    summary["outbound_ready_buyers"] = int(summary["outbound_ready_buyers"]) - 1
    summary_path.write_text(json.dumps(summary))

    report = run_quality_gates(processed_dir=processed, raw_dir=RAW_DIR)
    assert report["passed"] is False
    failed = {gate["name"]: gate for gate in report["gates"] if not gate["pass"]}
    assert "build1_outbound_ready_buyers" in failed
    assert failed["build1_outbound_ready_buyers"]["actual"] == 215
    assert failed["build1_buyer_file_count"]["actual"] == 215


def test_quality_cli_passes_on_seed42(tmp_path: Path) -> None:
    processed = _copy_processed(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "run_quality_gates.py"),
            "--processed-dir",
            str(processed),
            "--raw-dir",
            str(RAW_DIR),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Result:" in result.stdout
    assert (processed / REPORT_NAME).exists()


def test_quality_cli_exits_nonzero_on_broken_fixture(tmp_path: Path) -> None:
    processed = _copy_processed(tmp_path)
    buyers_path = processed / "verified_security_buyers.csv"
    buyers = pd.read_csv(buyers_path)
    buyers.iloc[:-1].to_csv(buyers_path, index=False)

    result = subprocess.run(
        [
            sys.executable,
            str(REPO / "scripts" / "run_quality_gates.py"),
            "--processed-dir",
            str(processed),
            "--raw-dir",
            str(RAW_DIR),
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "FAIL  build1_buyer_file_count" in result.stdout
    payload = json.loads((processed / REPORT_NAME).read_text())
    failed_names = {gate["name"] for gate in payload["gates"] if not gate["pass"]}
    assert "build1_buyer_file_count" in failed_names
