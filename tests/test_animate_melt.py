"""Check compiled animation strings against the real MLT (melt 7.42).

Renders a white ``color:`` producer with a ``qtblend`` filter whose ``rect`` opacity comes
from ``compile_transform``, writes RGBA PNG frames, and compares the alpha of one pixel per
frame with ``ease_value`` within 0.02. Skipped when melt or Pillow is missing.
Set MELT_BIN to use another melt; frames go to EDIT_SPEC_TMP
(default: a folder in the test run's own temp folder, so two runs at once never share it).
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.edit import compile_transform, ease_value  # noqa: E402

MELT = Path(os.environ.get("MELT_BIN", r"F:\CraftRoot\bin\melt.exe"))
TMP = Path(os.environ.get("EDIT_SPEC_TMP", r"F:\kdenlive-work\tmp\edit-spec"))
FPS, FRAMES, SIZE = 25, 24, (1280, 720)

pytestmark = pytest.mark.skipif(not MELT.exists(), reason=f"melt not found at {MELT}")


def render_alpha(rect: str, name: str) -> list[float]:
    image = pytest.importorskip("PIL.Image")
    out = TMP / f"melt-{name}"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    env = dict(os.environ, PATH=str(MELT.parent) + os.pathsep + os.environ.get("PATH", ""))
    cmd = [str(MELT), "-profile", "atsc_720p_25", "color:white", f"out={FRAMES}",
           "-filter", "qtblend", f"rect={rect}",
           "-consumer", f"avformat:{out / 'f%03d.png'}", "vcodec=png", "pix_fmt=rgba", "width=64", "height=36",
           "mlt_image_format=rgba"]
    subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=120, check=True)
    files = sorted(out.glob("f*.png"))
    assert len(files) == FRAMES + 1, f"melt wrote {len(files)} frames"
    return [image.open(f).convert("RGBA").getpixel((32, 18))[3] / 255 for f in files]


@pytest.mark.parametrize("ease", ["power1.in", "power2.out"])
def test_compiled_opacity_matches_melt(ease):
    tracks = [{"property": "opacity", "from": 0, "to": 1, "duration": FRAMES, "ease": ease}]
    rect = compile_transform(tracks, FPS, SIZE).rect
    assert rect == f"0{'d' if ease == 'power1.in' else 'h'}=0 0 1280 720 0;24=0 0 1280 720 1"
    alpha = render_alpha(rect, ease)
    for frame, got in enumerate(alpha):
        assert got == pytest.approx(ease_value(ease, frame / FRAMES), abs=0.02), f"frame {frame}"
