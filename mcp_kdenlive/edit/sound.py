"""Sound on a clip: volume, fades, envelopes, ducking and a mix peak prediction (plan item M2).

Clip fields::

    "volume": -6                 gain in dB (0 = unchanged), MLT ``volume`` filter ``level``
    "fade_in": "0.5s"            sound fade in, Kdenlive's own ``fadein`` effect
    "fade_out": 12               sound fade out, Kdenlive's own ``fadeout`` effect
    "animate": [{"property": "volume", "keyframes": [...]}]   an envelope in dB

The envelope's values are added to ``volume`` (clip gain plus automation), times from the clip
start, every ease; it compiles to one MLT animation string for ``level``. Measured with melt
on 2026-12-07: ``level`` -6 gives exactly -6 dB, and keyframed ``level`` moves linearly in dB
(so ``"ease": "none"`` is a straight line in dB). Kdenlive's ``fadein`` and ``fadeout`` ramp the
amplitude linearly from 0 to 1.

On a video clip with sound the fields act on its sound part. ``duck`` writes the envelope that
lowers music under voice; ``mix_peak`` predicts the loudest moment of the mix from the clip
volumes and the peak of each source, so a dry run can warn before the render clips.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

from .spec import Problem, TimeFormatError, parse_time

SOUND_FIELDS = ("volume", "fade_in", "fade_out")
VOLUME_RANGE = (-100.0, 50.0)
"""dB, the range of Kdenlive's volume effect (data/effects/volume.xml)."""
CLIP_WARNING_DB = -1.0
"""A predicted mix peak above this (dBFS) gives a ``mix_clipping`` note."""


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def volume_tracks(clip: dict) -> list[dict]:
    return [t for t in clip.get("animate") or [] if isinstance(t, dict) and t.get("property") == "volume"]


def motion_tracks(animate: list[dict] | None) -> list[dict]:
    """The transform tracks: not the volume envelope, not the speed lane (``remap.speed_tracks``)."""
    return [t for t in animate or [] if not (isinstance(t, dict) and t.get("property") in ("volume", "speed"))]


# -- checking ------------------------------------------------------------------------------------

def check_sound(clip: dict, fps: float, where: str, duration: int | None) -> list[Problem]:
    """Problems in a clip's sound fields, each with a fix line."""
    problems: list[Problem] = []
    lo, hi = VOLUME_RANGE
    if "volume" in clip:
        v = clip["volume"]
        if not _is_number(v) or not lo <= v <= hi:
            problems.append(Problem("out_of_range", f"{where}.volume", f"volume {v!r} is not a dB value from "
                                    f"{lo:g} to {hi:g}", f"Set {where}.volume to dB from {lo:g} to {hi:g}; 0 "
                                    "leaves the sound as it is, -6 halves it."))
    fades = {}
    for key in ("fade_in", "fade_out"):
        if key in clip:
            try:
                fades[key] = parse_time(clip[key], fps)
                if fades[key] < 0:
                    raise TimeFormatError("negative")
            except (TimeFormatError, TypeError, ValueError):
                problems.append(Problem("bad_time", f"{where}.{key}", f"{key} {clip[key]!r} is not a time of 0 or "
                                        "more", f"Set {where}.{key} to frames or a time such as '0.5s'."))
    if duration and sum(fades.values()) > duration:
        problems.append(Problem("fades_too_long", f"{where}.fade_in", f"fade_in and fade_out ({sum(fades.values())} "
                                "frames) are longer than the clip", f"Make {where}.fade_in plus fade_out at most "
                                f"{duration} frames."))
    for j, t in enumerate(clip.get("animate") or []):
        if isinstance(t, dict) and t.get("property") == "volume":
            values = [k.get("value") for k in t.get("keyframes") or [] if isinstance(k, dict)]
            values += [t[k] for k in ("from", "to") if k in t]
            if any(_is_number(x) and not lo <= x <= hi for x in values):
                problems.append(Problem("out_of_range", f"{where}.animate[{j}]", "a volume key is outside "
                                        f"{lo:g} to {hi:g} dB", f"Keep the volume keys of {where} from {lo:g} to "
                                        f"{hi:g} dB."))
    has_sound = fades or "volume" in clip or volume_tracks(clip)
    if has_sound and clip.get("streams") == "video":
        problems.append(Problem("no_sound", where, "the clip has sound fields but plays its picture only",
                                f"Remove volume, fade_in, fade_out and volume keys from {where}, or set "
                                "'streams' to 'both'."))
    return problems


# -- canonical form and compile -------------------------------------------------------------------

def canonical_sound(clip: dict, fps: float) -> dict:
    """The non-default sound fields in frames and dB."""
    out = {}
    if _is_number(clip.get("volume")) and float(clip["volume"]) != 0:
        out["volume"] = float(clip["volume"])
    for key in ("fade_in", "fade_out"):
        if key in clip and parse_time(clip[key], fps) > 0:
            out[key] = parse_time(clip[key], fps)
    return out


def sound_state(clip: dict) -> dict:
    """What the planner compares: fields and the canonical volume track."""
    state = {k: clip[k] for k in SOUND_FIELDS if k in clip}
    tracks = volume_tracks(clip)
    if tracks:
        state["envelope"] = tracks[0]
    return state


def level(state: dict, fps: float, where: str = "") -> tuple[str, list[Problem]]:
    """The MLT ``level`` of the clip's volume filter: dB, or an animation string with the envelope."""
    from .animate import _num, compile_track
    base = float(state.get("volume", 0.0))
    env = state.get("envelope")
    if not env:
        return _num(base), []
    track = {"property": "volume", "keyframes": [dict(k, value=float(k["value"]) + base) for k in env["keyframes"]]}
    c = compile_track(track, fps, where=where)
    return c.animation, list(c.notes)


# -- ducking --------------------------------------------------------------------------------------

def _ranges(voice: Iterable, fps: float) -> list[tuple[int, int]]:
    out = []
    for r in voice:
        if isinstance(r, dict):
            s = parse_time(r["start"], fps)
            out.append((s, s + parse_time(r["duration"], fps)))
        else:
            out.append((parse_time(r[0], fps), parse_time(r[1], fps)))
    return sorted(out)


def duck(voice: Iterable, fps: float, music_start: Any = 0, music_duration: Any = None, depth: float = -12.0,
         attack: Any = "0.15s", release: Any = "0.4s", base: float = 0.0, ease: str = "none") -> dict:
    """The music's ``volume`` track that dips ``depth`` dB under each voice range.

    ``voice`` holds timeline ranges: clips (``start``, ``duration``) or ``(start, end)`` pairs, in
    frames or times. The music reaches ``depth`` when the voice starts (the fall takes
    ``attack``) and is back at ``base`` ``release`` after it ends; ranges closer than
    ``attack + release`` share one dip. Times in the result are from ``music_start``, as
    ``animate`` wants. Put the result in the music clip's ``animate``.
    """
    start = parse_time(music_start, fps)
    end = start + parse_time(music_duration, fps) if music_duration is not None else None
    a, r = parse_time(attack, fps), parse_time(release, fps)
    merged: list[list[int]] = []
    for s, e in _ranges(voice, fps):
        if merged and s - a <= merged[-1][1] + r:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    keys: list[dict] = []

    def add(frame: int, value: float) -> None:
        frame -= start
        if frame < 0 or (end is not None and frame > end - start):
            return
        if keys and keys[-1]["at"] >= frame:
            keys[-1]["value"] = value
            return
        keys.append({"at": frame, "value": value, **({"ease": ease} if keys else {})})

    low = base + depth
    for s, e in merged:
        if s - a - start > 0 and not keys:
            add(start, base)
        add(max(start, s - a), base if s - a >= start else low)
        add(s, low)
        add(e, low)
        add(e + r, base)
    if not keys:
        keys = [{"at": 0, "value": base}]
    return {"property": "volume", "keyframes": keys}


# -- mix peak --------------------------------------------------------------------------------------

@dataclass
class MixPeak:
    """Loudest stretch of the mix: ``estimate`` (peaks added as power) and ``worst`` (as amplitude),
    in dBFS, from ``start`` to ``end`` (timeline frames), with the clips sounding there."""

    estimate: float
    worst: float
    start: int
    end: int
    clips: list[str] = field(default_factory=list)
    levels: dict[str, float] = field(default_factory=dict)
    """Each clip's predicted peak (dBFS) in that stretch."""


def _gain(c: dict, a: int | None = None, b: int | None = None) -> float:
    """Highest gain (dB) of the clip from timeline frame ``a`` to ``b``: ``volume`` plus the envelope,
    read straight between keys (the envelope's eases are not followed)."""
    env = volume_tracks(c)
    base = float(c.get("volume", 0.0))
    if not env:
        return base
    keys = [(int(k["at"]), float(k["value"])) for k in env[0]["keyframes"]]
    lo = 0 if a is None else a - c["start"]
    hi = c["duration"] - 1 if b is None else b - c["start"] - 1

    def at(f: int) -> float:
        if f <= keys[0][0]:
            return keys[0][1]
        for (f0, v0), (f1, v1) in zip(keys, keys[1:]):
            if f0 <= f <= f1:
                return v0 + (v1 - v0) * (f - f0) / (f1 - f0 or 1)
        return keys[-1][1]
    return base + max([at(lo), at(hi)] + [v for f, v in keys if lo <= f <= hi])


def mix_peak(spec: dict, peaks: dict[str, float] | Callable[[str], float | None]) -> MixPeak | None:
    """Predict the mix peak of a canonical spec from each source's peak (dBFS) and the clip gains.

    A clip counts when its source has a peak (``peaks`` dict or callable returning None for no
    sound) and it plays sound (``streams`` not ``video``). In each stretch where the same clips
    sound, a clip's level is its source peak plus its highest gain there (``volume`` plus the
    envelope); fades are ignored, so the prediction is high rather than low.
    """
    lookup = peaks.get if isinstance(peaks, dict) else peaks
    sounding = []
    for c in spec.get("clips", []):
        if c.get("streams") == "video" or c.get("partner_of"):
            continue
        p = lookup(c["source"])
        if p is None or not math.isfinite(p):
            continue
        sounding.append((c["start"], c["start"] + c["duration"], c, p))
    if not sounding:
        return None
    cuts = sorted({s for s, *_ in sounding} | {e for _, e, *_ in sounding})
    for c in spec.get("clips", []):  # envelope keys split the stretches too
        for t in volume_tracks(c):
            cuts += [c["start"] + int(k["at"]) for k in t["keyframes"]]
    cuts = sorted(set(cuts))
    best = None
    for a, b in zip(cuts, cuts[1:]):
        here = {c["id"]: p + _gain(c, a, b) for s, e, c, p in sounding if s < b and a < e}
        if not here:
            continue
        est = 10 * math.log10(sum(10 ** (db / 10) for db in here.values()))
        worst = 20 * math.log10(sum(10 ** (db / 20) for db in here.values()))
        if best is None or est > best.estimate + 1e-9:
            best = MixPeak(round(est, 2), round(worst, 2), a, b, list(here), {k: round(v, 2) for k, v in here.items()})
        elif best.end == a and best.clips == list(here) and abs(est - best.estimate) < 1e-9:
            best.end = b
    return best


def mix_note(peak: MixPeak | None, spec: dict) -> list[Problem]:
    if peak is None or peak.estimate <= CLIP_WARNING_DB:
        return []
    loud = max(peak.levels, key=peak.levels.get)
    cut = math.ceil(peak.estimate - CLIP_WARNING_DB)
    return [Problem("mix_clipping", f"frames {peak.start}-{peak.end}",
                    f"the mix of {', '.join(peak.clips)} is predicted to peak at {peak.estimate:+.1f} dBFS "
                    f"(at most {peak.worst:+.1f} dBFS), so the render may clip",
                    f"Lower '{loud}' by about {cut} dB (its volume), or duck it under the others with "
                    "sound.duck.")]


_PEAKS: dict[tuple[str, float], float | None] = {}


def source_peak(path: str | Path) -> float | None:
    """True peak of a file's sound in dBFS (ffmpeg ebur128), cached by path and time; None without sound."""
    p = Path(path)
    try:
        key = (str(p.resolve()), os.path.getmtime(p))
    except OSError:
        return None
    if key not in _PEAKS:
        from ..audio_analysis.levels import loudness
        try:
            _PEAKS[key] = loudness(p).true_peak
        except Exception:  # noqa: BLE001 - no sound stream, or ffmpeg missing: not counted
            _PEAKS[key] = None
    return _PEAKS[key]


__all__ = ["CLIP_WARNING_DB", "MixPeak", "SOUND_FIELDS", "VOLUME_RANGE", "canonical_sound", "check_sound", "duck",
           "level", "mix_note", "mix_peak", "source_peak"]
