"""Element 33, cut, dissolve, wipe, push: a ``mix`` on the later of two butted clips (dissolve or a
luma wipe), and the ``whip`` recipe for a push."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, footage, tracks

from mcp_kdenlive.edit.recipes import whip

ROW = 33


def example(out: Path) -> dict:
    a = footage(out, "a", seconds=6)
    b = footage(out, "b", seconds=6, pattern="smptebars")
    out_clip = {"id": "c", "source": a, "track": "V2", "start": 150, "duration": 40, "in": 20}
    in_clip = {"id": "d", "source": b, "track": "V3", "start": 190, "duration": 40, "in": 20}
    c, d = whip(out_clip, in_clip, FPS)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "a", "source": a, "track": "V1", "start": 0, "duration": 50, "in": 20},
        {"id": "b", "source": b, "track": "V1", "start": "after:a", "duration": 50, "in": 20,
         "mix": {"duration": "0.5s", "type": "dissolve"}},
        {"id": "w", "source": a, "track": "V1", "start": "after:b", "duration": 50, "in": 40,
         "mix": {"duration": 12, "type": "linear_x", "softness": 0.2}},
        c, d]}}
