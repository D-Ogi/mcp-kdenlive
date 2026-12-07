"""Element 8, constant speed: ``speed`` on the clip (2 plays twice as fast)."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

ROW = 8


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "fast", "source": footage(out), "track": "V1", "start": 0, "duration": "2s", "speed": 2}]}}
