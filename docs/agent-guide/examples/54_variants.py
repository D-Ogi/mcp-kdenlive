"""Element 54, variants: ``variants.reframe`` makes the 9:16 (or square) version of a spec; titles
are laid out again."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, footage, tracks

from mcp_kdenlive.text import title_clip
from mcp_kdenlive.variants import reframe

ROW = 54
PART = "variants through variable values"


def example(out: Path) -> dict:
    title = title_clip("NIGHT DRIVE", "Arial", 120, out / "titles", FPS, clip_id="title", start=0, duration="3s")
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "shot", "source": footage(out), "track": "V1", "start": 0, "duration": "3s", "focus": [0.6, 0.5]},
        title]}}


def check(out: Path, ex: dict) -> list[str]:
    tall = reframe(ex["spec"], (1080, 1920), fps=FPS, out_dir=out / "tall")
    return [f"{p.code}: {p.message}" for p in tall.problems] + (
        [] if tall.spec.get("frame_size") == [1080, 1920] else [f"frame size {tall.spec.get('frame_size')}"])
