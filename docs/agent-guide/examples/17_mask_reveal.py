"""Element 17, a reveal through a mask: an animated ``mask`` effect (a circle growing from the
centre, an iris); ``crop`` takes sides in pixels."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

ROW = 17


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#000000", "track": "V1", "start": 0, "duration": "3s"},
        {"id": "reveal", "source": footage(out), "track": "V2", "start": 0, "duration": "3s", "effects": [
            {"id": "iris", "effect": "mask", "params": {"shape": "circle", "cx": 960, "cy": 540, "r": 0,
                                                       "feather": 20},
             "animate": [{"property": "r", "from": 0, "to": 1110, "duration": "1.2s", "ease": "power2.inOut"}]}]}]}}
