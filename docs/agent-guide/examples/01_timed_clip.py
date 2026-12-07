"""Element 1, a clip with a start and a duration: a clip in ``clips``. Times are frames, seconds
("2s") or a timecode; ``end`` may stand in for ``duration``."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 1


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "first", "source": "color:#203040", "track": "V1", "start": 0, "duration": "2s"},
        {"id": "second", "source": "color:#604020", "track": "V1", "start": "2s", "end": "3.5s"}]}}
