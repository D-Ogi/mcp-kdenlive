"""Element 37, a shader background: ``shaders.generator_clip`` (``gradient_drift``, ``soft_noise``,
``dots_grid``) is a clip a shader draws."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

from mcp_kdenlive.shaders.library import generator_clip

ROW = 37


def example(out: Path) -> dict:
    bg = generator_clip("gradient_drift", "bg", "V1", 0, "3s", {"color_a": "#102040"}, out_dir=out / "shaders")
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [bg]}}
