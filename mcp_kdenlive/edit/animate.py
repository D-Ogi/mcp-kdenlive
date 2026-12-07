"""``animate``: GSAP-style motion compiled to MLT animation strings (plan item M4).

Rules implemented here:

- MLT 7.42 animation string: items ``<frame><type char>=<value>`` joined by ``;``. No type
  char means linear. The type char on a keyframe shapes the segment that STARTS at that
  keyframe; the type on the last keyframe has no effect.
- In GSAP the ease belongs to the motion that ARRIVES at a value. A keyframe's ``ease``
  here has the GSAP meaning, so the compiler puts the type char of the ease on keyframe
  ``i`` onto keyframe ``i - 1``. The ease on the first keyframe is ignored.
- Default ease is ``power1.out``, as in GSAP.
- Native type chars (``EASE_MAP``) are used whenever the ease has an MLT equivalent, so the
  result stays editable in Kdenlive's keyframe editor. A bare family name means ``.out``
  (``"power2"`` is ``power2.out``); ``quad``/``cubic``/``quart``/``quint`` are
  ``power1``..``power4``; ``steps(1)`` is discrete.
- Baking (one linear key per frame over that segment, exact because MLT samples whole
  frames) is used for ``spring(damping_ratio, frequency_hz)``, ``cubic-bezier(x1,y1,x2,y2)``,
  ``back``/``elastic`` with explicit parameters, and plain ``back``/``elastic`` when
  ``exact=True``. Plain ``back``/``elastic`` default to the native type plus a note that
  MLT's curve differs from GSAP's. ``steps(n)`` compiles to ``n`` discrete keys.
- With ``clamped=True`` (opacity and other range-limited parameters) an overshooting ease
  (back, elastic, underdamped spring) gives a warning, because MLT clips the overshoot.
- ``compile_transform`` merges ``x``, ``y``, ``scale`` and ``opacity`` into one ``rect``
  string (``x y w h opacity``, pixels, opacity 0-1) and keeps ``rotation`` separate. MLT
  has one type per keyframe for all five ``rect`` values. Merge rule: take the union of
  keyframe times; a segment keeps a native type when every component that changes in it
  uses the same native ease over exactly that segment; otherwise the segment is baked and
  a note says why.
- Spring time: ``frequency_hz`` is in real seconds. ``ease_value`` takes the segment
  length in seconds (default 1 s); the curve is corrected by ``t * (1 - raw(1))`` so it
  ends exactly at 1.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any

from .spec import Problem, TimeFormatError, parse_time

DEFAULT_EASE = "power1.out"
TRANSFORM_PROPERTIES = ("x", "y", "scale", "rotation", "opacity")
RECT_PROPERTIES = ("x", "y", "scale", "opacity")
TRACK_FIELDS = ("property", "keyframes", "from", "to", "start", "duration", "ease", "exact")
KEYFRAME_FIELDS = ("at", "value", "ease")
DEFAULTS = {"x": 0.0, "y": 0.0, "scale": 1.0, "rotation": 0.0, "opacity": 1.0}

_FAMILY_CHARS = {
    "sine": "abc", "power1": "def", "power2": "ghi", "power3": "jkl", "power4": "mno",
    "expo": "pqr", "circ": "stu", "back": "vwx", "elastic": "yzA", "bounce": "BCD",
}
_ALIASES = {"quad": "power1", "cubic": "power2", "quart": "power3", "quint": "power4"}
_DIRECTIONS = ("in", "out", "inOut")
_POWER = {"power0": 0, "power1": 1, "power2": 2, "power3": 3, "power4": 4}


def _build_ease_map() -> dict[str, str]:
    table = {"none": "", "linear": "", "power0": "", "steps(1)": "|"}
    for family, chars in _FAMILY_CHARS.items():
        for direction, char in zip(_DIRECTIONS, chars):
            table[f"{family}.{direction}"] = char
        table[family] = chars[1]
    for alias, family in _ALIASES.items():
        for direction in _DIRECTIONS:
            table[f"{alias}.{direction}"] = table[f"{family}.{direction}"]
        table[alias] = table[family]
    return table


EASE_MAP: dict[str, str] = _build_ease_map()
"""GSAP ease name -> MLT keyframe type char ('' is linear)."""

_EASE_RE = re.compile(r"^([A-Za-z][A-Za-z0-9-]*)(?:\.(in|out|inOut))?(?:\(([^)]*)\))?$")


class AnimateError(ValueError):
    """Raised by compile functions on invalid input; carries the problems."""

    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("; ".join(f"{p.where}: {p.message}" for p in problems))


@dataclass(frozen=True)
class Ease:
    """A parsed ease name."""

    family: str            # power1, sine, back, spring, cubic-bezier, steps, linear ...
    direction: str         # in, out, inOut ("" for linear, spring, cubic-bezier, steps)
    params: tuple[float, ...]
    name: str              # canonical name

    @property
    def native(self) -> str | None:
        """MLT type char, or None when the ease must be baked (or is steps(n>1))."""
        if self.params and self.family != "steps":
            return None
        return EASE_MAP.get(self.name)

    @property
    def overshoots(self) -> bool:
        if self.family in ("back", "elastic"):
            return True
        return self.family == "spring" and self.params[0] < 1


def parse_ease(name: Any) -> Ease:
    """Parse a GSAP-style ease name. Raise ValueError with a readable message if unknown."""
    if not isinstance(name, str):
        raise ValueError(f"ease {name!r} is not a string")
    text = name.strip()
    m = _EASE_RE.match(text)
    if not m:
        raise ValueError(f"ease {name!r} is not an ease name")
    family, direction, args = m.group(1), m.group(2), m.group(3)
    family = _ALIASES.get(family, family)
    try:
        params = tuple(float(a) for a in args.split(",")) if args and args.strip() else ()
    except ValueError:
        raise ValueError(f"ease {name!r} has non-numeric parameters") from None
    if family in ("none", "linear", "power0"):
        if direction or params:
            raise ValueError(f"ease {name!r}: {family} takes no direction or parameters")
        return Ease("linear", "", (), "none")
    if family == "steps":
        if direction or len(params) != 1 or params[0] < 1 or not params[0].is_integer():
            raise ValueError(f"ease {name!r}: write steps(n) with a whole n of 1 or more")
        return Ease("steps", "", params, f"steps({int(params[0])})")
    if family == "spring":
        if direction or len(params) != 2 or params[0] < 0 or params[1] <= 0:
            raise ValueError(f"ease {name!r}: write spring(damping_ratio, frequency_hz), damping >= 0, frequency > 0")
        return Ease("spring", "", params, f"spring({_num(params[0])},{_num(params[1])})")
    if family == "cubic-bezier":
        if direction or len(params) != 4 or not (0 <= params[0] <= 1 and 0 <= params[2] <= 1):
            raise ValueError(f"ease {name!r}: write cubic-bezier(x1,y1,x2,y2) with x1 and x2 in 0..1")
        return Ease("cubic-bezier", "", params, "cubic-bezier(" + ",".join(_num(p) for p in params) + ")")
    if family not in _FAMILY_CHARS:
        raise ValueError(f"ease {name!r} is unknown")
    direction = direction or "out"
    if params:
        if family == "back" and len(params) == 1:
            pass
        elif family == "elastic" and len(params) in (1, 2):
            pass
        else:
            raise ValueError(f"ease {name!r}: only back(overshoot) and elastic(amplitude, period) take parameters")
        canon = f"{family}.{direction}(" + ",".join(_num(p) for p in params) + ")"
    else:
        canon = f"{family}.{direction}"
    return Ease(family, direction, params, canon)


def canonical_ease(name: Any) -> str:
    """Canonical spelling of an ease (``"quad"`` -> ``"power1.out"``)."""
    return parse_ease(name).name


# -- reference curves (GSAP definitions) --------------------------------------------------

def _bounce_out(p: float) -> float:
    n1, d1 = 7.5625, 2.75
    if p < 1 / d1:
        return n1 * p * p
    if p < 2 / d1:
        p -= 1.5 / d1
        return n1 * p * p + 0.75
    if p < 2.5 / d1:
        p -= 2.25 / d1
        return n1 * p * p + 0.9375
    p -= 2.625 / d1
    return n1 * p * p + 0.984375


def _in_curve(family: str, p: float) -> float:
    if family in _POWER:
        return p ** (_POWER[family] + 1)
    if family == "sine":
        return 1 - math.cos(p * math.pi / 2)
    if family == "expo":
        return 2 ** (10 * (p - 1)) if p else 0.0
    if family == "circ":
        return 1 - math.sqrt(max(0.0, 1 - p * p))
    if family == "bounce":
        return 1 - _bounce_out(1 - p)
    raise ValueError(family)


def _out_from_in(family: str, p: float) -> float:
    return 1 - _in_curve(family, 1 - p)


def _in_out_from_in(family: str, p: float) -> float:
    return _in_curve(family, p * 2) / 2 if p < 0.5 else 1 - _in_curve(family, (1 - p) * 2) / 2


def _in_out_from_out(out, p: float) -> float:
    return (1 - out(1 - p * 2)) / 2 if p < 0.5 else 0.5 + out((p - 0.5) * 2) / 2


def _back_out(overshoot: float):
    def out(p: float) -> float:
        if p == 0:
            return 0.0
        p -= 1
        return p * p * ((overshoot + 1) * p + overshoot) + 1
    return out


def _elastic_out(direction: str, amplitude: float | None, period: float | None):
    amplitude = 1.0 if amplitude is None else amplitude
    p1 = amplitude if amplitude >= 1 else 1.0
    p2 = (period or (0.45 if direction == "inOut" else 0.3)) / (amplitude if amplitude < 1 else 1.0)
    p3 = p2 / (2 * math.pi) * (math.asin(1 / p1) or 0.0)
    w = 2 * math.pi / p2

    def out(p: float) -> float:
        return 1.0 if p == 1 else p1 * 2 ** (-10 * p) * math.sin((p - p3) * w) + 1
    return out


def _spring_raw(zeta: float, freq: float, ts: float) -> float:
    w = 2 * math.pi * freq
    if zeta < 1:
        wd = w * math.sqrt(1 - zeta * zeta)
        return 1 - math.exp(-zeta * w * ts) * (math.cos(wd * ts) + zeta * w / wd * math.sin(wd * ts))
    if zeta == 1:
        return 1 - math.exp(-w * ts) * (1 + w * ts)
    wd = w * math.sqrt(zeta * zeta - 1)
    return 1 - math.exp(-zeta * w * ts) * (math.cosh(wd * ts) + zeta * w / wd * math.sinh(wd * ts))


def _cubic_bezier(x1: float, y1: float, x2: float, y2: float, t: float) -> float:
    def bez(a: float, b: float, s: float) -> float:
        return 3 * a * (1 - s) ** 2 * s + 3 * b * (1 - s) * s * s + s ** 3

    lo, hi = 0.0, 1.0
    for _ in range(60):  # bisection on x(s) = t; x is monotonic for x1, x2 in 0..1
        mid = (lo + hi) / 2
        if bez(x1, x2, mid) < t:
            lo = mid
        else:
            hi = mid
    return bez(y1, y2, (lo + hi) / 2)


def ease_value(name: str | Ease, t: float, duration_s: float = 1.0) -> float:
    """Progress (0 at t=0, 1 at t=1) of the named ease as GSAP defines it.

    ``duration_s`` is the segment length in seconds; only ``spring`` uses it.
    """
    e = name if isinstance(name, Ease) else parse_ease(name)
    t = min(1.0, max(0.0, float(t)))
    if t == 0:
        return 0.0
    if t == 1:
        return 1.0
    if e.family == "linear":
        return t
    if e.family == "steps":
        n = int(e.params[0])
        return math.floor(t * n) / n
    if e.family == "spring":
        zeta, freq = e.params
        end = _spring_raw(zeta, freq, duration_s)
        return _spring_raw(zeta, freq, t * duration_s) + t * (1 - end)
    if e.family == "cubic-bezier":
        return _cubic_bezier(*e.params, t)
    if e.family == "back":
        out = _back_out(e.params[0] if e.params else 1.70158)
    elif e.family == "elastic":
        amp = e.params[0] if len(e.params) > 0 else None
        per = e.params[1] if len(e.params) > 1 else None
        out = _elastic_out(e.direction, amp, per)
    else:
        if e.direction == "in":
            return _in_curve(e.family, t)
        if e.direction == "out":
            return _out_from_in(e.family, t)
        return _in_out_from_in(e.family, t)
    if e.direction == "out":
        return out(t)
    if e.direction == "in":
        return 1 - out(1 - t)
    return _in_out_from_out(out, t)


# -- tracks ----------------------------------------------------------------------------

@dataclass(frozen=True)
class Key:
    """One keyframe in frames relative to the clip start; ``ease`` shapes the arrival."""

    frame: int
    value: Any
    ease: Ease


@dataclass
class CompiledTrack:
    """Result of ``compile_track``."""

    property: str
    animation: str
    baked: bool
    notes: list[Problem] = field(default_factory=list)


@dataclass
class CompiledTransform:
    """Result of ``compile_transform``. ``baked_segments`` lists (first, last frame, reason)."""

    rect: str | None
    rotation: str | None
    baked: bool
    baked_segments: list[tuple[int, int, str]] = field(default_factory=list)
    notes: list[Problem] = field(default_factory=list)


def _num(v: float) -> str:
    v = float(v)
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v))) if round(v) != 0 else "0"
    text = f"{v:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _is_percent(v: Any) -> bool:
    return isinstance(v, str) and re.fullmatch(r"-?\d+(?:\.\d+)?%", v.strip()) is not None


def check_track(track: Any, fps: float, where: str, clip_duration: int | None = None,
                properties: tuple[str, ...] | None = TRANSFORM_PROPERTIES) -> list[Problem]:
    """Problems in one animate track, each with a fix line. Empty means valid."""
    if not isinstance(track, dict):
        return [Problem("bad_type", where, "an animate track must be an object",
                        f"Set {where} to an object with 'property' and 'keyframes'.")]
    from .validate import _unknown_fields  # local import: validate imports this module
    problems = _unknown_fields(track, TRACK_FIELDS, where)
    prop = track.get("property")
    if not isinstance(prop, str) or (properties is not None and prop not in properties):
        allowed = ", ".join(properties) if properties else "a parameter name"
        problems.append(Problem("bad_property", f"{where}.property", f"property {prop!r} cannot be animated",
                                f"Set {where}.property to one of {allowed}."))
    is_tween = "keyframes" not in track
    if is_tween:
        for name in ("from", "to", "duration"):
            if name not in track:
                problems.append(Problem("missing_field", f"{where}.{name}",
                                        f"track has no 'keyframes' and no '{name}'",
                                        f"Add {where}.{name}, or give {where}.keyframes instead."))
    else:
        for name in ("from", "to", "start", "duration"):
            if name in track:
                problems.append(Problem("mixed_forms", f"{where}.{name}",
                                        f"'{name}' belongs to the tween form, but the track has keyframes",
                                        f"Remove {where}.{name} or remove {where}.keyframes."))
        if not isinstance(track["keyframes"], list) or not track["keyframes"]:
            problems.append(Problem("bad_type", f"{where}.keyframes", "keyframes must be a non-empty list",
                                    f"Set {where}.keyframes to a list of {{at, value, ease}} objects."))
            return problems
        for i, k in enumerate(track["keyframes"]):
            if not isinstance(k, dict):
                problems.append(Problem("bad_type", f"{where}.keyframes[{i}]", "a keyframe must be an object",
                                        f"Set {where}.keyframes[{i}] to {{'at': ..., 'value': ...}}."))
                continue
            problems += _unknown_fields(k, KEYFRAME_FIELDS, f"{where}.keyframes[{i}]")
            for name in ("at", "value"):
                if name not in k:
                    problems.append(Problem("missing_field", f"{where}.keyframes[{i}].{name}",
                                            f"keyframe has no '{name}'", f"Add {where}.keyframes[{i}].{name}."))
    if problems:
        return problems
    try:
        keys = track_keys(track, fps)
    except AnimateError as exc:  # track_keys reports paths relative to the track
        return [Problem(p.code, f"{where}{p.where}", p.message, p.fix.replace("{where}", where))
                for p in exc.problems]
    for a, b in zip(keys, keys[1:]):
        if b.frame <= a.frame:
            problems.append(Problem("keyframe_order", f"{where}.keyframes",
                                    f"keyframe at frame {b.frame} does not come after frame {a.frame}",
                                    f"Sort {where}.keyframes by 'at' and give each a different frame."))
    for k in keys:
        if k.frame < 0:
            problems.append(Problem("keyframe_outside", f"{where}", f"keyframe at frame {k.frame} is before the clip",
                                    f"Set the 'at' (or 'start') in {where} to 0 or later; times count from the clip start."))
        elif clip_duration is not None and k.frame > clip_duration:
            problems.append(Problem("keyframe_outside", f"{where}",
                                    f"keyframe at frame {k.frame} is after the clip end (frame {clip_duration})",
                                    f"Set the 'at' (or 'duration') in {where} so keyframes end by frame {clip_duration}."))
        if prop in ("x", "y"):
            ok = _is_number(k.value) or _is_percent(k.value)
        else:
            ok = _is_number(k.value)
        if not ok:
            problems.append(Problem("bad_value", f"{where}", f"value {k.value!r} is not valid for {prop}",
                                    f"Set the value in {where} to a number"
                                    + (" or a percentage such as '10%'." if prop in ("x", "y") else ".")))
    return problems


def track_keys(track: dict, fps: float) -> list[Key]:
    """Keyframes of a track (either form) as ``Key`` values. Raise AnimateError if invalid."""
    problems: list[Problem] = []

    def frame(value: Any, sub: str) -> int:
        try:
            return parse_time(value, fps)
        except TimeFormatError as exc:
            problems.append(Problem("bad_time", sub, str(exc), "Set {where}" + sub + " to a time such as 12 or '0.5s'."))
            return 0

    def ease(value: Any, sub: str) -> Ease:
        try:
            return parse_ease(value)
        except ValueError as exc:
            problems.append(Problem("bad_ease", sub, str(exc),
                                    "Set {where}" + sub + " to a GSAP ease such as 'power2.out', 'expo.inOut' or 'none'."))
            return parse_ease(DEFAULT_EASE)

    if "keyframes" in track:
        keys = [Key(frame(k.get("at"), f".keyframes[{i}].at"), k.get("value"),
                    ease(k.get("ease", DEFAULT_EASE), f".keyframes[{i}].ease"))
                for i, k in enumerate(track["keyframes"])]
    else:
        start = frame(track.get("start", 0), ".start")
        duration = frame(track.get("duration"), ".duration")
        if duration <= 0 and not problems:
            problems.append(Problem("bad_duration", ".duration", f"tween duration is {duration} frames",
                                    "Set {where}.duration to a positive time such as '0.5s'."))
        e = ease(track.get("ease", DEFAULT_EASE), ".ease")
        keys = [Key(start, track.get("from"), parse_ease("none")), Key(start + duration, track.get("to"), e)]
    if problems:
        raise AnimateError(problems)
    return keys


def canonical_track(track: dict, fps: float) -> dict:
    """Keyframe form with int frames and canonical ease names. Track must be valid."""
    keys = track_keys(track, fps)
    out = {"property": track["property"],
           "keyframes": [{"at": k.frame, "value": k.value, "ease": k.ease.name} for k in keys]}
    if track.get("exact"):
        out["exact"] = True
    return out


def _ease_notes(prop: str, ease: Ease, f0: int, f1: int, clamped: bool, exact: bool, where: str) -> list[Problem]:
    notes = []
    seg = f"{where}{prop} frames {f0}-{f1}"
    if clamped and ease.overshoots:
        notes.append(Problem("overshoot_clipped", seg,
                             f"{ease.name} overshoots, and {prop} is limited to its range, so MLT clips the overshoot",
                             f"Change the ease of {prop} over frames {f0}-{f1} to one that does not overshoot, such as 'power2.out'."))
    if ease.family in ("back", "elastic") and not ease.params and not exact:
        notes.append(Problem("curve_differs", seg,
                             f"MLT's native {ease.family} curve differs from GSAP's {ease.name}",
                             f"Set exact: true on the {prop} track to bake GSAP's curve, or accept MLT's shape."))
    return notes


def _segment_plan(a: Key, b: Key, exact: bool) -> str | None:
    """Type char for the segment a -> b, or None when it must be baked."""
    e = b.ease
    if e.family in ("back", "elastic") and exact:
        return None
    return e.native


def _bake_reason(e: Ease) -> str:
    if e.family in ("spring", "cubic-bezier"):
        return f"{e.name} has no MLT keyframe type"
    if e.params:
        return f"{e.name} has parameters that MLT's {e.family} type cannot take"
    return f"exact: true asks for GSAP's {e.name} curve"


def compile_track(track: dict, fps: float, clamped: bool = False, exact: bool | None = None,
                  where: str = "") -> CompiledTrack:
    """Compile one numeric track to an MLT animation string.

    ``exact`` defaults to the track's own ``exact`` field. Raise ``AnimateError`` on invalid
    input (call ``check_track`` first to get the problems as values).
    """
    problems = check_track(track, fps, where or "track", properties=None)
    if problems:
        raise AnimateError(problems)
    exact = bool(track.get("exact")) if exact is None else exact
    prop = track["property"]
    keys = track_keys(track, fps)
    items: list[tuple[int, str, float]] = []
    notes: list[Problem] = []
    baked = False
    for a, b in zip(keys, keys[1:]):
        notes += _ease_notes(prop, b.ease, a.frame, b.frame, clamped, exact, where)
        va, vb = float(a.value), float(b.value)
        char = _segment_plan(a, b, exact)
        if b.ease.family == "steps":
            # Step i starts at the first whole frame where GSAP's floor(t * n) / n reaches i / n.
            n = int(b.ease.params[0])
            span = b.frame - a.frame
            frames = sorted({a.frame + math.ceil(i * span / n) for i in range(n)} - {b.frame})
            for f in frames:
                items.append((f, "|", va + (vb - va) * ease_value(b.ease, (f - a.frame) / span)))
            continue
        if char is None:
            baked = True
            notes.append(Problem("baked", f"{where}{prop} frames {a.frame}-{b.frame}",
                                 f"segment baked to one key per frame: {_bake_reason(b.ease)}",
                                 f"Use a named ease such as 'power2.out' for {prop} over frames {a.frame}-{b.frame} "
                                 "to keep it editable as two keyframes."))
            dur_s = (b.frame - a.frame) / float(fps)
            for f in range(a.frame, b.frame):
                t = (f - a.frame) / (b.frame - a.frame)
                items.append((f, "", va + (vb - va) * ease_value(b.ease, t, dur_s)))
            continue
        items.append((a.frame, char, va))
    items.append((keys[-1].frame, "", float(keys[-1].value)))
    return CompiledTrack(prop, _join(items), baked, notes)


def _join(items: list[tuple[int, str, Any]]) -> str:
    return ";".join(f"{f}{c}={v if isinstance(v, str) else _num(v)}" for f, c, v in items)


# A key's time: a frame number (``10``), a clock time (``00:00:00.400``, as Kdenlive SAVES a project:
# projectitemmodel.cpp sets the XML consumer's time_format to "clock", so a reopened project reads its
# keys back in that form until a key is edited) or a SMPTE time code (``00:00:00:10``; the drop-frame
# ``;10`` cannot stand in a key string, where ``;`` separates the keys).
_KEY = re.compile(r"^(\s*)(-?\d+(?:(?::\d+)+(?:[.,]\d+)?)?)([^=\d:.,;]?)=")


def is_keyframed(value: Any) -> bool:
    """True for an MLT animation string (``0=...;10~=...``, also with clock or SMPTE times as keys)."""
    return isinstance(value, str) and bool(_KEY.match(value))


def key_frame(time: str, fps: float | None = None) -> int | None:
    """The frame of a key's time, as MLT reads it (``mlt_property.c``); None for a clock or SMPTE time
    without ``fps``.

    Clock ``[[HH:]MM:]SS.mmm``: floor(fps*h*3600) + floor(fps*m*60) + lrint(fps*s).
    SMPTE ``[[HH:]MM:]SS:FF`` or ``...;FF``: floor(fps*h*3600) + floor(fps*m*60) + ceil(fps*s) + FF."""
    time = time.strip()
    if ":" not in time and ";" not in time:
        return int(time)
    if not fps:
        return None
    if "." in time or "," in time:
        *hm, sec = time.split(":")
        seconds = float(sec.replace(",", "."))
        frames_of_seconds = round(fps * seconds)  # lrint: half to even, as Python's round
        tail = 0
    else:
        cut = max(time.rfind(";"), time.rfind(":"))
        hm_s, tail = time[:cut], int(time[cut + 1:])
        *hm, sec = hm_s.split(":")
        frames_of_seconds = math.ceil(fps * int(sec))
    hours, minutes = (([0, 0] + [int(x) for x in hm])[-2:])
    return math.floor(fps * hours * 3600) + math.floor(fps * minutes * 60) + frames_of_seconds + tail


def frame_keys(value: Any, fps: float) -> Any:
    """An animation string with clock or SMPTE key times written as frame numbers; anything else stays."""
    if not is_keyframed(value):
        return value
    out = []
    for part in value.split(";"):
        m = _KEY.match(part)
        if m and (frame := key_frame(m.group(2), fps)) is not None:
            part = f"{m.group(1)}{frame}{m.group(3)}={part[m.end():]}"
        out.append(part)
    return ";".join(out)


def shift_keyframes(value: Any, offset: int) -> Any:
    """Move every key of an MLT animation string ``offset`` frames later.

    Kdenlive puts no in point on a clip's filters, so MLT reads their keys as SOURCE frames of
    the clip (measured with melt on 2026-12-07, and so ``KeyframeModel`` reads them). Spec keys
    count from the clip's start at its cut; the key at frame ``f`` goes to ``cut_in + f``.
    A key counted from the end (negative) and anything that is not an animation string stay.
    """
    if not offset or not is_keyframed(value):
        return value
    out = []
    for part in value.split(";"):
        m = _KEY.match(part)
        if m and m.group(2).isdigit():  # not a key counted from the end, not a clock or SMPTE time
            part = f"{m.group(1)}{int(m.group(2)) + offset}{m.group(3)}={part[m.end():]}"
        out.append(part)
    return ";".join(out)


# Kdenlive rewrites an effect's parameters (live rows 26 and 44): when one parameter of an effect is
# keyed, every animatable parameter of that effect is written as keys too, so a static value comes
# back as ``10=0.740104``; and key values are written with 6 significant digits (``1.500926`` ->
# ``1.50093``). ``same_param`` compares values the way that makes those equal.

PARAM_REL_TOL = 1e-5


def _split_keys(value: Any) -> list[tuple[str, str, str]] | None:
    """``[(time text, ease letter, value text)]`` of an animation string; None for a plain value."""
    if not is_keyframed(value):
        return None
    out = []
    for part in str(value).split(";"):
        m = _KEY.match(part)
        if not m:
            return None
        out.append((m.group(2), m.group(3), part[m.end():].strip()))
    return out


def param_keys(value: Any, fps: float | None = None) -> list[tuple[int, str, str]] | None:
    """``[(frame, ease letter, value text)]`` of an animation string; None for a plain value, and for
    clock or SMPTE key times without ``fps`` (they cannot become frames)."""
    keys = _split_keys(value)
    if keys is None:
        return None
    frames = [key_frame(t, fps) for t, _, _ in keys]
    if any(f is None for f in frames):
        return None
    return [(f, e, v) for f, (_, e, v) in zip(frames, keys)]


def _same_text(a: str, b: str, rel: float) -> bool:
    if a == b:
        return True
    xs, ys = a.split(), b.split()
    if len(xs) != len(ys):
        return False
    try:
        return all(math.isclose(float(x), float(y), rel_tol=rel, abs_tol=rel * 1e-1) for x, y in zip(xs, ys))
    except ValueError:
        return False


def static_value(value: Any, rel: float = PARAM_REL_TOL) -> Any:
    """The plain value of an animation string whose keys all hold the same value, else ``value``."""
    keys = _split_keys(value)
    if keys and all(_same_text(keys[0][2], v, rel) for _, _, v in keys[1:]):
        return keys[0][2]
    return value


def same_param(a: Any, b: Any, rel: float = PARAM_REL_TOL, fps: float | None = None) -> bool:
    """True when two parameter values mean the same to Kdenlive: equal key frames and ease letters,
    numbers equal within ``rel`` (Kdenlive keeps 6 significant digits), and keys that all hold one
    value equal to that plain value. Key times in clock or SMPTE form (a reopened project) are
    compared as frames at ``fps``; without ``fps`` they equal only the same text."""
    if a is None or b is None:
        return a is b
    a, b = static_value(str(a), rel), static_value(str(b), rel)
    ka, kb = param_keys(a, fps), param_keys(b, fps)
    if ka is None or kb is None:
        return ka is None and kb is None and _same_text(str(a).strip(), str(b).strip(), rel)
    return len(ka) == len(kb) and all(fa == fb and ea == eb and _same_text(va, vb, rel)
                                      for (fa, ea, va), (fb, eb, vb) in zip(ka, kb))


# -- transform ---------------------------------------------------------------------------

def _value_at(keys: list[Key], frame: int, fps: float) -> float:
    if frame <= keys[0].frame:
        return float(keys[0].value)
    for a, b in zip(keys, keys[1:]):
        if a.frame <= frame <= b.frame:
            t = (frame - a.frame) / (b.frame - a.frame)
            return float(a.value) + (float(b.value) - float(a.value)) * ease_value(b.ease, t, (b.frame - a.frame) / fps)
    return float(keys[-1].value)


def _resolve_percent(keys: list[Key], prop: str, frame_size: tuple[int, int]) -> list[Key]:
    size = frame_size[0] if prop == "x" else frame_size[1]
    out = []
    for k in keys:
        v = k.value
        if _is_percent(v):
            v = float(v.strip()[:-1]) / 100 * size
        out.append(Key(k.frame, float(v), k.ease))
    return out


def compile_transform(tracks: list[dict], fps: float, frame_size: tuple[int, int] = (1920, 1080),
                      anchor: tuple[float, float] = (0.5, 0.5), exact: bool = False,
                      where: str = "") -> CompiledTransform:
    """Compile x, y, scale, opacity and rotation tracks to a ``rect`` and a ``rotation`` string.

    ``x``/``y`` are pixel offsets from the clip's centred position (or ``"10%"`` of the frame
    width/height), ``scale`` 1 is full frame about ``anchor`` (fractions of the frame),
    ``opacity`` 0-1, ``rotation`` degrees.
    """
    problems: list[Problem] = []
    seen: dict[str, dict] = {}
    for i, track in enumerate(tracks):
        problems += check_track(track, fps, f"{where}animate[{i}]")
        prop = track.get("property") if isinstance(track, dict) else None
        if prop in seen:
            problems.append(Problem("duplicate_property", f"{where}animate[{i}].property",
                                    f"property '{prop}' is animated twice",
                                    f"Merge the two '{prop}' tracks into one keyframes list."))
        seen[prop] = track
    if problems:
        raise AnimateError(problems)

    notes: list[Problem] = []
    rotation = None
    baked_any = False
    if "rotation" in seen:
        rt = compile_track(seen["rotation"], fps, exact=exact or None, where=where)
        rotation, baked_any, notes = rt.animation, rt.baked, notes + rt.notes

    keys: dict[str, list[Key]] = {}
    exact_of: dict[str, bool] = {}
    for prop in RECT_PROPERTIES:
        if prop in seen:
            keys[prop] = _resolve_percent(track_keys(seen[prop], fps), prop, frame_size)
            exact_of[prop] = exact or bool(seen[prop].get("exact"))
            for a, b in zip(keys[prop], keys[prop][1:]):
                notes += _ease_notes(prop, b.ease, a.frame, b.frame, prop == "opacity", exact_of[prop], where)
    if not keys:
        return CompiledTransform(None, rotation, baked_any, [], notes)

    width, height = frame_size

    def rect_at(frame: int) -> str:
        v = {p: (_value_at(keys[p], frame, fps) if p in keys else DEFAULTS[p]) for p in RECT_PROPERTIES}
        w, h = width * v["scale"], height * v["scale"]
        left = anchor[0] * width * (1 - v["scale"]) + v["x"]
        top = anchor[1] * height * (1 - v["scale"]) + v["y"]
        return " ".join(_num(n) for n in (left, top, w, h, v["opacity"]))

    times = sorted({k.frame for ks in keys.values() for k in ks})
    items: list[tuple[int, str, str]] = []
    baked_segments: list[tuple[int, int, str]] = []
    for u0, u1 in zip(times, times[1:]):
        chars: dict[str, str | None] = {}
        reasons: list[str] = []
        for prop, ks in keys.items():
            seg = next(((a, b) for a, b in zip(ks, ks[1:]) if a.frame <= u0 and b.frame >= u1), None)
            if seg is None or float(seg[0].value) == float(seg[1].value):
                continue  # before its first key, after its last, or holding a value: constant
            a, b = seg
            if (a.frame, b.frame) != (u0, u1):
                chars[prop] = None
                reasons.append(f"{prop} moves over frames {a.frame}-{b.frame}, not exactly {u0}-{u1}")
                continue
            char = _segment_plan(a, b, exact_of[prop])
            if b.ease.family == "steps" and b.ease.params[0] > 1:
                char = None
            chars[prop] = char
            if char is None:
                reasons.append(f"{prop}: {_bake_reason(b.ease) if b.ease.family != 'steps' else b.ease.name + ' needs its own keys'}")
        distinct = set(chars.values())
        if not chars:
            items.append((u0, "", rect_at(u0)))
        elif None not in distinct and len(distinct) == 1:
            items.append((u0, distinct.pop(), rect_at(u0)))
        else:
            if not reasons:
                eases = ", ".join(f"{p} {next(b.ease.name for a, b in zip(keys[p], keys[p][1:]) if a.frame == u0)}"
                                  for p in chars)
                reasons.append(f"the moving properties use different eases ({eases})")
            reason = "; ".join(reasons)
            baked_segments.append((u0, u1, reason))
            names = " and ".join(chars)
            notes.append(Problem("baked_segment", f"{where}rect frames {u0}-{u1}",
                                 f"rect segment baked to one key per frame: {reason}",
                                 f"Give {names} the same ease and the same keyframe times over frames {u0}-{u1} "
                                 "to keep this segment editable."))
            items.extend((f, "", rect_at(f)) for f in range(u0, u1))
    items.append((times[-1], "", rect_at(times[-1])))
    return CompiledTransform(_join(items), rotation, baked_any or bool(baked_segments), baked_segments, notes)


def compile_animate(animate: list[dict], fps: float, frame_size: tuple[int, int],
                    where: str = "") -> tuple[dict | None, list[Problem]]:
    """Compile a clip's ``animate`` list to ``{"rect": ..., "rotation": ...}`` plus notes.

    ``volume`` tracks are sound (see ``sound.py``) and ``speed`` lanes are time (see ``remap.py``);
    both are left out here."""
    animate = [t for t in animate or [] if t.get("property") not in ("volume", "speed")]
    if not animate:
        return None, []
    result = compile_transform(animate, fps, frame_size, where=where)
    return {"rect": result.rect, "rotation": result.rotation}, result.notes
