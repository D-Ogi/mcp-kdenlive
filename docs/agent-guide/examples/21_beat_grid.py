"""Element 21, the beat grid: ``beat:<n>`` positions with a context that holds the tempo (``bpm``,
``beat_offset``); ``edit.frame_of`` gives the frame of any position."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.edit import frame_of

ROW = 21
CONTEXT = {"bpm": 120, "beat_offset": "0.1s"}


def example(out: Path) -> dict:
    return {"context": CONTEXT, "spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "a", "source": "color:#3d405b", "track": "V1", "start": 0, "end": "beat:3"},
        {"id": "b", "source": "color:#e07a5f", "track": "V1", "start": "beat:3", "end": "beat:5"},
        {"id": "c", "source": "color:#81b29a", "track": "V1", "start": "beat:5", "end": "beat:6"}]}}


def check(out: Path, ex: dict) -> list[str]:
    got = frame_of("beat:3", FPS, CONTEXT)  # beat 0 is at 0.1 s: 0.1 s + 3 beats of 0.5 s = 1.6 s
    return [] if got == round(1.6 * FPS) else [f"beat:3 is frame {got}, not {round(1.6 * FPS)}"]
