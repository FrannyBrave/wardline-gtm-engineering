"""Capture Streamlit demo screenshots and a short tab walkthrough GIF."""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SCREENSHOT_DIR = ROOT / "docs" / "screenshots"
TABS = [
    ("Overview", "00-overview.png", "Quality gates passed"),
    ("Outbound funnel", "01-outbound-funnel.png", "Rows dropped by reason"),
    ("Routed signals", "02-routed-signals.png", "Signals by destination"),
    ("CRM patch plan", "03-crm-patch-plan.png", "Patches by target system and reason"),
    ("Churn health", "04-churn-health.png", "Customers by health"),
    ("Quality", "05-quality.png", "Gates passed"),
]


def wait_for_app(url: str, timeout_s: float = 60) -> None:
    import urllib.request

    deadline = time.time() + timeout_s
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as response:
                if response.status == 200:
                    return
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"Streamlit did not start at {url}: {last_error}")


def capture(url: str, width: int, out_dir: Path, gif_path: Path | None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Image.Image] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": width, "height": 1800 if width >= 1000 else 1600})
        page.goto(url, wait_until="domcontentloaded")
        page.get_by_role("tab", name="Overview").wait_for(timeout=60000)
        page.get_by_text("Quality gates passed").wait_for(timeout=60000)
        for name, filename, ready_text in TABS:
            page.get_by_role("tab", name=name).click()
            page.get_by_text(ready_text, exact=True).locator("visible=true").first.wait_for(timeout=60000)
            page.wait_for_function(
                """() => {
                    const plots = [...document.querySelectorAll('.js-plotly-plot')];
                    const visible = plots.filter((plot) => plot.clientWidth > 40);
                    return visible.every((plot) => plot.querySelector('.main-svg'));
                }""",
                timeout=60000,
            )
            page.wait_for_timeout(800)
            path = out_dir / filename
            page.screenshot(path=str(path), full_page=True)
            if gif_path is not None:
                frames.append(Image.open(path).convert("P", palette=Image.ADAPTIVE, colors=128))
        browser.close()
    if gif_path is not None and frames:
        frames[0].save(
            gif_path,
            save_all=True,
            append_images=frames[1:],
            duration=1400,
            loop=0,
            optimize=True,
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Capture the Wardline Streamlit demo.")
    parser.add_argument("--port", type=int, default=8510)
    parser.add_argument("--width", type=int, default=1440)
    parser.add_argument("--out-dir", type=Path, default=SCREENSHOT_DIR)
    parser.add_argument("--no-gif", action="store_true")
    args = parser.parse_args()

    url = f"http://127.0.0.1:{args.port}"
    process = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "streamlit",
            "run",
            str(ROOT / "app.py"),
            "--server.port",
            str(args.port),
            "--server.headless",
            "true",
            "--browser.gatherUsageStats",
            "false",
        ],
        cwd=ROOT,
    )
    try:
        wait_for_app(url)
        gif_path = None if args.no_gif else args.out_dir / "demo.gif"
        capture(url, args.width, args.out_dir, gif_path)
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()

    gif = args.out_dir / "demo.gif"
    if gif.exists():
        size_mb = gif.stat().st_size / (1024 * 1024)
        print(f"Wrote screenshots to {args.out_dir} and {gif.name} ({size_mb:.2f} MB)")
    else:
        print(f"Wrote screenshots to {args.out_dir}")


if __name__ == "__main__":
    main()
