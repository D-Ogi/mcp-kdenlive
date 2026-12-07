"""Element 38, grain and a light sweep: generator overlays with their own alpha on tracks above the
picture."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

from mcp_kdenlive.shaders.library import generator_clip

ROW = 38


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "shot", "source": footage(out), "track": "V1", "start": 0, "duration": "3s"},
        generator_clip("film_grain", "grain", "V2", 0, "3s", out_dir=out / "shaders"),
        generator_clip("light_sweep", "sweep", "V3", "0.5s", "2s", out_dir=out / "shaders")]}}
