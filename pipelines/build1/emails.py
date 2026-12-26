"""Email normalization, personal-email filtering, and mock verification."""

from __future__ import annotations

import hashlib
import re

import pandas as pd

from pipelines.build1.constants import PERSONAL_EMAIL_DOMAINS, ROLE_LOCAL_PARTS
from pipelines.build1.domains import canonicalize_domain

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: object) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    return str(value).strip().lower()


def is_personal_email(email: object) -> bool:
    normalized = normalize_email(email)
    if "@" not in normalized:
        return False
    domain = canonicalize_domain(normalized.split("@", 1)[1])
    return domain in PERSONAL_EMAIL_DOMAINS


def is_valid_email(email: object) -> bool:
    return bool(EMAIL_RE.match(normalize_email(email)))


def is_role_account(email: object) -> bool:
    normalized = normalize_email(email)
    if "@" not in normalized:
        return False
    local = normalized.split("@", 1)[0]
    local = local.split("+", 1)[0]
    return local in ROLE_LOCAL_PARTS


def mock_verify_email(email: object) -> tuple[bool, str]:
    """Deterministic mock verifier used before outbound.

    Returns (ok, status). A small hash slice is treated as a likely bounce so
    verification actually blocks rows instead of rubber-stamping every address.
    """
    normalized = normalize_email(email)
    if not normalized:
        return False, "MISSING_EMAIL"
    if not is_valid_email(normalized):
        return False, "INVALID_EMAIL"
    if is_personal_email(normalized):
        return False, "PERSONAL_EMAIL"
    if is_role_account(normalized):
        return False, "ROLE_ACCOUNT"
    digest = hashlib.md5(normalized.encode("utf-8")).hexdigest()
    if int(digest, 16) % 29 == 0:
        return False, "LIKELY_BOUNCE"
    return True, "VERIFIED"
