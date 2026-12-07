"""Kinetic text as one animated ASS subtitle file (``kinetic_text(..., mode="ass")``).

Each piece of ``split_layout`` is one or more ``Dialogue`` events placed with ``\\an5\\pos`` at
the piece centre, so a piece scales about its own centre. Recipe values become override tags:

- ``opacity`` -> ``\\alpha`` (``&H00&`` opaque, ``&HFF&`` clear), ``blur`` ``radius`` ->
  ``\\blur`` (``BLUR_FACTOR`` times the gaussian sigma, measured), ``scale`` -> ``\\fscx\\fscy``,
  ``tint`` ``amount`` -> ``\\c`` (the colour mixed toward the grey), ``x``/``y``/``offset`` ->
  ``\\move``.
- Eases: ``\\t(t1, t2, accel, tags)`` moves a tag with progress ``u ** accel``. A ``powerN.in``
  ease is exactly ``accel = N + 1`` (``power1`` = quad: 2, ``power2`` = cubic: 3, ...). Any other
  ease (``out``, ``inOut``, ``back``, springs) is cut into chained ``\\t`` pieces, each with the
  accel that fits it best, until every piece is within ``TOLERANCE`` of the ease (a fraction of
  the change); an overshoot becomes two or more chained ``\\t``.
- ``\\move`` has no ease. By default each slide of a piece is one event with one straight
  ``\\move`` over the slide's frames (constant speed; easy to read in the subtitle editor). With
  ``exact=True`` an eased move is cut into events with straight ``\\move`` pieces, each within
  ``MOVE_TOLERANCE`` pixels of the eased path (about one event a frame).

Font size: libass sizes a font so that its OS/2 ``winAscent + winDescent`` is the ``Fontsize``,
where a title and ``split_layout`` use the em size; ``ass_font_size`` converts. Measured with
melt on 2026-12-07 (Arial 48 and 96 px): with that size, ``\\an7\\pos(x, y)`` draws where a PIL
pen at ``x, y`` does, and ``\\an5\\pos`` at the centre of the ``split_layout`` box (advance
width by ascent plus descent) draws the piece in its place, within 1 to 2 px. ``\\blur k``
matches a gaussian of sigma k (``avfilter.gblur``: k 2, 4, 8 fit sigma 1.8, 3.8, 8.4).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from ..edit.spec import Problem

TOLERANCE = 0.02
MOVE_TOLERANCE = 0.5
BLUR_FACTOR = 1.0
"""``\\blur`` per pixel of gaussian sigma (``avfilter.gblur``), measured with melt."""

SUPPORTED_TRACKS = ("opacity", "x", "y", "offset", "scale")
SUPPORTED_EFFECTS = (("blur", "radius"), ("tint", "amount"))


@dataclass
class Seg:
    """A property moving from ``v0`` at frame ``f0`` to ``v1`` at ``f1`` along ``ease``."""

    f0: int
    f1: int
    v0: float
    v1: float
    ease: str


@dataclass
class Prop:
    """A piece's property over time: ``rest`` before the first segment, then the segments."""

    rest: float
    segs: list[Seg] = field(default_factory=list)

    def at(self, frame: float, fps: float) -> float:
        from ..edit.animate import ease_value
        v = self.segs[0].v0 if self.segs else self.rest
        for s in self.segs:
            if frame < s.f0:
                return v
            if frame >= s.f1:
                v = s.v1
                continue
            u = (frame - s.f0) / (s.f1 - s.f0)
            return s.v0 + (s.v1 - s.v0) * ease_value(s.ease, u, (s.f1 - s.f0) / fps)
        return v


# -- fitting -----------------------------------------------------------------------------------------

_ACCELS = [math.exp(math.log(0.05) + i * (math.log(20) - math.log(0.05)) / 400) for i in range(401)]


def _fit_accel(us: list[float], ps: list[float]) -> tuple[float, float]:
    """The accel whose ``u ** accel`` is nearest ``ps`` (progress at ``us``), and the largest error."""
    def error(a: float) -> float:
        return max(abs(u ** a - p) for u, p in zip(us, ps))
    best = min(((a, error(a)) for a in _ACCELS), key=lambda t: t[1])
    whole = float(round(best[0]))  # powerN.in is exactly accel N + 1: keep the whole number
    if whole >= 1 and abs(whole - best[0]) < 0.1 and error(whole) <= best[1] + 0.002:
        return whole, error(whole)
    return best


def tween_pieces(value: Callable[[float], float], t0: float, t1: float, samples: int = 24,
                 tolerance: float = TOLERANCE, depth: int = 6,
                 whole: float | None = None) -> list[tuple[float, float, float, float]]:
    """``(t_start, t_end, end_value, accel)`` pieces whose ``\\t`` chain follows ``value`` on [t0, t1].

    Times are whatever unit ``value`` takes. The error is measured against the whole change."""
    v0, v1 = value(t0), value(t1)
    ts = [t0 + (t1 - t0) * i / samples for i in range(samples + 1)]
    vs = [value(t) for t in ts]
    span = max(vs) - min(vs)
    if span < 1e-9:
        return []
    whole = span if whole is None else whole
    if abs(v1 - v0) > 1e-9:
        ps = [(v - v0) / (v1 - v0) for v in vs]
        us = [(t - t0) / (t1 - t0) for t in ts]
        accel, err = _fit_accel(us, ps)
        if err * abs(v1 - v0) <= tolerance * whole or depth == 0:
            return [(t0, t1, v1, accel)]
    if depth == 0:
        return [(t0, t1, v1, 1.0)]
    mid = (t0 + t1) / 2
    # cut at an extreme (the top of an overshoot) when there is one inside
    inner = vs[1:-1]
    if inner and (max(inner) > max(v0, v1) + 1e-9 or min(inner) < min(v0, v1) - 1e-9):
        k = 1 + (inner.index(max(inner)) if max(inner) > max(v0, v1) + 1e-9 else inner.index(min(inner)))
        mid = ts[k]
    return (tween_pieces(value, t0, mid, samples, tolerance, depth - 1, whole)
            + tween_pieces(value, mid, t1, samples, tolerance, depth - 1, whole))


def line_pieces(x: Callable[[int], float], y: Callable[[int], float], f0: int, f1: int,
                tolerance: float = MOVE_TOLERANCE) -> list[int]:
    """Frames that cut [f0, f1] into straight pieces within ``tolerance`` pixels of the path."""
    def worst(a: int, b: int) -> tuple[float, int]:
        best = (0.0, a)
        for f in range(a + 1, b):
            u = (f - a) / (b - a)
            ex = x(a) + (x(b) - x(a)) * u
            ey = y(a) + (y(b) - y(a)) * u
            d = math.hypot(x(f) - ex, y(f) - ey)
            if d > best[0]:
                best = (d, f)
        return best

    cuts = [f0, f1]
    changed = True
    while changed:
        changed = False
        for a, b in zip(cuts, cuts[1:]):
            d, f = worst(a, b)
            if d > tolerance:
                cuts = sorted(set(cuts) | {f})
                changed = True
                break
    return cuts


# -- tags --------------------------------------------------------------------------------------------

def _alpha(opacity: float) -> str:
    return f"&H{max(0, min(255, round(255 * (1 - opacity)))):02X}&"


def _bgr(rgb: tuple[float, float, float]) -> str:
    r, g, b = (max(0, min(255, round(c))) for c in rgb)
    return f"&H{b:02X}{g:02X}{r:02X}&"


def _num(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def ass_time(frame: int, fps: float) -> str:
    """``h:mm:ss.cc`` of a frame (centiseconds rounded down, so the frame is inside the event)."""
    cs = int(math.floor(frame * 100 / fps + 1e-6))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def ass_cs(frame: int, fps: float) -> int:
    return int(math.floor(frame * 100 / fps + 1e-6))


class AssError(ValueError):
    def __init__(self, problem: Problem):
        super().__init__(f"{problem.message}. {problem.fix}")
        self.problem = problem


# -- events ------------------------------------------------------------------------------------------

ANCHOR = (0.0, 0.0)
"""Where libass puts the ``\\an5`` anchor relative to the centre of the ``split_layout`` box, in
em (font size) units; measured with melt."""


def _props(rec: dict, params: dict, f0: int, f1: int, props: dict[str, Prop], where: str) -> None:
    from ..edit.recipes import DIRECTIONS, _sub
    p = dict(rec.get("params", {}), **params)
    for tr in rec.get("tracks", []):
        prop, a, b = tr["property"], float(tr["from"]), float(tr["to"])
        if prop not in SUPPORTED_TRACKS:
            raise AssError(Problem("ass_unsupported", f"{where}.{prop}", f"recipe {rec['id']!r} animates {prop!r}, "
                                   "which an ASS subtitle cannot express",
                                   "Use kinetic_text(..., mode='titles') for this recipe."))
        if prop == "offset":
            if p.get("direction") not in DIRECTIONS:
                raise AssError(Problem("bad_value", f"{rec['id']}.direction", f"direction {p.get('direction')!r} "
                                       "is not known", f"Set direction to one of {', '.join(DIRECTIONS)}."))
            axis, sign = DIRECTIONS[p["direction"]]
            prop, a, b = axis, a * sign * float(p["distance"]), b * sign * float(p["distance"])
        props[prop].segs.append(Seg(f0, f1, a, b, tr["ease"]))
    for ef in rec.get("effects", []):
        if (ef["effect"], ef["param"]) not in SUPPORTED_EFFECTS:
            raise AssError(Problem("ass_unsupported", f"{where}.{ef['effect']}", f"recipe {rec['id']!r} uses the "
                                   f"{ef['effect']!r} effect, which an ASS subtitle cannot express",
                                   "Use kinetic_text(..., mode='titles') for this recipe."))
        if ef["effect"] == "tint":
            static = {k: _sub(v, p) for k, v in ef.get("params", {}).items()}
            if static.get("black") != static.get("white"):
                raise AssError(Problem("ass_unsupported", f"{where}.tint", "a tint that maps black and white to "
                                       "different colours cannot be one ASS text colour",
                                       "Use kinetic_text(..., mode='titles') for this recipe."))
            props["grey"] = static.get("white", "#808080")  # type: ignore[assignment]
        props[ef["effect"]].segs.append(Seg(f0, f1, float(ef["from"]), float(ef["to"]), ef["ease"]))


def _rgb(colour: str) -> tuple[float, float, float]:
    from ..vector.geometry import parse_color
    r, g, b, _ = parse_color(colour)
    return r * 255, g * 255, b * 255


def ass_font_size(family: str, size_px: float, weight: int = 400) -> float:
    """The ASS ``Fontsize`` that draws ``family`` at ``size_px`` em pixels."""
    from .fit import _pil_font, find_font
    face = find_font(family, weight)
    try:
        from fontTools.ttLib import TTFont
        font = TTFont(face.path, fontNumber=face.index, lazy=True)
        os2, upem = font["OS/2"], font["head"].unitsPerEm
        return round(size_px * (os2.usWinAscent + os2.usWinDescent) / upem, 2)
    except Exception:  # noqa: BLE001 - no fontTools or no OS/2 table: PIL's rounded metrics
        asc, desc = _pil_font(face, size_px).getmetrics()
        return float(asc + desc)


def piece_events(piece, size_px: float, fps: float, colour: str, phases: list[tuple[dict, dict, int, int]],
                 life: tuple[int, int], where: str, first: int = 0, exact: bool = False,
                 style_colour: str | None = None) -> list[tuple[int, int, str]]:
    """``(first frame, end frame, override tags)`` for one piece; frames from the text start,
    which is project frame ``first`` (event times are rounded there). ``exact``: follow an eased
    move with straight pieces; else one straight ``\\move`` a slide. A ``colour`` other than the
    style's (``style_colour``) is set with ``\\c`` on each event."""
    props: dict[str, Prop] = {k: Prop(r) for k, r in
                              (("opacity", 1.0), ("x", 0.0), ("y", 0.0), ("scale", 1.0), ("blur", 0.0), ("tint", 0.0))}
    for rec, params, f0, f1 in phases:
        _props(rec, params, f0, f1, props, where)
    grey = _rgb(props.pop("grey")) if "grey" in props else None  # type: ignore[arg-type]
    base = _rgb(colour)
    cx = piece.x + piece.w / 2 + ANCHOR[0] * size_px
    cy = piece.y + piece.h / 2 + ANCHOR[1] * size_px

    def at(name: str, frame: float) -> float:
        return props[name].at(frame, fps)

    def X(f):
        return cx + at("x", f)

    def Y(f):
        return cy + at("y", f)

    cuts = {life[0], life[1]}
    slides: list[list[int]] = []  # frames where the piece moves, merged
    for s in sorted(props["x"].segs + props["y"].segs, key=lambda s: s.f0):
        a, b = max(s.f0, life[0]), min(s.f1, life[1])
        if b <= a:
            continue
        if exact:
            cuts |= set(line_pieces(X, Y, a, b))
        elif slides and a <= slides[-1][1]:
            slides[-1][1] = max(slides[-1][1], b)
        else:
            slides.append([a, b])
    cuts |= {b for _, b in slides[:-1]}  # one slide an event
    cuts = sorted(c for c in cuts if life[0] <= c <= life[1])
    out = []
    for a, b in zip(cuts, cuts[1:]):
        t0 = ass_cs(first + a, fps) * 10 - first * 1000 / fps  # event start, ms from the text start
        dur = ass_cs(first + b, fps) * 10 - ass_cs(first + a, fps) * 10

        def local(ms: float) -> float:  # event milliseconds -> frame from the text start
            return (t0 + ms) * fps / 1000

        tags = ["\\an5"]
        if style_colour is not None and _rgb(style_colour) != base:
            tags.append("\\c" + _bgr(base))
        slide = next(((max(m0, a), min(m1, b)) for m0, m1 in slides if min(m1, b) > max(m0, a)), None)
        if slide:
            m0, m1 = slide
            ms0 = max(0, round(m0 * 1000 / fps - t0))
            ms1 = max(ms0, round(m1 * 1000 / fps - t0))
            tags.append(f"\\move({_num(X(m0))},{_num(Y(m0))},{_num(X(m1))},{_num(Y(m1))},{ms0},{ms1})")
        elif exact and (abs(X(a) - X(b)) > 1e-6 or abs(Y(a) - Y(b)) > 1e-6):
            tags.append(f"\\move({_num(X(a))},{_num(Y(a))},{_num(X(b))},{_num(Y(b))},0,{dur})")
        else:
            tags.append(f"\\pos({_num(X(a))},{_num(Y(a))})")
        fmt = {"opacity": lambda v: f"\\alpha{_alpha(v)}",
               "scale": lambda v: f"\\fscx{_num(v * 100)}\\fscy{_num(v * 100)}",
               "blur": lambda v: f"\\blur{_num(max(0.0, v) * BLUR_FACTOR)}",
               "tint": lambda v: "\\c" + _bgr(tuple(c + (g - c) * v for c, g in zip(base, grey or base))) if grey else ""}
        rest = {"opacity": 1.0, "scale": 1.0, "blur": 0.0, "tint": 0.0}
        tweens = []
        for name, f in fmt.items():
            start = at(name, a)
            moving = [s for s in props[name].segs if min(s.f1, b) > max(s.f0, a)]
            if abs(start - rest[name]) > 1e-9 or moving:
                tags.append(f(start))
            for s in moving:
                m0 = max(0.0, max(s.f0, a) * 1000 / fps - t0)
                m1 = min(float(dur), min(s.f1, b) * 1000 / fps - t0)
                for p0, p1, v, accel in tween_pieces(lambda ms: at(name, local(ms)), m0, m1):
                    acc = "" if abs(accel - 1) < 0.005 else f"{_num(accel) if accel >= 0.1 else f'{accel:.3f}'},"
                    tweens.append((round(p0), f"\\t({round(p0)},{round(p1)},{acc}{f(v)})"))
        tags += [t for _, t in sorted(tweens, key=lambda t: t[0])]
        out.append((a, b, "".join(tags)))
    return out


ARGS_LINE = "; kinetic-args: "
"""A comment line in [Script Info] with the ``kinetic_text`` arguments as JSON (and ``start_frame``,
the resolved start), so ``variants.reframe_ass`` can lay the text out again for another frame size."""


def ass_document(events: list[dict], family: str, font_size: float, frame_size: tuple[int, int], colour: str,
                 weight: int = 400, args: dict | None = None) -> str:
    import json
    w, h = frame_size
    bold = -1 if weight >= 600 else 0
    record = f"{ARGS_LINE}{json.dumps(args, sort_keys=True, ensure_ascii=False)}\n" if args else ""
    head = ("[Script Info]\n" + record + "ScriptType: v4.00+\n"
            f"PlayResX: {w}\nPlayResY: {h}\nScaledBorderAndShadow: yes\nWrapStyle: 2\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
            "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
            f"Style: Kinetic,{family},{_num(font_size)},&H00{_bgr(_rgb(colour))[2:-1]},&H000000FF,&H00000000,"
            f"&H00000000,{bold},0,0,0,100,100,0,0,1,0,0,5,0,0,0,1\n\n"
            "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    lines = [f"Dialogue: 0,{e['start']},{e['end']},Kinetic,,0,0,0,,{{{e['tags']}}}{e['piece']}" for e in events]
    return head + "\n".join(lines) + "\n"
