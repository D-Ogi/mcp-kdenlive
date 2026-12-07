"""How the text reads on a phone: ``phone_sheet(specs, fps, out_dir)`` (task 16C).

For each spec (a dict ``{name: spec}`` covers every variant in one call) the preview renders the
middle of each title's fully visible stretch at ``width`` pixels wide (default 360, a phone
held upright, about the width a phone shows a 9:16 film at). Each tile is labelled with the
title and its text height in those pixels: the font's pixel size times the preview scale times
the clip's own scale on that frame. Text under ``min_px`` (default 14 px, ``variants.MIN_PHONE_PX``)
is marked in red and listed as ``text_too_small_on_phone``. A spec without titles gets one tile of
its middle frame.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import DEFAULT_FRAME_SIZE, Problem, normalize


@dataclass
class PhoneSheet:
    """One PNG per variant, the problems (``where`` names the variant) and a one-line summary."""

    paths: dict[str, str]
    problems: list[Problem] = field(default_factory=list)
    text_px: dict[str, dict[str, float]] = field(default_factory=dict)
    summary: str = ""


def clip_scale_at(clip: dict, frame: int, fps: float, size: tuple[int, int]) -> float:
    """The clip's own scale on a timeline frame (1: as drawn in the title). A clip with a ``content``
    box samples as that box, so its size is divided by the box, not by the frame: dividing by the
    frame made the text height grow with the square of the font size."""
    from .motion import _samples
    s = next((x for x in _samples(clip, fps, size) if x.frame == frame), None)
    if s is None:
        return 1.0
    content = clip.get("content") or {}
    base = float(content.get("w") or 0) or float(size[0])
    return s.w / base


def phone_sheet(specs: dict | dict[str, dict], fps: float, out_dir: str | Path, context: dict | None = None,
                width: int = 360, min_px: float | None = None, columns: int = 4, melt: Any = None) -> PhoneSheet:
    from PIL import Image, ImageDraw

    from ..preview import render_frames
    from ..variants import MIN_PHONE_PX
    from .preflight import _held_middle, _titles
    from .sheets import _font
    min_px = MIN_PHONE_PX if min_px is None else min_px
    if "clips" in specs and "tracks" in specs:
        specs = {"film": specs}
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    result = PhoneSheet({})
    for name, spec in specs.items():
        doc = normalize(spec, fps, context, tuple(spec.get("frame_size") or DEFAULT_FRAME_SIZE))
        size = tuple(doc["frame_size"])
        scale = width / size[0]
        titles = _titles(doc)
        wanted: list[tuple[int, str, float | None]] = []
        for c, look in titles:
            f = _held_middle(c, fps)
            clip_scale = clip_scale_at(c, f, fps, size)
            px = look.size * size[1] / look.frame_size[1] * clip_scale * scale
            wanted.append((f, c["id"], px))
            result.text_px.setdefault(name, {})[c["id"]] = round(px, 1)
            if px < min_px:
                result.problems.append(Problem(
                    "text_too_small_on_phone", f"{name}: clip '{c['id']}'",
                    f"the text '{look.text[:40]}' is {px:.1f} px high in a {width} px wide preview (minimum {min_px:g})",
                    f"Make the text of '{c['id']}' at least {min_px / scale / clip_scale:.0f} px in the "
                    f"{size[0]} x {size[1]} frame, or shorten it so it can be larger."))
        if not wanted:
            end = max((c["start"] + c["duration"] for c in doc["clips"]), default=1)
            wanted = [(end // 2, "middle", None)]
        frames = render_frames(spec, sorted({f for f, _, _ in wanted}), folder / f"{name}_frames", fps, context,
                               size, scale=scale, melt=melt)
        tw, th = round(size[0] * scale), round(size[1] * scale)
        label_h = 34
        cols = min(columns, len(wanted))
        rows = -(-len(wanted) // cols)
        sheet = Image.new("RGB", (cols * tw, rows * (th + label_h)), (24, 24, 24))
        draw = ImageDraw.Draw(sheet)
        font = _font(13)
        for i, (f, cid, px) in enumerate(wanted):
            x, y = (i % cols) * tw, (i // cols) * (th + label_h)
            if f in frames.paths:
                sheet.paste(Image.open(frames.paths[f]).convert("RGB").resize((tw, th)), (x, y))
            small = px is not None and px < min_px
            text = f"{cid} f{f}" + (f": {px:.1f} px" if px is not None else ": no text")
            draw.text((x + 4, y + th + 4), text + ("  TOO SMALL" if small else ""), font=font,
                      fill=(255, 80, 80) if small else (230, 230, 230))
        path = folder / f"phone_{name}.png"
        sheet.save(path)
        result.paths[name] = str(path)
    n = len(result.problems)
    result.summary = (f"{len(result.paths)} sheet(s) at {width} px wide; "
                      + ("all text readable." if not n else f"{n} text(s) under {min_px:g} px."))
    return result


__all__ = ["PhoneSheet", "clip_scale_at", "phone_sheet"]
