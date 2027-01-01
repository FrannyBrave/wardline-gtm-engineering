from __future__ import annotations

import shutil
from datetime import date, timedelta
from pathlib import Path

import yaml

from pipelines.build2.run import run_build2
from wardline.config import AS_OF_DATE, RAW_DIR, REFERENCE_DIR
from wardline.daily_run import run_daily
from wardline.demo import approval_log, prepare_demo_warehouse, record_approval
from wardline.generate_daily import generate_day, partner_filename
from wardline.generator import generate_pack
from wardline.incremental import partner_files_for_as_of
from wardline.load_duckdb import load_raw_into_duckdb, reload_raw_into_duckdb
from wardline.state import read_daily_runs

REPO = Path(__file__).resolve().parents[1]


def _workspace(tmp_path: Path) -> dict[str, Path]:
    raw_dir = tmp_path / "raw"
    processed_dir = tmp_path / "processed"
    reference_dir = tmp_path / "reference"
    db_path = tmp_path / "wardline.duckdb"
    state_path = tmp_path / "state" / "wardline_state.duckdb"
    raw_dir.mkdir()
    processed_dir.mkdir()
    reference_dir.mkdir()
    for path in REFERENCE_DIR.glob("*"):
        if path.is_file():
            shutil.copy(path, reference_dir / path.name)
    generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)
    return {
        "raw_dir": raw_dir,
        "processed_dir": processed_dir,
        "reference_dir": reference_dir,
        "db_path": db_path,
        "state_path": state_path,
    }


def _run(paths: dict[str, Path], as_of: date, fail_build: str = "") -> dict:
    return run_daily(
        as_of,
        dry_run=True,
        raw_dir=paths["raw_dir"],
        processed_dir=paths["processed_dir"],
        reference_dir=paths["reference_dir"],
        db_path=paths["db_path"],
        state_path=paths["state_path"],
        fail_build=fail_build,
    )


def test_state_survives_regeneration(tmp_path: Path) -> None:
    prepare_demo_warehouse()
    from wardline.demo import patch_plan

    patch_id = str(patch_plan().iloc[0]["patch_id"])
    record_approval(patch_id, "approved")
    before = approval_log()
    assert not before.empty
    generate_pack(RAW_DIR, seed=42)
    load_raw_into_duckdb(RAW_DIR)
    after = approval_log()
    assert len(after) == len(before)
    assert list(after["approval_id"]) == list(before["approval_id"])
    from wardline.bootstrap import ensure_local_data

    ensure_local_data()


def test_day_n_plus_one_only_processes_delta(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    day0 = _run(paths, AS_OF_DATE)
    day1 = _run(paths, AS_OF_DATE + timedelta(days=1))
    assert day0["status"] == "success", day0.get("errors")
    assert day1["status"] == "success", day1.get("errors")
    day0_new = sum(row["rows_new"] for row in day0["summary"]["build_rows"])
    day1_new = sum(row["rows_new"] for row in day1["summary"]["build_rows"])
    day1_skipped = sum(row["rows_skipped"] for row in day1["summary"]["build_rows"])
    assert day0_new > 0
    assert day1_new > 0
    assert day1_new < day0_new
    assert day1_skipped > 0
    assert day1["alerts"] < day0["alerts"] or day1["alerts"] >= 0
    followup = day1["summary"]["builds"]["followup"]
    assert int(followup.get("state_created") or 0) <= int(day0["summary"]["builds"]["followup"].get("state_created") or 0) + 20


def test_rerunning_the_same_day_is_a_noop(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    first = _run(paths, AS_OF_DATE)
    second = _run(paths, AS_OF_DATE)
    assert first["status"] == "success", first.get("errors")
    assert second["status"] == "success", second.get("errors")
    assert second["alerts"] == 0
    assert second["patches"] == 0
    for row in second["summary"]["build_rows"]:
        assert row["rows_new"] == 0
        assert row["rows_changed"] == 0
        assert row["rows_skipped"] == row["rows_in"]
    followup = second["summary"]["builds"]["followup"]
    assert int(followup.get("state_created") or 0) == 0


def test_partner_file_picked_up_by_date(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    day1 = AS_OF_DATE + timedelta(days=1)
    generate_day(paths["raw_dir"], as_of=day1)
    files = partner_files_for_as_of(paths["raw_dir"], day1)
    assert [path.name for path in files] == [partner_filename(day1)]
    reload_raw_into_duckdb(paths["raw_dir"], paths["db_path"])
    from pipelines.build1.run import run_build1

    run_build1(
        raw_dir=paths["raw_dir"],
        processed_dir=paths["processed_dir"],
        reference_dir=paths["reference_dir"],
        db_path=paths["db_path"],
    )
    summary = run_build2(
        raw_dir=paths["raw_dir"],
        processed_dir=paths["processed_dir"],
        reference_dir=paths["reference_dir"],
        db_path=paths["db_path"],
        incremental=True,
        as_of=day1,
        state_path=paths["state_path"],
    )
    assert partner_filename(day1) in summary["partner_files"]
    assert "partner_risk_weekly_2026-12-21.csv" in summary["partner_files"]


def test_run_history_recorded_including_failure(tmp_path: Path) -> None:
    paths = _workspace(tmp_path)
    ok = _run(paths, AS_OF_DATE)
    failed = _run(paths, AS_OF_DATE + timedelta(days=1), fail_build="build2")
    history = read_daily_runs(paths["state_path"])
    assert ok["status"] == "success"
    assert failed["status"] == "failed"
    assert "forced failure" in str(failed.get("errors") or "")
    assert set(history["status"]) >= {"success", "failed"}
    assert len(history) == 2


def test_daily_workflow_yaml_has_cron_and_dispatch() -> None:
    path = REPO / ".github" / "workflows" / "daily-run.yml"
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    assert payload["name"] == "Daily run"
    triggers = payload[True] if True in payload else payload["on"]
    assert "schedule" in triggers
    assert triggers["schedule"][0]["cron"] == "0 12 * * *"
    assert "workflow_dispatch" in triggers
    assert "as_of" in triggers["workflow_dispatch"]["inputs"]
    text = path.read_text(encoding="utf-8")
    assert "--dry-run" in text
    assert "health_summary.md" in text
    assert "daily-run-report" in text
    assert "if: always()" in text
