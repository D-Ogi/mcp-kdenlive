"""Element 5, relative starts: ``after:``, ``with:`` and ``marker:`` positions, with an offset."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 5


def example(out: Path) -> dict:
    return {"context": {"markers": [{"label": "drop", "at": 100}]},
            "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
                {"id": "intro", "source": "color:#22223b", "track": "V1", "start": 0, "duration": "2s"},
                {"id": "next", "source": "color:#4a4e69", "track": "V1", "start": "after:intro+0.5s",
                 "duration": "1s"},
                {"id": "badge", "source": "color:#c9ada7", "track": "V2", "start": "with:next", "duration": 20,
                 "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.3}]}]},
                {"id": "drop", "source": "color:#f2e9e4", "track": "V1", "start": "marker:drop", "duration": 25}]}}
