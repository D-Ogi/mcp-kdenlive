"""Element 50, layout checks and errors with a fix hint: ``checks.preflight`` runs every check and ends
with "ready" or "not ready"; every problem has a fix line."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.checks import preflight
from mcp_kdenlive.text import title_clip

ROW = 50


def example(out: Path) -> dict:
    title = title_clip("NOVA", "Arial", 140, out / "titles", FPS, clip_id="title", start=0, duration="3s")
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#0b0c10", "track": "V1", "start": 0, "duration": "3s"}, title]}}


def check(out: Path, ex: dict) -> list[str]:
    ready = preflight(ex["spec"], FPS, out_dir=out / "pf")
    moved = dict(ex["spec"], clips=[ex["spec"]["clips"][0], dict(ex["spec"]["clips"][1], animate=[
        {"property": "x", "keyframes": [{"at": 0, "value": 1500}]}])])
    not_ready = preflight(moved, FPS, out_dir=out / "pf2")
    failed = [] if ready.ready else [f"the centred title is not ready: {ready.summary}"]
    if not_ready.ready or not all(p.fix for p in not_ready.errors + not_ready.warnings):
        failed.append(f"a title moved out of frame passed: {not_ready.summary}")
    return failed
