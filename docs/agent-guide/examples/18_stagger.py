"""Element 18, stagger and overlapping motion: a group with ``stagger``; each member keeps its own
``animate``."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 18


def example(out: Path) -> dict:
    def tile(n: int, colour: str) -> dict:
        return {"id": f"tile{n}", "source": f"color:{colour}", "track": f"V{n + 2}", "duration": "2s", "animate": [
            {"property": "scale", "keyframes": [{"at": 0, "value": 0.25}]},
            {"property": "x", "keyframes": [{"at": 0, "value": (n - 1) * 500}]},
            {"property": "y", "from": 200, "to": 0, "duration": "0.5s", "ease": "back.out(1.7)"}]}
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3", "V4"), "clips": [
        {"id": "bg", "source": "color:#14213d", "track": "V1", "start": 0, "duration": "3s"},
        {"group": [tile(0, "#fca311"), tile(1, "#e5e5e5"), tile(2, "#fca311")], "start": "0.2s",
         "stagger": "0.15s"}]}}
