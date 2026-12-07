"""Element 11, a volume envelope: ``animate`` on ``volume`` in dB; ``edit.sound.duck`` makes one that
dips under voice ranges."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tone, tracks

from mcp_kdenlive.edit.sound import duck

ROW = 11


def example(out: Path) -> dict:
    voice = [{"id": "line", "start": 25, "duration": 50}]
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"), "clips": [
        {"id": "bg", "source": "color:#202020", "track": "V1", "start": 0, "duration": "4s"},
        {"id": "music", "source": tone(out), "track": "A1", "start": 0, "duration": "4s",
         "animate": [duck(voice, FPS, music_start=0, music_duration=100)]}]}}
