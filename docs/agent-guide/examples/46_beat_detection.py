"""Element 46, beat detection: ``audio_analysis.tempo_map`` finds the grid of a music file and
``spec_context`` turns it into the context of ``beat:`` positions."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, clicks, tracks

from mcp_kdenlive.audio_analysis import spec_context, tempo_map

ROW = 46


def example(out: Path) -> dict:
    song = clicks(out, bpm=120, seconds=16)
    tm = tempo_map(song)
    context = spec_context(song, FPS, tempo_map=tm)
    return {"bpm": tm.meter.bpm, "context": context, "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"),
                                                         "clips": [
        {"id": "a", "source": "color:#22333b", "track": "V1", "start": 0, "end": "beat:4"},
        {"id": "b", "source": "color:#c6ac8f", "track": "V1", "start": "beat:4", "end": "beat:8"},
        {"id": "song", "source": song, "track": "A1", "start": 0, "duration": "4s"}]}}


def check(out: Path, ex: dict) -> list[str]:
    return [] if abs(ex["bpm"] - 120) < 0.5 else [f"found {ex['bpm']} bpm in a 120 bpm click track"]
