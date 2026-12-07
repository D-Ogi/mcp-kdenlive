"""Element 51, motion assertions: ``checks.check_motion`` (or the spec's ``"assertions"``):
``before``, ``staysInFrame``, ``endsBy``, ``onBeat`` ..."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.checks import check_motion

ROW = 51
ASSERTIONS = [{"kind": "before", "a": "first", "b": "second"},
              {"kind": "staysInFrame", "clip": "second"},
              {"kind": "endsBy", "clip": "second", "by": "3s"}]


def example(out: Path) -> dict:
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2"), "assertions": ASSERTIONS, "clips": [
        {"id": "first", "source": "color:#3a86ff", "track": "V1", "start": 0, "duration": "3s"},
        {"id": "second", "source": "color:#ffbe0b", "track": "V2", "start": "0.5s", "duration": "2s", "animate": [
            {"property": "scale", "keyframes": [{"at": 0, "value": 0.3}]},
            {"property": "x", "from": -300, "to": 300, "duration": "2s", "ease": "sine.inOut"}]}]}}


def check(out: Path, ex: dict) -> list[str]:
    problems = check_motion(ex["spec"], ASSERTIONS, FPS)
    late = check_motion(ex["spec"], [{"kind": "endsBy", "clip": "second", "by": "1s"}], FPS)
    return [f"{p.code}: {p.message}" for p in problems] + ([] if late else ["endsBy 1s passed for a clip ending at 2.5 s"])
