"""Element 42, Lottie and shape animation: a vector scene (layers with ``animate``) written as a
Lottie file by ``vector.vector_clip``; ``underline``, ``arrow`` and ``box_reveal`` are ready pieces."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.vector import underline, vector_clip

ROW = 42


def example(out: Path) -> dict:
    rule = vector_clip(underline(800, y=700, fps=FPS), "rule", "V2", 0, out / "vector", fps=FPS)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#000000", "track": "V1", "start": 0, "duration": rule["duration"]}, rule]}}
