"""Element 48, frame grabs and a contact sheet: ``preview.render_frames`` for single frames,
``preview.spec_sheet`` for the preview video with contact and cut sheets (``checks.contact_sheet``
reads any video)."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.preview import spec_sheet

ROW = 48


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "a", "source": "color:#ff595e", "track": "V1", "start": 0, "duration": 25},
        {"id": "b", "source": "color:#1982c4", "track": "V1", "start": 25, "duration": 25}]}}


def check(out: Path, ex: dict) -> list[str]:
    sheet = spec_sheet(ex["spec"], out / "sheet", FPS, count=4, scale=0.25)
    return [] if Path(sheet.contact).is_file() and sheet.cuts and Path(sheet.cuts).is_file() else [str(sheet)]
