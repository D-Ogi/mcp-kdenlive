"""Colour clips: ``{"source": "color:#rrggbb"}`` (or ``#rrggbbaa``) as a clip source.

- ``validate``: the text after ``color:`` must be 6 or 8 hex digits after ``#`` (problem
  ``bad_color``); a colour clip is a picture (no sound, not on an audio track).
- ``MemoryBackend`` keeps the source text as it is.
- The preview gives MLT's ``color`` producer (``resource`` ``0xrrggbbaa``).
- ``KdenliveBackend`` makes a Kdenlive colour clip in the bin (``create_color_clip``, scripting 2);
  a client without it gets a PNG of the colour at the frame size in the toolset's work folder
  (``colour_rrggbbaa.png``), imported as a picture.
- ``colour_key`` reads all these forms (the spec text, MLT's ``0xrrggbbaa`` and the PNG name) as one
  ``#rrggbbaa`` value, so a colour clip read back from Kdenlive is the same source.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePath
from typing import Any

from .spec import Problem

PREFIX = "color:"
_HEX = re.compile(r"^#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$")
_MLT = re.compile(r"^0x([0-9a-fA-F]{8})$")
_PNG = re.compile(r"^colour_([0-9a-f]{8})\.png$")


def is_colour(source: Any) -> bool:
    """True for a spec source that names a colour (``color:...``), valid or not."""
    return isinstance(source, str) and source.strip().lower().startswith(PREFIX)


def colour_key(source: Any) -> str | None:
    """``#rrggbbaa`` (lower case) for ``color:#rrggbb[aa]``, MLT's ``0xrrggbbaa`` and a colour PNG of
    ``colour_png``; None for anything else."""
    if not isinstance(source, str):
        return None
    s = source.strip()
    if s.lower().startswith(PREFIX):
        m = _HEX.match(s[len(PREFIX):].strip())
        return f"#{m.group(1).lower()}{(m.group(2) or 'ff').lower()}" if m else None
    m = _MLT.match(s)
    if m:
        return f"#{m.group(1).lower()}"
    m = _PNG.match(PurePath(s.replace("\\", "/")).name)
    return f"#{m.group(1)}" if m else None


def colour_problem(source: Any, where: str) -> Problem | None:
    """``bad_color`` for a ``color:`` source that is not ``#rrggbb`` or ``#rrggbbaa``."""
    if is_colour(source) and colour_key(source) is None:
        return Problem("bad_color", where, f"{source!r} is not a colour: after 'color:' write # and 6 hex digits "
                       "(or 8 with alpha)", f"Set {where} to a colour such as \"color:#000000\".")
    return None


def mlt_colour(source: str) -> str:
    """MLT's form of the colour: ``0xrrggbbaa``."""
    return "0x" + colour_key(source)[1:]


def kdenlive_colour(source: str) -> str:
    """The form ``create_color_clip`` takes: ``#rrggbbaa`` (CSS order, as the fork reads 8 digits)."""
    return colour_key(source)


def colour_png(source: str, frame_size: tuple[int, int], folder: str | Path | None = None) -> Path:
    """A PNG of the colour at the frame size in the toolset's work folder (``colours``), for a client
    without ``create_color_clip``. The file name holds the colour, so ``colour_key`` reads it back."""
    from PIL import Image

    from ..melt_paths import work_dir
    key = colour_key(source)
    out = work_dir(folder) / "colours"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"colour_{key[1:]}.png"
    w, h = int(frame_size[0]), int(frame_size[1])
    if not path.exists() or Image.open(path).size != (w, h):
        rgba = tuple(int(key[i:i + 2], 16) for i in (1, 3, 5, 7))
        Image.new("RGBA", (w, h), rgba).save(path)
    return path


__all__ = ["PREFIX", "colour_key", "colour_png", "colour_problem", "is_colour", "kdenlive_colour", "mlt_colour"]
