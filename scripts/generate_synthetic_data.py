#!/usr/bin/env python3
"""Repeatable Milestone 0 entrypoint: rebuild the messy Wardline data pack."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wardline.generate import main

if __name__ == "__main__":
    raise SystemExit(main())
