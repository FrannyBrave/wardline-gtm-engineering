from __future__ import annotations

from pathlib import Path

from streamlit.testing.v1 import AppTest

from app import VIEW_CAPTIONS

REPO = Path(__file__).resolve().parents[1]


def _app_text(at: AppTest) -> str:
    chunks: list[str] = []
    for item in at.markdown:
        chunks.append(str(item.value))
    for item in at.caption:
        chunks.append(str(item.value))
    for item in getattr(at, "text", []):
        chunks.append(str(getattr(item, "value", item)))
    return "\n".join(chunks)


def test_streamlit_app_renders_every_tab_with_caption() -> None:
    at = AppTest.from_file(str(REPO / "app.py"), default_timeout=120)
    at.run()
    assert not at.exception
    text = _app_text(at)
    for caption in VIEW_CAPTIONS.values():
        assert caption in text
    tab_labels = [tab.label for tab in at.tabs]
    for name in (
        "Overview",
        "Outbound funnel",
        "Routed signals",
        "CRM patch plan",
        "Churn health",
        "Quality",
        "Daily runs",
        "System health",
    ):
        assert name in tab_labels
