"""Element 28, lower third and card: the components ``lower_third`` and ``title_card``. The bar
picture has the frame size, with the bar lower left; the name's title box lies inside the bar."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, bar, ink_box, tracks

from mcp_kdenlive.text import title_clip

ROW = 28
BAR = (120, 830, 1000, 130)  # x, y, w, h in the 1920x1080 frame
SETTLED = round(4.5 * FPS)  # the mount starts at 3 s; bar and name have settled 0.45 s later


def example(out: Path) -> dict:
    name = title_clip("NOVA", "Arial", 60, out / "titles", FPS, clip_id="name", box=(160, 850, 920, 90))
    card = title_clip("CHAPTER ONE", "Arial", 120, out / "titles", FPS, clip_id="card")
    return {"spec": {"frame_size": list(SIZE), "tracks": tracks("V1", "V2", "V3"), "clips": [
        {"id": "bg", "source": "color:#264653", "track": "V1", "start": 0, "duration": "8s"},
        {"component": "title_card", "id": "chapter", "start": 0, "tracks": {"title": "V2"},
         "values": {"source": card["source"], "hold": "1.5s", "entrance": "fade"}},
        {"component": "lower_third", "id": "who", "start": "3s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": name["source"], "bar_source": bar(out, "bar", BAR, "#2a9d8f"),
                    "side": "left"}}]}}


def check(out: Path, ex: dict) -> list[str]:
    """On a drawn frame the name's ink (white) lies inside the bar's ink (teal), and the bar is lower left."""
    from mcp_kdenlive.preview import render_frames
    png = render_frames(ex["spec"], [SETTLED], out / "check", FPS, scale=0.5).paths[SETTLED]
    teal = ink_box(png, lambda r, g, b: (abs(r - 42) < 25) & (abs(g - 157) < 25) & (abs(b - 143) < 25))
    name = ink_box(png, lambda r, g, b: (r > 200) & (g > 200) & (b > 200))
    if teal is None or name is None:
        return [f"on frame {SETTLED} the bar is {teal} and the name is {name}"]
    w, h = SIZE[0] / 2, SIZE[1] / 2
    failed = []
    if not (teal[0] <= name[0] and teal[1] <= name[1] and name[2] <= teal[2] and name[3] <= teal[3]):
        failed.append(f"the name's ink {name} is not inside the bar's ink {teal} (half-size frame)")
    if not (teal[2] < w * 0.65 and teal[1] > h * 0.7):
        failed.append(f"the bar {teal} is not lower left in the {w:g}x{h:g} frame")
    return failed
