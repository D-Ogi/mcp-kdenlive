"""Element 4, typed variables with a value per use: the same component twice with other values; a
value outside the variable's type is a problem with a fix line."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.edit import validate
from mcp_kdenlive.text import title_clip

ROW = 4


def example(out: Path) -> dict:
    title = title_clip("NIGHT DRIVE", "Arial", 110, out / "titles", FPS, clip_id="t")
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#101820", "track": "V1", "start": 0, "duration": "6s"},
        {"component": "title_card", "id": "card1", "start": 0, "tracks": {"title": "V2"},
         "values": {"source": title["source"], "hold": "1s", "entrance": "rise"}},
        {"component": "title_card", "id": "card2", "start": "3s", "tracks": {"title": "V2"},
         "values": {"source": title["source"], "hold": "1.5s", "entrance": "zoom"}}]}}


def check(out: Path, ex: dict) -> list[str]:
    wrong = dict(ex["spec"], clips=[dict(c, values=dict(c["values"], entrance="spin")) if c["id"] == "card1" else c
                                    for c in ex["spec"]["clips"]])
    problems = validate(wrong, FPS)
    if not problems or not all(p.fix for p in problems):
        return [f"an enum value outside the options gave {problems}"]
    return []
