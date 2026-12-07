"""Element 22, a title that enters word by word: ``text.kinetic_text`` writes one title clip per
word (``mode="titles"``) on its own tracks, or one animated ``.ass`` file for letters."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.text import kinetic_text

ROW = 22


def example(out: Path) -> dict:
    kt = kinetic_text("NIGHT DRIVE TONIGHT", "Arial", 120, (160, 400, 1600, 280), out / "kinetic", FPS,
                      start="0.2s", by="word", entrance="fade_up", exit="fade_out", stagger="0.2s", hold="1s",
                      mode="titles", frame_size=SIZE)
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", *kt.tracks), "clips": [
        {"id": "bg", "source": "color:#111111", "track": "V1", "start": 0, "duration": kt.duration + 10},
        *kt.clips]}}
