"""Element 10, volume and fades at the edges: ``volume`` in dB, ``fade_in`` and ``fade_out``."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tone, tracks

ROW = 10


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"), "clips": [
        {"id": "bg", "source": "color:#202020", "track": "V1", "start": 0, "duration": "4s"},
        {"id": "music", "source": tone(out), "track": "A1", "start": 0, "duration": "4s", "volume": -6,
         "fade_in": "0.5s", "fade_out": "1s"}]}}
