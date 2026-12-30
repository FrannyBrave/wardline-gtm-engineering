from __future__ import annotations

import hashlib
from pathlib import Path

import duckdb
import pandas as pd

from wardline.generator import generate_pack
from wardline.load_duckdb import load_raw_into_duckdb
from wardline.validate import check_flaws, collect_row_counts


def _hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_generator_is_repeatable(tmp_path: Path) -> None:
    first = tmp_path / "a"
    second = tmp_path / "b"
    generate_pack(first, seed=42)
    generate_pack(second, seed=42)
    for name in (
        "salesforce_accounts.csv",
        "inbound_signups.csv",
        "hubspot_contacts.csv",
        "marcus_implementation_tracker.xlsx",
    ):
        assert _hash_file(first / name) == _hash_file(second / name)


def test_all_baked_in_flaws_are_present(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    generate_pack(raw_dir, seed=42)
    flaws = check_flaws(raw_dir)
    missing = [name for name, result in flaws.items() if not result["ok"]]
    assert missing == [], {name: flaws[name] for name in missing}


def test_row_counts_are_in_expected_ranges(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    generate_pack(raw_dir, seed=42)
    counts = collect_row_counts(raw_dir)
    assert counts["salesforce_accounts.csv"] == 276
    assert counts["hubspot_contacts.csv"] >= 340
    assert counts["snowflake_usage_daily.csv"] == 160 * 120
    assert counts["marcus_implementation_tracker.xlsx"] == 14
    sf = pd.read_csv(raw_dir / "salesforce_accounts.csv")
    assert (sf["account_type"] == "Customer").sum() >= 160


def test_duckdb_loads_raw_tables(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    db_path = tmp_path / "wardline.duckdb"
    generate_pack(raw_dir, seed=42)
    load_raw_into_duckdb(raw_dir, db_path)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        accounts = con.execute("SELECT COUNT(*) FROM raw.salesforce_accounts").fetchone()[0]
        usage = con.execute("SELECT COUNT(*) FROM raw.snowflake_usage_daily").fetchone()[0]
        apollo = con.execute("SELECT COUNT(*) FROM raw.apollo_exports").fetchone()[0]
    finally:
        con.close()
    assert accounts == 276
    assert usage == 160 * 120
    assert apollo == 360
