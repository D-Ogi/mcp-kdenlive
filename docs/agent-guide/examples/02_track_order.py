"""Element 2, lanes and drawing order: ``tracks`` bottom first; a clip on V2 is drawn over V1."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 2


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "below", "source": "color:#1d3557", "track": "V1", "start": 0, "duration": 75},
        {"id": "above", "source": "color:#e63946", "track": "V2", "start": 0, "duration": 75,
         "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.5}]}]}]}}
