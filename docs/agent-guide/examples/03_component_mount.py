"""Element 3, a sub-composition mounted in a scene: a component mount in ``clips`` expands to its
clips on the tracks named in ``tracks``."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, picture, tracks

from mcp_kdenlive.text import title_clip

ROW = 3


def example(out: Path) -> dict:
    name = title_clip("Sample Name", "Arial", 64, out / "titles", FPS, clip_id="name", box=(160, 860, 900, 90))
    bar = picture(out, "bar", (900, 110), "#1d3557", stripes=False)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "bg", "source": "color:#303030", "track": "V1", "start": 0, "duration": "5s"},
        {"component": "lower_third", "id": "lt1", "start": "0.5s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": name["source"], "bar_source": bar}}]}}
