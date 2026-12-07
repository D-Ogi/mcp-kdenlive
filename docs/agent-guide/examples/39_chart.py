"""Element 39, charts: ``vector.bar_chart`` (bars grow in a stagger) placed with ``vector.vector_clip``;
labels are title clips (``label_boxes``)."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.vector import bar_chart, vector_clip

ROW = 39
PART = "line and pie charts"


def example(out: Path) -> dict:
    chart = vector_clip(bar_chart([3, 5, 2, 4], fps=FPS), "chart", "V2", 0, out / "vector", fps=FPS)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#1e1e24", "track": "V1", "start": 0, "duration": chart["duration"]}, chart]}}
