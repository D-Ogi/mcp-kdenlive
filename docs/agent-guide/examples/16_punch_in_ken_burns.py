"""Element 16, punch-in and Ken Burns: the recipes ``punch_in`` and ``ken_burns``."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, footage, picture, tracks

from mcp_kdenlive.edit.recipes import ken_burns, punch_in

ROW = 16


def example(out: Path) -> dict:
    shot = {"id": "shot", "source": footage(out), "track": "V1", "start": 0, "duration": "3s"}
    still = {"id": "still", "source": picture(out), "track": "V1", "start": "3s", "duration": "3s"}
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        punch_in(shot, "1.5s", FPS, focus=(0.6, 0.4)),
        ken_burns(still, (0, 0, 1920, 1080), (480, 270, 960, 540), FPS)]}}
