"""Element 9, speed that changes over time: ``remap`` keys (timeline time to source time), or a
``speed`` lane made by ``edit.remap.ramp``."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, footage, tracks

from mcp_kdenlive.edit.remap import ramp

ROW = 9


def example(out: Path) -> dict:
    shot = footage(out, seconds=8)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "keys", "source": shot, "track": "V1", "start": 0, "duration": 50,
         "remap": [{"at": 0, "source": 0}, {"at": 25, "source": "2s"}, {"at": 50, "source": "2.5s",
                                                                        "ease": "power2.out"}]},
        {"id": "lane", "source": shot, "track": "V2", "start": 60, "duration": 75, "in": 10,
         "animate": [ramp([(1, 25), (0.25, 25), (2, 25)], FPS)]}]}}
