"""Edit spec model: field names, time values and the canonical form.

Rules implemented here:

- A spec is a JSON-compatible dict with ``version``, ``fps``, ``tracks``, ``clips`` and
  ``markers``. Field names follow web animation tooling: ``start``, ``duration``,
  ``track``, ``in``, ``speed``.
- ``tracks`` is ordered bottom layer first: index 0 is drawn below index 1.
- A time value is an int (frames) or a string: ``"4s"`` / ``"0.5s"`` (seconds),
  ``"12f"`` or ``"12"`` (frames), ``"00:00:04:00"`` (HH:MM:SS:FF timecode).
  Seconds become frames with half-up rounding, ``floor(seconds * fps + 0.5)`` (the same
  result as JavaScript ``Math.round`` for positive values: 12.5 -> 13), computed on exact
  fractions (``Fraction("0.1") * 25``), so decimal seconds carry no binary float error.
- A float time value is accepted only when it is a whole number (``4.0``).
- Canonical form: every time an int frame count, defaults filled in (``in`` 0,
  ``speed`` 1.0, ``animate`` [], ``managed`` True, marker ``color`` "Purple"), clips sorted by
  (track order, start, id), markers sorted by (at, label). ``describe`` returns this
  form and the planner compares it.
"""

from __future__ import annotations

import copy
import math
import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any

SPEC_VERSION = 1
TRACK_KINDS = ("video", "audio")
DEFAULT_MARKER_COLOR = "Purple"

DEFAULT_FRAME_SIZE = (1920, 1080)

TOP_FIELDS = ("version", "fps", "frame_size", "tracks", "clips", "markers", "components", "mounts", "assertions")
"""``assertions``: motion assertions (``checks.motion``) kept with the spec for ``preflight``; apply
ignores them."""
TRACK_FIELDS = ("id", "kind")
# ``animation`` is read-only: describe returns it, apply ignores it and compiles ``animate``.
CLIP_FIELDS = ("id", "source", "track", "start", "duration", "end", "in", "speed", "remap", "pitch", "animate",
               "animation", "managed", "from", "content", "streams", "partner_of", "effects", "volume", "fade_in",
               "fade_out", "mix",
               "focus")
"""``focus``: ``[x, y]``, the point of the source (fractions, 0 to 1) that ``variants.reframe`` keeps
in view; apply ignores it."""
STREAMS = ("both", "video", "audio")
GROUP_FIELDS = ("group", "start", "stagger")
MARKER_FIELDS = ("at", "label", "color", "managed")
CLIP_REQUIRED = ("id", "source", "track", "start", "duration")
MARKER_REQUIRED = ("at", "label")

_SECONDS_RE = re.compile(r"^(\d+(?:\.\d*)?|\.\d+)s$")
_FRAMES_RE = re.compile(r"^(\d+)f?$")
_TIMECODE_RE = re.compile(r"^(\d+):(\d{1,2}):(\d{1,2})[:;](\d{1,3})$")


@dataclass(frozen=True)
class Problem:
    """One thing wrong with a spec, with a one-sentence fix that names the field to change."""

    code: str
    where: str
    message: str
    fix: str


class SpecError(ValueError):
    """Raised by functions that need a valid spec (``normalize``) when it is not valid."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(f"{p.where}: {p.message}" for p in problems))


class TimeFormatError(ValueError):
    """A time value that cannot be parsed. Converted to a ``Problem`` by callers."""


def exact_fps(fps: float | int | Fraction) -> Fraction:
    """Return fps as an exact fraction (25 -> 25, 29.97 -> 2997/100)."""
    if isinstance(fps, Fraction):
        return fps
    return Fraction(str(fps))


def round_half_up(x: Fraction | int | float) -> int:
    """``floor(x + 0.5)``: half-up rounding, like JavaScript ``Math.round``."""
    return math.floor(Fraction(x) + Fraction(1, 2))


def parse_seconds(value: Any, fps: float | int | Fraction) -> Fraction:
    """Exact seconds of a time value, keeping the sub-frame part of ``"0.213s"``.

    Frame counts and timecode frames are divided by ``fps``. Raise ``TimeFormatError``
    like ``parse_time``.
    """
    rate = exact_fps(fps)
    if isinstance(value, str):
        text = value.strip()
        m = _SECONDS_RE.match(text)
        if m:
            return Fraction(m.group(1))
        m = _TIMECODE_RE.match(text)
        if m:
            h, mi, s, ff = (int(g) for g in m.groups())
            if mi >= 60 or s >= 60:
                raise TimeFormatError(f"{value!r} has minutes or seconds of 60 or more")
            return h * 3600 + mi * 60 + s + Fraction(ff) / rate
    return Fraction(parse_time(value, fps)) / rate


def parse_time(value: Any, fps: float | int | Fraction) -> int:
    """Convert a time value to an int frame count. Raise ``TimeFormatError`` if invalid.

    Accepts int frames, whole floats, ``"12f"``, ``"12"``, ``"4s"``, ``"0.5s"`` and
    ``"HH:MM:SS:FF"``. Negative ints pass through (validation reports them).
    """
    if isinstance(value, bool):
        raise TimeFormatError(f"{value!r} is a boolean, not a time")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        raise TimeFormatError(f"{value!r} is not a whole frame count")
    if not isinstance(value, str):
        raise TimeFormatError(f"{value!r} is not a time value")
    text = value.strip()
    rate = exact_fps(fps)
    m = _FRAMES_RE.match(text)
    if m:
        return int(m.group(1))
    m = _SECONDS_RE.match(text)
    if m:
        return round_half_up(Fraction(m.group(1)) * rate)
    m = _TIMECODE_RE.match(text)
    if m:
        h, mi, s, ff = (int(g) for g in m.groups())
        if mi >= 60 or s >= 60:
            raise TimeFormatError(f"{value!r} has minutes or seconds of 60 or more")
        return round_half_up((h * 3600 + mi * 60 + s) * rate) + ff
    raise TimeFormatError(
        f"{value!r} is not a time value (use frames like 12 or '12f', seconds like '4s', "
        "or timecode 'HH:MM:SS:FF')"
    )


def is_group(entry: Any) -> bool:
    """True if a ``clips`` entry is a stagger group ``{"group": [...], ...}``."""
    return isinstance(entry, dict) and "group" in entry


def canonical_clip(clip: dict, fps: float, frame_size: tuple[int, int] = DEFAULT_FRAME_SIZE) -> dict:
    """Return one clip in canonical form. ``start`` must already be an absolute time.

    ``animate`` becomes keyframe-form tracks in property order with canonical ease names;
    ``animation`` holds the compiled MLT strings (``{"rect", "rotation"}``) or None.
    """
    from .animate import TRANSFORM_PROPERTIES, canonical_track, compile_animate

    order = {p: i for i, p in enumerate(TRANSFORM_PROPERTIES + ("volume", "speed"))}
    animate = sorted((canonical_track(t, fps) for t in clip.get("animate") or []),
                     key=lambda t: order.get(t["property"], len(order)))
    animation, _notes = compile_animate(animate, fps, frame_size)
    out = {
        "id": clip["id"],
        "source": clip["source"],
        "track": clip["track"],
        "start": parse_time(clip["start"], fps),
        "duration": parse_time(clip["duration"], fps),
        "in": parse_time(clip.get("in", 0), fps),
        "speed": float(clip.get("speed", 1.0)),
        "animate": animate,
        "animation": animation,
        "managed": bool(clip.get("managed", True)),
    }
    if clip.get("streams", "both") != "both":  # picture only or sound only (default both)
        out["streams"] = clip["streams"]
    if isinstance(clip.get("from"), dict):
        out["from"] = copy.deepcopy(clip["from"])  # component note, so describe output can be folded
    from .remap import canonical_remap
    out.update(canonical_remap(clip, fps))  # time remap keys, pitch; see edit/remap.py
    from .sound import canonical_sound
    out.update(canonical_sound(clip, fps))  # volume (dB), sound fades; see edit/sound.py
    if clip.get("mix"):  # same-track mix with the previous clip; see edit/mixes.py
        from .mixes import canonical_mix
        out["mix"] = canonical_mix(clip, fps)
    if clip.get("effects"):  # in order, first applied first; see edit/effects.py
        from .effects import canonical_effects
        out["effects"] = canonical_effects(clip["effects"], fps, out["duration"], frame_size)[0]
    if isinstance(clip.get("content"), dict):  # drawn part of a full-frame clip, for staysInFrame
        c = clip["content"]
        out["content"] = {"w": float(c["w"]), "h": float(c["h"]),
                          "anchor": [float(v) for v in c.get("anchor", [0.5, 0.5])]}
    return out


def drop_partners(spec: Any) -> Any:
    """The spec without clips that carry ``partner_of``: a sound part grouped with a video
    clip is derived from that clip (see ``streams``), so describe output can be applied again."""
    if not isinstance(spec, dict) or not isinstance(spec.get("clips"), list):
        return spec
    if not any(isinstance(c, dict) and "partner_of" in c for c in spec["clips"]):
        return spec
    out = dict(spec)
    out["clips"] = [c for c in spec["clips"] if not (isinstance(c, dict) and "partner_of" in c)]
    return out


def canonical_marker(marker: dict, fps: float) -> dict:
    """Return one marker in canonical form. ``at`` must already be an absolute time."""
    return {
        "at": parse_time(marker["at"], fps),
        "label": marker["label"],
        "color": marker.get("color", DEFAULT_MARKER_COLOR),
        "managed": bool(marker.get("managed", True)),
    }


def sort_canonical(doc: dict) -> dict:
    """Sort clips by (track order, start, id) and markers by (at, label), in place."""
    order = {t["id"]: i for i, t in enumerate(doc["tracks"])}
    doc["clips"].sort(key=lambda c: (order.get(c["track"], len(order)), c["start"], c["id"]))
    doc["markers"].sort(key=lambda m: (m["at"], m["label"]))
    return doc


def normalize(spec: dict, fps: float, context: dict | None = None,
              frame_size: tuple[int, int] | None = None, library: Any = None) -> dict:
    """Return a new dict in canonical form.

    ``frame_size`` is the project's (width, height); it defaults to the spec's own
    ``frame_size``, then to 1920x1080. It is needed to compile ``animate``.

    Component mounts are expanded first (``library`` as in ``components.expand``), then
    relative positions and stagger groups are resolved. Raises ``SpecError`` when the spec
    cannot be resolved; call ``validate`` first to get the problems as values.
    """
    from .components import expand, has_components
    from .positions import resolve_positions  # local import: positions imports this module

    spec = drop_partners(spec)
    if has_components(spec):
        spec, problems = expand(spec, library, fps=fps, context=context, frame_size=frame_size)
        if problems:
            raise SpecError(problems)

    resolved, problems = resolve_positions(spec, fps, context)
    if problems:
        raise SpecError(problems)
    size = tuple(frame_size or spec.get("frame_size") or DEFAULT_FRAME_SIZE)
    try:
        doc = {
            "version": SPEC_VERSION,
            "fps": fps,
            "frame_size": list(size),
            "tracks": [{"id": t["id"], "kind": t["kind"]} for t in resolved.get("tracks", [])],
            "clips": [canonical_clip(c, fps, size) for c in resolved.get("clips", [])],
            "markers": [canonical_marker(m, fps) for m in resolved.get("markers", [])],
        }
    except (KeyError, TypeError, ValueError) as exc:
        raise SpecError([Problem("not_normalizable", "spec", str(exc),
                                 "Run validate on the spec and fix the fields it reports.")]) from exc
    return sort_canonical(doc)


def deep_copy(spec: dict) -> dict:
    """Return a deep copy of a spec."""
    return copy.deepcopy(spec)
