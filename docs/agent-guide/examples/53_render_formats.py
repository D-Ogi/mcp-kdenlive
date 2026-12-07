"""Element 53, output formats: Kdenlive renders the timeline with its own presets (MCP ``render``,
``checks.kdenlive_render``). Offline this example proves the spec only; the render itself is LIVE_TEST
row 68."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 53
PART = "a preset with alpha is not checked"
LIVE_ROW = 68


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "short", "source": "color:#2ec4b6", "track": "V1", "start": 0, "duration": 25}]}}
