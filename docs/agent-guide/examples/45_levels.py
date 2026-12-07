"""Element 45, levels and target loudness: ``audio_analysis.check_levels`` measures LUFS and true
peak and says the gain in dB; ``volume`` applies it."""
from __future__ import annotations

from pathlib import Path

import re

from media import SIZE, tone, tracks

from mcp_kdenlive.audio_analysis import check_levels

ROW = 45


def example(out: Path) -> dict:
    music = tone(out, "quiet", level=0.05)
    problems = check_levels(music, target_lufs=-14)
    gain = next((float(m.group(1)) for p in problems for m in [re.search(r"([+-]?\d+(?:\.\d+)?) dB", p.fix)] if m),
                0.0)
    return {"problems": problems, "spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "A1"), "clips": [
        {"id": "bg", "source": "color:#202020", "track": "V1", "start": 0, "duration": "3s"},
        {"id": "music", "source": music, "track": "A1", "start": 0, "duration": "3s", "volume": round(gain, 1)}]}}


def check(out: Path, ex: dict) -> list[str]:
    problems = ex["problems"]
    if not problems or not all(p.fix for p in problems):
        return [f"a quiet tone at -14 LUFS target gave {problems}"]
    return [] if ex["spec"]["clips"][1]["volume"] > 0 else ["no gain read from the fix line"]
