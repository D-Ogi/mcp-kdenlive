"""Element 12, linked picture and sound: a video with sound on a video track gets its sound part on
the mirror audio track (``<id>.audio`` in ``describe``)."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage_with_sound, tracks

ROW = 12


def example(out: Path) -> dict:
    talk = footage_with_sound(out)
    return {"audio_sources": [talk],
            "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"), "clips": [
                {"id": "talk", "source": talk, "track": "V1", "start": 0, "duration": "3s", "volume": -3}]}}


def check(out: Path, ex: dict) -> list[str]:
    from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe
    b = MemoryBackend(fps=25, audio_sources=set(ex["audio_sources"]))
    apply_edit(b, ex["spec"], 25)
    parts = [c for c in describe(b)["clips"] if c.get("partner_of") == "talk"]
    return [] if parts and parts[0]["track"] == "A1" else [f"no sound part on A1: {describe(b)['clips']}"]
