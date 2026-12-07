"""Same-track mixes: a clip's ``mix`` blends it with the previous clip on its track (plan item M3).

::

    {"id": "b", "track": "V1", "start": "after:a", ..., "mix": {"duration": "0.5s", "type": "dissolve"}}

The two clips meet at a cut (``a`` ends where ``b`` starts) and the edit spec keeps that cut;
the mix plays across it. As in Kdenlive (``requestClipMix``, centred), ``duration - duration // 2``
frames of the mix lie before the cut and ``duration // 2`` after it. Before the cut ``b`` must
already play, so its source needs that many frames before its ``in`` (the head handle); after
the cut ``a`` must still play, so its source needs ``duration // 2`` frames after its out (the
tail handle). ``mix_problems`` checks both when it knows the source lengths.

Types: ``dissolve`` and the luma wipes Kdenlive ships (``MIX_TYPES``), each a greyscale map
that MLT's ``luma`` transition reads (``data/kdenlive/lumas/HD/<name>.pgm``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable

from .spec import Problem, TimeFormatError, parse_time

LUMA_WIPES = ("bi-linear_x", "bi-linear_y", "burst", "checkerboard_small", "clock", "cloud", "curtain",
              "horizontal_blinds", "linear_x", "linear_y", "radial-bars", "radial", "spiral", "spiral2", "square",
              "square2-bars", "square2", "symmetric_clock")
"""Luma map names in Kdenlive's data/lumas (HD and PAL sets have the same names)."""
MIX_TYPES = ("dissolve",) + LUMA_WIPES
MIX_FIELDS = ("duration", "type", "softness", "invert")
WIPE_OPTIONS = ("softness", "invert")
"""Options of a wipe (Kdenlive's luma mix parameters): ``softness`` 0 to 1 (the edge blur;
Kdenlive's panel shows it times 100) and ``invert`` (the luma file's dark and light swap, so the
wipe runs the other way). The mix's ``reverse`` parameter is not offered: Kdenlive sets it itself
to say which playlist holds the later clip (``TrackModel::reverseCompositionXml``) and reads it
back to rebuild the mix, so setting it by hand would break the mix."""


def split(duration: int) -> tuple[int, int]:
    """Frames of a mix before and after the cut."""
    return duration - duration // 2, duration // 2


def luma_file(name: str, lumas_dir: str | Path) -> Path:
    """The ``.pgm`` map of a wipe in a Kdenlive lumas folder (``.../lumas/HD``)."""
    return Path(lumas_dir) / f"{name}.pgm"


def check_mix(clip: dict, fps: float, where: str) -> list[Problem]:
    """Problems in a clip's ``mix`` field alone, each with a fix line."""
    from .validate import _unknown_fields
    mix = clip.get("mix")
    if mix is None:
        return []
    w = f"{where}.mix"
    if not isinstance(mix, dict):
        return [Problem("bad_type", w, "mix must be an object",
                        f"Set {w} to {{'duration': '0.5s', 'type': 'dissolve'}}.")]
    problems = _unknown_fields(mix, MIX_FIELDS, w)
    try:
        if parse_time(mix.get("duration"), fps) <= 0:
            raise TimeFormatError("not positive")
    except (TimeFormatError, TypeError, ValueError):
        problems.append(Problem("bad_time", f"{w}.duration", f"mix duration {mix.get('duration')!r} is not a "
                                "positive time", f"Set {w}.duration to frames or a time such as '0.5s'."))
    if mix.get("type", "dissolve") not in MIX_TYPES:
        problems.append(Problem("unknown_mix_type", f"{w}.type", f"mix type {mix.get('type')!r} is not known",
                                f"Set {w}.type to one of {', '.join(MIX_TYPES)}."))
    soft = mix.get("softness", 0)
    if isinstance(soft, bool) or not isinstance(soft, (int, float)) or not 0 <= soft <= 1:
        problems.append(Problem("bad_value", f"{w}.softness", f"softness {soft!r} is not a number from 0 to 1",
                                f"Set {w}.softness to a number from 0 (a hard edge) to 1."))
    if "invert" in mix and not isinstance(mix["invert"], bool):
        problems.append(Problem("bad_type", f"{w}.invert", "invert must be true or false",
                                f"Set {w}.invert to true or false."))
    used = [k for k in WIPE_OPTIONS if mix.get(k)]
    if used and mix.get("type", "dissolve") == "dissolve":
        problems.append(Problem("wipe_option_on_dissolve", w, f"{', '.join(used)} only change a wipe",
                                f"Remove {', '.join(used)} from {w}, or set {w}.type to a wipe such as 'linear_x'."))
    if clip.get("streams") == "audio" and mix.get("type", "dissolve") != "dissolve":
        problems.append(Problem("unknown_mix_type", f"{w}.type", "a sound clip can only crossfade",
                                f"Set {w}.type to 'dissolve' on a sound clip."))
    return problems


def canonical_mix(clip: dict, fps: float) -> dict | None:
    mix = clip.get("mix")
    if not mix:
        return None
    out = {"duration": parse_time(mix["duration"], fps), "type": mix.get("type", "dissolve")}
    if mix.get("softness"):
        out["softness"] = float(mix["softness"])
    if mix.get("invert"):
        out["invert"] = True
    return out


def mix_options(mix: dict) -> dict:
    """The wipe options set on a canonical mix (defaults left out)."""
    return {k: mix[k] for k in WIPE_OPTIONS if mix.get(k)}


def previous_clip(spec: dict, clip: dict) -> dict | None:
    """The clip on the same track that ends where ``clip`` starts, or None."""
    for c in spec["clips"]:
        if c["track"] == clip["track"] and c["id"] != clip["id"] and c["start"] + c["duration"] == clip["start"] \
                and not c.get("partner_of"):
            return c
    return None


def mix_problems(spec: dict, source_length: Callable[[str], int | None] | dict | None = None) -> list[Problem]:
    """Neighbour, length and handle problems of the mixes in a canonical spec, each with a fix line.

    ``source_length`` gives a source's length in frames (dict or callable; None = unknown, as for
    images and titles, which have no end). Without it only the head handle is checked.
    """
    lookup = (source_length.get if isinstance(source_length, dict) else source_length) or (lambda s: None)
    problems: list[Problem] = []
    for b in spec["clips"]:
        mix = b.get("mix")
        if not mix or not b.get("managed", True):
            continue
        w = f"clip '{b['id']}'.mix"
        a = previous_clip(spec, b)
        if a is None:
            problems.append(Problem("mix_no_neighbour", w, f"no clip on track {b['track']!r} ends at frame "
                                    f"{b['start']}, where '{b['id']}' starts",
                                    f"Start '{b['id']}' with 'after:<previous clip>' on the same track, or remove "
                                    "its mix."))
            continue
        d = mix["duration"]
        before, after = split(d)
        if before > a["duration"] or after > b["duration"]:
            problems.append(Problem("mix_too_long", w, f"a {d}-frame mix needs '{a['id']}' at least {before} and "
                                    f"'{b['id']}' at least {after} frames long",
                                    f"Make the mix at most {2 * min(a['duration'], b['duration'])} frames, or the "
                                    "clips longer."))
            continue
        need_head = round(before * float(b.get("speed", 1.0)))
        if b.get("in", 0) < need_head:
            problems.append(Problem("mix_handle", w, f"'{b['id']}' needs {need_head} source frames before its in "
                                    f"point for the mix and has {b.get('in', 0)}",
                                    f"Set '{b['id']}'.in to at least {need_head}, or "
                                    + _shorter(2 * int(b.get('in', 0) / float(b.get('speed', 1.0))))))
        length = lookup(a["source"])
        if length is not None:
            speed = float(a.get("speed", 1.0))
            out = a.get("in", 0) + round(a["duration"] * speed)
            spare = length - out
            need_tail = round(after * speed)
            if spare < need_tail:
                problems.append(Problem("mix_handle", w, f"'{a['id']}' needs {need_tail} source frames after its "
                                        f"out point for the mix and has {max(0, spare)}",
                                        f"End '{a['id']}' {need_tail - max(0, spare)} frame(s) earlier in its source "
                                        f"(lower its in or duration), or "
                                        + _shorter(2 * max(0, int(spare / speed)) + 1)))
    return problems


def _shorter(largest: int) -> str:
    """The end of a mix_handle fix line: the largest mix that fits, or remove the mix."""
    return f"make the mix at most {largest} frames." if largest > 0 else "remove the mix."


__all__ = ["LUMA_WIPES", "MIX_TYPES", "check_mix", "luma_file", "mix_problems", "previous_clip", "split"]
