"""Element 29, picture in picture: a second clip on a higher track, placed with ``x``, ``y`` and
``scale`` in pixels."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

ROW = 29
PART = "no ready-made layouts (split screen, grid)"


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "main", "source": footage(out), "track": "V1", "start": 0, "duration": "3s"},
        {"id": "inset", "source": footage(out, "bars", pattern="smptebars"), "track": "V2", "start": 0,
         "duration": "3s", "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.3}]},
                                       {"property": "x", "keyframes": [{"at": 0, "value": 600}]},
                                       {"property": "y", "keyframes": [{"at": 0, "value": -300}]}]}]}}
