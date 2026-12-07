"""Element 3, a sub-composition mounted in a scene: a component mount in ``clips`` expands to its
clips on the tracks named in ``tracks``. ``lower_third`` as it comes: without ``bar_source`` its bar
is a colour clip (``bar_color``) cut to a box in the lower left by a rect mask, sized for the frame."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, ink_box, tracks

from mcp_kdenlive.text import title_clip

ROW = 3
SETTLED = round(1.0 * FPS)  # the mount starts at 0.5 s; bar and name have settled 0.45 s later


def example(out: Path) -> dict:
    name = title_clip("NIGHT DRIVE", "Arial", 64, out / "titles", FPS, clip_id="name", box=(160, 850, 920, 90))
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "bg", "source": "color:#303030", "track": "V1", "start": 0, "duration": "5s"},
        {"component": "lower_third", "id": "lt1", "start": "0.5s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": name["source"], "bar_color": "#1d3557"}}]}}


def check(out: Path, ex: dict) -> list[str]:
    """On a drawn frame the name's ink (white) lies inside the bar's ink (dark blue), lower left."""
    from mcp_kdenlive.preview import render_frames
    png = render_frames(ex["spec"], [SETTLED], out / "check", FPS, scale=0.5).paths[SETTLED]
    blue = ink_box(png, lambda r, g, b: (abs(r - 29) < 20) & (abs(g - 53) < 20) & (abs(b - 87) < 20))
    name = ink_box(png, lambda r, g, b: (r > 200) & (g > 200) & (b > 200))
    if blue is None or name is None:
        return [f"on frame {SETTLED} the bar is {blue} and the name is {name}"]
    w, h = SIZE[0] / 2, SIZE[1] / 2
    failed = []
    if not (blue[0] <= name[0] and blue[1] <= name[1] and name[2] <= blue[2] and name[3] <= blue[3]):
        failed.append(f"the name's ink {name} is not inside the bar's ink {blue} (half-size frame)")
    if not (blue[2] < w * 0.65 and blue[1] > h * 0.7):
        failed.append(f"the bar {blue} is not lower left in the {w:g}x{h:g} frame")
    return failed
