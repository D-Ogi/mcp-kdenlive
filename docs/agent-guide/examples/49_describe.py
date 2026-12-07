"""Element 49, the clip list with times: ``describe(backend)`` returns the timeline as an edit spec;
applied again it changes nothing."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe

ROW = 49


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "a", "source": "color:#6a4c93", "track": "V1", "start": 0, "duration": 40},
        {"id": "b", "source": "color:#8ac926", "track": "V2", "start": 10, "duration": 20}]}}


def check(out: Path, ex: dict) -> list[str]:
    b = MemoryBackend(fps=FPS)
    apply_edit(b, ex["spec"], FPS)
    listed = {c["id"]: (c["track"], c["start"], c["duration"]) for c in describe(b)["clips"]}
    want = {"a": ("V1", 0, 40), "b": ("V2", 10, 20)}
    again = apply_edit(b, describe(b), FPS, dry_run=True)
    return ([] if listed == want else [f"describe gave {listed}"]) + ([] if not again.operations else
                                                                     [f"describe applied again: {again.summary}"])
