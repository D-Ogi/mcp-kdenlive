"""Element 25, fitting text to a width: ``text.fit_size`` gives the largest size that fits, then
``title_clip`` writes the title at that size."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.text import fit_size, measure, title_clip

ROW = 25
TEXT = "A HEADLINE THAT FILLS THE SAFE WIDTH"
WIDTH = SIZE[0] * 0.8


def example(out: Path) -> dict:
    fit = fit_size(TEXT, "Arial", WIDTH, 200)
    title = title_clip(TEXT, "Arial", fit.size_px, out / "titles", FPS, clip_id="headline", start=0, duration="3s")
    return {"fit": fit, "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#0d1b2a", "track": "V1", "start": 0, "duration": "3s"}, title]}}


def check(out: Path, ex: dict) -> list[str]:
    fit = ex["fit"]
    width = measure(TEXT, "Arial", fit.size_px).width
    wider = measure(TEXT, "Arial", fit.size_px + 2).width
    return [] if width <= WIDTH < wider + 1 or fit.size_px >= 200 else [f"size {fit.size_px}: width {width}"]
