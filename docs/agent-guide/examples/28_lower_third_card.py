"""Element 28, lower third and card: the components ``lower_third`` and ``title_card``."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, picture, tracks

from mcp_kdenlive.text import title_clip

ROW = 28


def example(out: Path) -> dict:
    name = title_clip("Sample Name", "Arial", 60, out / "titles", FPS, clip_id="name", box=(160, 860, 900, 90))
    card = title_clip("CHAPTER ONE", "Arial", 120, out / "titles", FPS, clip_id="card")
    bar = picture(out, "bar", (900, 110), "#2a9d8f", stripes=False)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "bg", "source": "color:#264653", "track": "V1", "start": 0, "duration": "8s"},
        {"component": "title_card", "id": "chapter", "start": 0, "tracks": {"title": "V2"},
         "values": {"source": card["source"], "hold": "1.5s", "entrance": "fade"}},
        {"component": "lower_third", "id": "who", "start": "3s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": name["source"], "bar_source": bar, "side": "right"}}]}}
