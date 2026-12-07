"""Element 15, a property tween with easing: ``animate`` on the clip (x, y, scale, opacity, rotation)."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 15


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#0b132b", "track": "V1", "start": 0, "duration": "3s"},
        {"id": "card", "source": "color:#5bc0be", "track": "V2", "start": 0, "duration": "3s", "animate": [
            {"property": "scale", "keyframes": [{"at": 0, "value": 0.4}]},
            {"property": "x", "from": -600, "to": 0, "duration": "0.8s", "ease": "power2.out"},
            {"property": "opacity", "from": 0, "to": 1, "duration": "0.4s", "ease": "sine.out"}]}]}}
