"""Element 13, grading, blur and grain on footage: ``effects`` with friendly names; grain and
vignette are shader overlays on a track above (``shaders.generator_clip``, element 38)."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, footage, tracks

ROW = 13


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "graded", "source": footage(out), "track": "V1", "start": 0, "duration": "3s", "effects": [
            {"id": "warm", "effect": "tint", "params": {"white": "#ffe0b0", "amount": 0.4}},
            {"id": "muted", "effect": "saturation", "params": {"amount": 0.6}},
            {"id": "soft", "effect": "blur", "params": {"radius": 2},
             "animate": [{"property": "radius", "from": 8, "to": 0, "duration": "0.6s"}]}]}]}}
