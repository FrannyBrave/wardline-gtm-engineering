"""Canonical identity helpers reused from Build 1."""

from __future__ import annotations

import pandas as pd

from pipelines.build1.domains import build_alias_map, canonicalize_domain, resolve_canonical_domain


def load_alias_map(salesforce_accounts: pd.DataFrame, alias_csv: pd.DataFrame | None = None) -> dict[str, str]:
    alias_map = build_alias_map(salesforce_accounts)
    if alias_csv is not None and not alias_csv.empty:
        for row in alias_csv.itertuples(index=False):
            alias = canonicalize_domain(getattr(row, "alias_domain", ""))
            canonical = canonicalize_domain(getattr(row, "canonical_domain", ""))
            if alias and canonical:
                alias_map[alias] = canonical
    return alias_map


def canonical_domain(value: object, alias_map: dict[str, str]) -> str:
    return resolve_canonical_domain(value, alias_map)


def primary_salesforce_accounts(salesforce_accounts: pd.DataFrame) -> pd.DataFrame:
    flags = salesforce_accounts["is_duplicate_record"].astype(str).str.lower().isin(["true", "1"])
    return salesforce_accounts.loc[~flags].copy()
