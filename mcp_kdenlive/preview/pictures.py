"""Pictures that MLT's transform draws faded, with rows lost, or not at all (E17 i).

A clip with motion (``animate``: x, y, scale, opacity) is drawn by the ``qtblend`` filter, in the
preview and in Kdenlive (its Transform effect). When the picture is drawn smaller than its own pixels,
qtblend first asks the producer for a smaller copy, in steps of 0.85 (``adjust_mlt_mipmap_size``,
``MLT_QT_MIPMAP_STEP`` in mlt ``modules/qt``). Measured with melt 7.42 on 2026-12-07 in a 480 x 270
frame: a copy 7 px or less on its short side is drawn faded, with rows lost, or not at all (300 x 6
at scale 0.5, copy 255 x 5: nothing; 300 x 8, copy 255 x 7: peak 78 of 255; 300 x 12 at 0.3, copy
157 x 6: 3 rows of the 6 it should have); at 300 x 10 (copy 255 x 9) it is drawn, and a picture that is
not shrunk is drawn even at 3 px. Not found: which step after the shrink loses it. The preview's size
has no part in it. Kdenlive's Transform is the same filter, so the film probably shows the same; that
is LIVE_TEST row 73, not yet run.
"""

from __future__ import annotations

import math
from pathlib import Path

from ..edit.spec import DEFAULT_FRAME_SIZE, Problem

MIPMAP_STEP = 0.85
FADES_AT = 7  # px: a copy this small or smaller on its short side fades or is not drawn


def asked_size(picture: tuple[int, int], frame: tuple[int, int], scale: float) -> tuple[int, int]:
    """The copy of ``picture`` (w, h) qtblend asks for when the clip is at ``scale`` in ``frame``."""
    w, h = picture
    fw, fh = frame
    target = fw * scale / w if w / h >= fw / fh else fh * scale / h
    m = 1.0
    while m * MIPMAP_STEP >= target and m > 0.001:
        m *= MIPMAP_STEP
    if m >= 1.0:
        return w, h
    return max(1, math.floor(w * m + 0.5)), max(1, math.floor(h * m + 0.5))  # qRound, not round half even


def thin_pictures(spec: dict, fps: float, context: dict | None = None,
                  frame_size: tuple[int, int] | None = None) -> list[Problem]:
    """``thin_picture`` for each picture clip with motion whose copy qtblend draws faded or loses."""
    from PIL import Image

    from ..edit.animate import track_keys
    from ..edit.spec import SpecError, normalize
    from ..edit.validate import source_kind
    size = tuple(frame_size or spec.get("frame_size") or DEFAULT_FRAME_SIZE)
    try:
        doc = normalize(spec, fps, context, size)
    except (SpecError, ValueError):
        return []
    out = []
    for c in doc["clips"]:
        src = str(c.get("source", ""))
        if not c.get("animate") or source_kind(src) != "image" or Path(src).suffix.lower() in (
                ".kdenlivetitle", ".json", ".rawr", ".svg") or not Path(src).is_file():
            continue
        try:
            with Image.open(src) as im:
                picture = im.size
        except OSError:
            continue
        scales = [float(k.value) for t in c["animate"] if t.get("property") == "scale" for k in track_keys(t, fps)]
        s = min([v for v in scales if v > 0] or [1.0])
        aw, ah = asked_size(picture, size, s)
        if min(aw, ah) <= FADES_AT and (aw, ah) != picture:
            fit = min(size[0] / picture[0], size[1] / picture[1])
            drawn = (picture[0] * fit * s, picture[1] * fit * s)
            w = f"clip '{c['id']}'"
            out.append(Problem("thin_picture", w, f"the picture {picture[0]} x {picture[1]} px is drawn "
                               f"{drawn[0]:.0f} x {drawn[1]:.1f} px at scale {s:g}; the transform (qtblend, which "
                               f"Kdenlive's Transform also is) first shrinks it to {aw} x {ah} px, and a copy that "
                               "small is drawn faded, with rows lost, or not at all",
                               f"Draw the picture of {w} at the size it shows (about {drawn[0]:.0f} x "
                               f"{max(1.0, drawn[1]):.0f} px) and keep scale 1, or draw the line as a vector "
                               "(vector.underline) or a colour clip."))
    return out


__all__ = ["FADES_AT", "asked_size", "thin_pictures"]
