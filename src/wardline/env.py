"""Load optional .env values without printing secrets."""

from __future__ import annotations

import os
from pathlib import Path

from wardline.config import REPO_ROOT


def load_env(path: Path | None = None) -> None:
    env_path = path or (REPO_ROOT / ".env")
    if not env_path.exists():
        return
    for raw in env_path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'").strip('"')
        if key and key not in os.environ:
            os.environ[key] = value


def env_value(name: str) -> str:
    return str(os.environ.get(name) or "").strip()


def env_flag(name: str) -> bool:
    return env_value(name).lower() in {"1", "true", "yes", "on"}
