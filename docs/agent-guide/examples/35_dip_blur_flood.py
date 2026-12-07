"""Element 35, transitions with a cause: ``dip_cut``, ``blur_swap`` and ``colour_flood``."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, footage, tracks

from mcp_kdenlive.edit.recipes import blur_swap, colour_flood, dip_cut

ROW = 35


def example(out: Path) -> dict:
    shot = footage(out)
    first = dip_cut({"id": "first", "source": shot, "track": "V1", "start": 0, "duration": 50}, FPS)
    a, b = blur_swap({"id": "a", "source": shot, "track": "V1", "start": 50, "duration": 50, "in": 10},
                     {"id": "b", "source": shot, "track": "V2", "start": 90, "duration": 50, "in": 30}, FPS)
    flood = colour_flood("#e63946", "flood", "V3", 130, 20, out / "flood", FPS)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [first, a, b, flood]}}
