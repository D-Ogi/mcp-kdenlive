"""Element 44, a sound on an event frame: ``audio_analysis.hit_start_frame`` gives the start so the
sound's peak lands on the frame."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, hit, tracks

from mcp_kdenlive.audio_analysis import hit_start_frame

ROW = 44
EVENT = 50  # the frame the cut lands on


def example(out: Path) -> dict:
    sfx = hit(out)
    start = hit_start_frame(sfx, EVENT, FPS)
    return {"start": start, "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"), "clips": [
        {"id": "a", "source": "color:#335c67", "track": "V1", "start": 0, "duration": EVENT},
        {"id": "b", "source": "color:#e09f3e", "track": "V1", "start": EVENT, "duration": 50},
        {"id": "whoosh", "source": sfx, "track": "A1", "start": start, "duration": 20}]}}


def check(out: Path, ex: dict) -> list[str]:
    return [] if ex["start"] == EVENT - 5 else [f"the peak at 0.2 s should start the sound at {EVENT - 5}, "
                                                f"not {ex['start']}"]
