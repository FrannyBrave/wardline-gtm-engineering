#!/usr/bin/env python3
"""Run the read-only Wardline MCP server over stdio."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from wardline.mcp_server import run_stdio_server

if __name__ == "__main__":
    run_stdio_server()
