#!/usr/bin/env python3
"""Run the local signed Build 2 webhook service."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

import uvicorn

if __name__ == "__main__":
    uvicorn.run("wardline.webhook_app:app", host="127.0.0.1", port=8080, reload=False)
