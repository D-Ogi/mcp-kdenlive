"""Element 52, the keyframe sheet and motion paths: ``checks.motion_strip`` shows a span of a video as
a strip of frames (here the preview video of the spec)."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.checks import motion_strip
from mcp_kdenlive.preview import render_video

ROW = 52


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#14213d", "track": "V1", "start": 0, "duration": 50},
        {"id": "dot", "source": "color:#fca311", "track": "V2", "start": 0, "duration": 50, "animate": [
            {"property": "scale", "keyframes": [{"at": 0, "value": 0.15}]},
            {"property": "x", "from": -700, "to": 700, "duration": 50, "ease": "power2.inOut"}]}]}}


def check(out: Path, ex: dict) -> list[str]:
    video = out / "motion.mp4"
    render_video(ex["spec"], video, FPS, scale=0.25)
    strip = motion_strip(video, 0, 49, count=6, width=960, out_dir=out / "strip")
    return [] if Path(strip.path).is_file() and len(strip.frames) == 6 else [str(strip)]
