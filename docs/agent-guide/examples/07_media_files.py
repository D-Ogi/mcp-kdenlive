"""Element 7, video, picture and sound files: each is a clip whose ``source`` is the file."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, picture, tone, tracks

ROW = 7


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "A1"), "clips": [
        {"id": "video", "source": footage(out), "track": "V1", "start": 0, "duration": "3s"},
        {"id": "still", "source": picture(out), "track": "V2", "start": "1s", "duration": "2s",
         "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.4}]}]},
        {"id": "music", "source": tone(out), "track": "A1", "start": 0, "duration": "3s"}]}}
