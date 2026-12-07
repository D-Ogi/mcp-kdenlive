"""Speed ramps (task 16D): ``remap`` keys and a ``speed`` lane on a clip.

Two ways to write a variable speed on a clip, and one helper:

- ``"remap": [{"at", "source", "ease"}]``: raw time-map keys. ``at`` is the time from the clip's
  start on the timeline, ``source`` the time in the source file that plays there (frames,
  ``"4s"`` or a timecode, at the project rate), ``ease`` shapes the way to that key (as in
  ``animate``, default ``"none"``: constant speed between keys). Before the first key the first
  key's source frame shows, after the last key the last one (a freeze). Source times say where
  the clip plays from, so ``in`` must be 0 (left out).
- ``animate`` with ``"property": "speed"``: a speed lane for a reader who knows rate automation.
  Values are the playback speed (1 normal, 0.5 half, 2 double; 0 holds the frame; from -10 to
  -0.1 plays backwards; between 0 and 0.1 is too slow to tell from a hold and is refused).
  The lane starts at the clip's ``in`` and is integrated into time-map keys: one at every key of
  the lane, and between them as many as needed so that no frame is more than a quarter frame from
  the exact curve and every frame shows the source frame the exact curve shows (MLT shows
  ``floor(map)``; a note gives the count).
- ``ramp(segments, fps, ...)``: a speed lane from speed segments, with eased transitions.

``"pitch": true`` keeps the sound's pitch under a remap (MLT's ``timeremap`` link ``pitch=1``).

What a remap does to the rest of a clip (measured with melt 7.42, see ``tests/test_remap.py``):

- ``speed`` cannot be combined with a remap (Kdenlive has one or the other).
- Effect and motion keys count timeline frames from the clip start, as without a remap: a filter
  on a chain sees the chain's output frames, so a fade over the first second fades the first
  second on the timeline, whatever source frames play there.
- A mix: the clip before the cut is lengthened at its tail under the mix and holds the frame at
  its last key there (a note says so). A remapped clip after the cut has no head handle (its chain
  starts at source frame 0 of the map), so a mix into it is refused with a fix line.
- Kdenlive writes its own last time-map key one frame late, so that the last frame shows the key's
  source frame (``timeremap.cpp``: "we always set last keyframe 1 frame after"). A key at the clip
  end (``at`` = duration) is exactly that key; Kdenlive's panel shows it on the clip's last frame.
- The map must stay inside the source: no source time before 0 or after the source's last frame
  (checked whenever the source file exists: ``validate``, the offline apply and ``preflight`` read
  its length once with ``sources.source_length``).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from .animate import DEFAULT_EASE, _num, canonical_track, compile_track, ease_value, parse_ease, track_keys
from .spec import Problem, TimeFormatError, parse_time

REMAP_FIELDS = ("at", "source", "ease")
SPEED_MAX = 10.0
SPEED_MIN = 0.1  # a speed lane value between 0 and this is refused: it cannot be told from a hold
LANE_TOLERANCE = 0.25  # source frames: a compiled lane stays this close to the exact curve
REMAP_EASE = "none"


def speed_tracks(clip: dict) -> list[dict]:
    """The clip's ``speed`` lane (a list with at most one track)."""
    return [t for t in clip.get("animate") or [] if isinstance(t, dict) and t.get("property") == "speed"]


def remap_state(clip: dict) -> dict:
    """What the planner compares and ``set_remap`` takes: ``{"keys": [...]}`` or ``{"speed": track}``,
    plus ``"pitch": True``; empty for a clip without a remap."""
    state: dict = {}
    if clip.get("remap"):
        state["keys"] = clip["remap"]
    lane = speed_tracks(clip)
    if lane:
        state["speed"] = lane[0]
    if state and clip.get("pitch"):
        state["pitch"] = True
    if state and "speed" in state:
        state["in"] = int(clip.get("in", 0))  # where the lane starts in the source
    return state


# -- checking ----------------------------------------------------------------------------------

def _source_frames(value: Any, fps: float) -> float:
    """A source time in frames: a number is frames (may be fractional), a string as ``parse_time``."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return float(parse_time(value, fps))


def check_remap(clip: dict, fps: float, where: str, duration: int | None, kind: str | None = None) -> list[Problem]:
    """Problems in a clip's ``remap``, ``pitch`` and speed lane, each with a fix line."""
    problems: list[Problem] = []
    lane = speed_tracks(clip)
    has_keys = "remap" in clip
    if "pitch" in clip and not isinstance(clip["pitch"], bool):
        problems.append(Problem("bad_type", f"{where}.pitch", "pitch must be true or false",
                                f"Set {where}.pitch to true (keep the pitch) or false."))
    if not has_keys and not lane:
        if clip.get("pitch"):
            problems.append(Problem("pitch_without_remap", f"{where}.pitch", "pitch is for a clip with a remap",
                                    f"Remove {where}.pitch, or add {where}.remap or a 'speed' track to animate."))
        return problems
    if has_keys and lane:
        problems.append(Problem("remap_twice", f"{where}.remap", "the clip has remap keys and a speed lane",
                                f"Keep {where}.remap or the 'speed' track in {where}.animate, not both."))
    speed = clip.get("speed", 1.0)
    if isinstance(speed, (int, float)) and not isinstance(speed, bool) and speed != 1:
        problems.append(Problem("remap_with_speed", f"{where}.speed", f"speed {speed} and a remap on one clip",
                                f"Remove {where}.speed: the remap sets the speed (a lane value of {speed:g} "
                                "everywhere is the same)."))
    if kind == "image":
        problems.append(Problem("remap_still", f"{where}.remap", "a still picture or colour has no time to remap",
                                f"Remove the remap from {where}, or use a video source."))
    if has_keys:
        problems += _check_keys(clip, fps, where, duration)
    for j, track in enumerate(clip.get("animate") or []):
        if isinstance(track, dict) and track.get("property") == "speed":
            problems += _check_lane(track, fps, f"{where}.animate[{j}]")
    return problems


def _check_keys(clip: dict, fps: float, where: str, duration: int | None) -> list[Problem]:
    keys = clip["remap"]
    w = f"{where}.remap"
    if not isinstance(keys, list) or len(keys) < 2:
        return [Problem("bad_remap", w, "remap needs a list of at least two keys",
                        f"Set {w} to keys such as [{{'at': 0, 'source': 0}}, {{'at': '2s', 'source': '4s'}}].")]
    problems: list[Problem] = []
    if clip.get("in", 0) not in (0, "0", "0s"):
        problems.append(Problem("remap_in", f"{where}.in", "in is not used with remap keys: their source times "
                                "say where the clip plays from",
                                f"Remove {where}.in and add its time to every 'source' in {w}."))
    last = -1
    for i, k in enumerate(keys):
        kw = f"{w}[{i}]"
        if not isinstance(k, dict):
            problems.append(Problem("bad_type", kw, "a remap key must be an object",
                                    f"Set {kw} to {{'at': ..., 'source': ...}}."))
            continue
        extra = sorted(set(k) - set(REMAP_FIELDS))
        if extra:
            problems.append(Problem("unknown_field", f"{kw}.{extra[0]}", f"unknown field {extra[0]!r}",
                                    f"Remove {kw}.{extra[0]}; a remap key has {', '.join(REMAP_FIELDS)}."))
        for name in ("at", "source"):
            if name not in k:
                problems.append(Problem("missing_field", f"{kw}.{name}", f"remap key has no '{name}'",
                                        f"Add {kw}.{name}."))
        if "at" in k:
            try:
                at = parse_time(k["at"], fps)
            except TimeFormatError as exc:
                problems.append(Problem("bad_time", f"{kw}.at", str(exc), f"Set {kw}.at to a time such as 12 or '0.5s'."))
            else:
                if at <= last:
                    problems.append(Problem("keyframe_order", f"{kw}.at", f"key at frame {at} does not come after "
                                            f"frame {last}", f"Sort {w} by 'at' and give each key a different time."))
                if at < 0 or (duration is not None and at > duration):
                    problems.append(Problem("keyframe_outside", f"{kw}.at", f"key at frame {at} is outside the clip "
                                            f"(0 to {duration})", f"Set {kw}.at between 0 and the clip's duration."))
                last = max(last, at)
        if "source" in k:
            try:
                src = _source_frames(k["source"], fps)
            except TimeFormatError as exc:
                problems.append(Problem("bad_time", f"{kw}.source", str(exc),
                                        f"Set {kw}.source to a time in the source such as 50 or '2s'."))
            else:
                if src < 0 or not math.isfinite(src):
                    problems.append(Problem("remap_before_source", f"{kw}.source", f"source time {src:g} frames is "
                                            "before the source starts", f"Set {kw}.source to 0 or later."))
        if "ease" in k:
            try:
                parse_ease(k["ease"])
            except ValueError as exc:
                problems.append(Problem("bad_ease", f"{kw}.ease", str(exc),
                                        f"Set {kw}.ease to an ease such as 'none', 'power2.inOut' or 'sine.out'."))
    return problems


def _check_lane(track: dict, fps: float, where: str) -> list[Problem]:
    try:
        keys = track_keys(track, fps)
    except Exception:  # noqa: BLE001 - check_track already reports the form
        return []
    problems = []
    for k in keys:
        v = k.value
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            continue  # check_track reports it
        if abs(v) > SPEED_MAX or (v != 0 and abs(v) < SPEED_MIN):
            problems.append(Problem("bad_speed", where, f"speed {v:g} is outside 0 and {SPEED_MIN:g} to {SPEED_MAX:g} "
                                    "(or the same range below 0, backwards)",
                                    f"Set the speed values in {where} to 0 (hold), {SPEED_MIN:g} to {SPEED_MAX:g}, or "
                                    f"-{SPEED_MAX:g} to -{SPEED_MIN:g} (backwards)."))
    return problems


# -- canonical form ----------------------------------------------------------------------------

def canonical_remap(clip: dict, fps: float) -> dict:
    """``remap`` keys with int ``at``, source frames (float) and canonical ease names; ``pitch`` when true."""
    out: dict = {}
    if clip.get("remap"):
        out["remap"] = [{"at": parse_time(k["at"], fps), "source": round(_source_frames(k["source"], fps), 4),
                         "ease": parse_ease(k.get("ease", REMAP_EASE)).name} for k in clip["remap"]]
    if clip.get("pitch") and (clip.get("remap") or speed_tracks(clip)):
        out["pitch"] = True
    return out


# -- compiling ---------------------------------------------------------------------------------

@dataclass
class CompiledRemap:
    """The MLT ``time_map`` (key positions in clip frames, values in source seconds), how many keys
    it has, the source frame shown at each timeline frame 0..duration, and notes."""

    time_map: str
    keys: int
    source: list[float]
    notes: list[Problem] = field(default_factory=list)


def _lane_speed(keys: list, t: float, fps: float) -> float:
    if t <= keys[0].frame:
        return float(keys[0].value)
    for a, b in zip(keys, keys[1:]):
        if a.frame <= t <= b.frame:
            span = b.frame - a.frame
            p = (t - a.frame) / span if span else 1.0
            return float(a.value) + (float(b.value) - float(a.value)) * ease_value(b.ease, p, span / fps)
    return float(keys[-1].value)


def lane_curve(track: dict, start: float, duration: int, fps: float, steps: int = 16) -> list[float]:
    """Source frame at each timeline frame 0..duration of a speed lane that starts at source ``start``."""
    keys = track_keys(track, fps)
    out = [float(start)]
    for f in range(duration):
        h = 1.0 / steps
        area = sum(_lane_speed(keys, f + (i + 0.5) * h, fps) for i in range(steps)) * h  # midpoint rule
        out.append(out[-1] + area)
    return out


def simplify(values: list[float], tolerance: float = LANE_TOLERANCE) -> list[int]:
    """Frames to keep so that straight lines between them stay within ``tolerance`` of ``values``."""
    keep = [0]
    i = 0
    n = len(values)
    while i < n - 1:
        lo, hi = -math.inf, math.inf
        j = i + 1
        best = j
        while j < n:
            slope = (values[j] - values[i]) / (j - i)
            if not lo - 1e-12 <= slope <= hi + 1e-12:
                break
            best = j
            lo = max(lo, (values[j] - tolerance - values[i]) / (j - i))
            hi = min(hi, (values[j] + tolerance - values[i]) / (j - i))
            j += 1
        keep.append(best)
        i = best
    return keep


def _shown(seconds: float, fps: float) -> int:
    """The source frame MLT shows for a map value: ``floor(source_time * fps)`` (link_timeremap.c)."""
    return math.floor(seconds * fps)


def _key_text(value: float, target: int, fps: float) -> str:
    """A map value (seconds, as sent) near ``value`` source frames that MLT shows as frame ``target``."""
    for v in (value, min(max(value, target + 0.001), target + 0.999), target + 0.5):
        text = _num(v / fps)
        if _shown(float(text), fps) == target:
            return text
    return _num((target + 0.5) / fps)


def lane_keys(curve: list[float], fps: float, keep: tuple[int, ...] = (),
              tolerance: float = LANE_TOLERANCE) -> list[tuple[int, str]]:
    """``(frame, seconds as sent)`` of the map keys for a speed lane's exact ``curve`` (source frames
    per timeline frame). Every frame of ``keep`` (the lane's own keys) is a key, and between keys
    the straight line MLT draws stays within ``tolerance`` of the curve and shows, at every frame,
    the source frame the exact curve shows: ``floor(map) == floor(curve)``, computed from the values
    as sent, so a constant stretch never shows the frame before the right one."""
    n = len(curve)
    target = [math.floor(v + 1e-6) for v in curve]
    must = sorted({k for k in keep if 0 < k < n - 1})
    texts = [_key_text(curve[f], target[f], fps) for f in range(n)]
    sent = [float(t) for t in texts]

    def fits(i: int, j: int) -> bool:
        for k in range(i + 1, j):
            v = sent[i] + (sent[j] - sent[i]) * ((k - i) / (j - i))  # as mlt_property.c linear_interpolate
            if _shown(v, fps) != target[k] or abs(v * fps - curve[k]) > tolerance + 1e-9:
                return False
        return True

    keys = [0]
    i = 0
    while i < n - 1:
        limit = next((m for m in must if m > i), n - 1)
        best = i + 1
        for j in range(i + 2, limit + 1):
            if fits(i, j):
                best = j
            elif j - best > 8:  # far past the last fit: a longer line will not fit either
                break
        keys.append(best)
        i = best
    return [(f, texts[f]) for f in keys]


def compile_remap(state: dict, duration: int, fps: float, where: str = "") -> CompiledRemap:
    """Compile ``remap_state`` for a clip ``duration`` frames long to an MLT ``time_map``."""
    if "keys" in state:
        track = {"property": "remap", "keyframes": [{"at": k["at"], "value": k["source"] / fps, "ease": k["ease"]}
                                                      for k in state["keys"]]}
        compiled = compile_track(track, fps, where=where)
        keys = track_keys(track, fps)
        curve = []
        for f in range(duration + 1):
            curve.append(_value_at_keys(keys, f, fps) * fps)
        notes = [Problem(p.code, p.where.replace("remap frames", "remap keys at frames"), p.message, p.fix)
                 for p in compiled.notes]
        for a, b in zip(state["keys"], state["keys"][1:]):
            e = parse_ease(b["ease"])
            seg = f"{where}remap frames {a['at']}-{b['at']}"
            if e.overshoots or e.family == "bounce":
                notes.append(Problem("remap_backwards", seg, f"{e.name} overshoots, so the clip plays backwards "
                                     "for a moment", f"Use an ease that does not overshoot, such as 'power2.out', "
                                     f"for frames {a['at']}-{b['at']}, or accept the moment backwards."))
            if e.name.endswith(".inOut"):
                notes.append(Problem("remap_panel_ease", seg, f"Kdenlive's time remap panel has no in-out type: it "
                                     f"shows {e.name} but its menu cannot choose it",
                                     "Nothing to do unless the map will be edited by hand in Kdenlive; then use "
                                     "two keys with '.in' and '.out' eases."))
        n = compiled.animation.count(";") + 1
        return CompiledRemap(compiled.animation, n, curve, notes)
    curve = lane_curve(state["speed"], state.get("in", 0), duration, fps)
    lane = tuple(round(k.frame) for k in track_keys(state["speed"], fps))
    frames = lane_keys(curve, fps, lane)
    time_map = ";".join(f"{f}={text}" for f, text in frames)
    note = Problem("speed_lane_keys", f"{where}speed", f"the speed lane became {len(frames)} remap keys (a key at "
                   f"every key of the lane; straight lines within {LANE_TOLERANCE:g} frame of the exact curve that "
                   "show the same source frame at every frame)",
                   "Nothing to do; give raw remap keys instead to keep the map as a few editable keys.")
    return CompiledRemap(time_map, len(frames), curve, [note])


def _value_at_keys(keys: list, frame: float, fps: float) -> float:
    if frame <= keys[0].frame:
        return float(keys[0].value)
    for a, b in zip(keys, keys[1:]):
        if a.frame <= frame <= b.frame:
            span = b.frame - a.frame
            return float(a.value) + (float(b.value) - float(a.value)) * ease_value(b.ease, (frame - a.frame) / span,
                                                                                    span / fps)
    return float(keys[-1].value)


# -- the apply's checks against sources and mixes -----------------------------------------------

def remap_problems(spec: dict, fps: float, source_length: Any = None) -> list[Problem]:
    """Problems of the remapped clips of a canonical spec: the map leaves the source, or a mix runs
    into a remapped clip. ``source_length`` gives a source's length in frames (dict or callable)."""
    from .mixes import previous_clip
    lookup = (source_length.get if isinstance(source_length, dict) else source_length) or (lambda s: None)
    problems = []
    for c in spec["clips"]:
        state = remap_state(c)
        if not state or not c.get("managed", True):
            continue
        w = f"clip '{c['id']}'"
        curve = compile_remap(state, c["duration"], fps).source
        low, high = min(curve), max(curve)
        if low < -0.5:
            problems.append(Problem("remap_before_source", f"{w}.animate", f"the speed lane reads source frame "
                                    f"{low:.0f}, before the source starts",
                                    f"Start the lane later in the source (a larger {w}.in) or play backwards for "
                                    "less time."))
        length = lookup(c["source"])
        if length is not None and round(high) > length - 1:
            problems.append(Problem("remap_past_source", f"{w}.remap" if "keys" in state else f"{w}.animate",
                                    f"the remap reads source frame {high:.0f}, and '{c['source']}' has {length} "
                                    f"frames (last {length - 1})",
                                    f"End the map at source frame {length - 1} or earlier: lower the speed, shorten "
                                    f"'{c['id']}', or move the last 'source' back."))
        if c.get("mix") and previous_clip(spec, c) is not None:
            problems.append(Problem("remap_mix_head", f"{w}.mix", f"a mix runs into '{c['id']}', which has a remap: "
                                    "its chain has no frames before the clip start for the mix",
                                    f"Remove {w}.mix, or put the remap on a clip after the cut that has no mix."))
    return problems


def remap_notes(spec: dict, fps: float) -> list[Problem]:
    """Key counts of speed lanes, and the freeze under a mix after a remapped clip."""
    from .mixes import previous_clip
    notes = []
    for c in spec["clips"]:
        state = remap_state(c)
        if state and c.get("managed", True):
            notes += compile_remap(state, c["duration"], fps, where=f"clip '{c['id']}' ").notes
    for b in spec["clips"]:
        a = previous_clip(spec, b) if b.get("mix") else None
        if a is not None and remap_state(a):
            notes.append(Problem("remap_mix_tail", f"clip '{a['id']}'", f"under the mix into '{b['id']}', "
                                 f"'{a['id']}' is lengthened and holds the frame of its last remap key",
                                 f"Add a remap key at the end of '{a['id']}' that keeps it moving, or accept the hold."))
    return notes


# -- the helper ----------------------------------------------------------------------------------

def ramp(segments: list, fps: float, transition: Any = "0.25s", ease: str = "sine.inOut") -> dict:
    """A ``speed`` lane from speed segments: ``[(speed, duration), ...]`` (durations in frames, ``"2s"``
    or a timecode). Each change of speed takes ``transition`` with ``ease``, centred on the boundary
    (shorter where a segment is too short). Put the result in the clip's ``animate``."""
    if not segments:
        raise ValueError("ramp needs at least one (speed, duration) segment")
    tr = parse_time(transition, fps)
    bounds, t = [], 0
    for speed, length in segments:
        t += parse_time(length, fps)
        bounds.append(t)
    keys = [{"at": 0, "value": float(segments[0][0]), "ease": "none"}]
    start = 0
    for i in range(len(segments) - 1):
        b = bounds[i]
        half = max(0, min(tr // 2, (b - start) // 2, (bounds[i + 1] - b) // 2))
        if half == 0:
            keys.append({"at": b, "value": float(segments[i + 1][0]), "ease": "steps(1)"})
        else:
            if b - half > keys[-1]["at"]:
                keys.append({"at": b - half, "value": float(segments[i][0]), "ease": "none"})
            keys.append({"at": b + half, "value": float(segments[i + 1][0]), "ease": ease})
        start = b
    if bounds[-1] > keys[-1]["at"]:
        keys.append({"at": bounds[-1], "value": float(segments[-1][0]), "ease": "none"})
    return canonical_track({"property": "speed", "keyframes": keys}, fps)


__all__ = ["CompiledRemap", "LANE_TOLERANCE", "REMAP_FIELDS", "canonical_remap", "check_remap", "compile_remap",
           "lane_curve", "lane_keys", "ramp", "remap_notes", "remap_problems", "remap_state", "simplify", "speed_tracks"]
