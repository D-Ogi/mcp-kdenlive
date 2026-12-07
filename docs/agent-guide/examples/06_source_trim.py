"""Element 6, source trim: ``in`` is the first source frame the clip plays."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

ROW = 6


def example(out: Path) -> dict:
    shot = footage(out)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "trimmed", "source": shot, "track": "V1", "start": 0, "duration": "2s", "in": "1.5s"}]}}
