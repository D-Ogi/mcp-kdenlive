"""Element 19, springs: ``"ease": "spring(damping, frequency)"``, baked to one key per frame."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

ROW = 19


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "clips": [
        {"id": "bg", "source": "color:#1b1b1e", "track": "V1", "start": 0, "duration": "3s"},
        {"id": "pop", "source": "color:#f4d35e", "track": "V2", "start": 0, "duration": "3s", "animate": [
            {"property": "scale", "from": 0.1, "to": 0.4, "duration": "1.2s", "ease": "spring(0.35,2)"}]}]}}
