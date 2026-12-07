"""Vector scenes to Lottie JSON for MLT's ``glaxnimate`` producer (plan item L8).

Scene::

    {"size": [w, h], "fps": 25, "duration": "2s", "layers": [layer, ...]}

Layers are listed bottom first (as tracks): a later layer is drawn on top. A layer::

    {"type": "rect" | "ellipse" | "path" | "line" | "polygon" | "group", "id": "bar1",
     "x": 0, "y": 0, "w": 100, "h": 40, "radius": 8,          # rect, ellipse: box, top-left corner
     "d": "M0 0 L100 0", "points": [[x, y], ...],             # path (d or points), line, polygon
     "layers": [...],                                         # group
     "fill": "#ff3366", "stroke": "#ffffff", "stroke_width": 6, "cap": "round", "join": "round",
     "opacity": 1, "rotation": 0, "scale": 1 or [sx, sy], "origin": [0.5, 0.5],
     "trim": [0, 1], "animate": [track, ...]}

- Coordinates are pixels of the scene, y down, as in SVG. ``x``/``y`` on a path, line,
  polygon or group shift the whole drawing.
- ``origin`` is the pivot for ``scale`` and ``rotation`` as fractions of the layer's box
  (CSS ``transform-origin``; ``[0.5, 1]`` is the bottom centre).
- ``trim`` draws only part of the outline, from ``start`` to ``end`` as fractions of its
  length (a Lottie trim path).
- ``animate`` uses the track format and ease names of ``mcp_kdenlive.edit.animate``
  (``{"property", "from", "to", "duration", "ease"}`` or ``keyframes``), times from the start
  of the scene. Properties: ``x``, ``y`` (pixels added to the layer's place), ``scale``,
  ``scale_x``, ``scale_y`` (factors), ``rotation`` (degrees), ``opacity`` (0..1),
  ``trim_start``, ``trim_end`` (0..1). An animated property replaces the static value.

Eases become Lottie bezier handles: ``cubic-bezier`` exactly, ``steps(n)`` as hold keys, and
every other ease as the cubic that fits it best, when that fit is within ``TOLERANCE`` output
units (pixels, degrees, percent) or 1 % of the change over the segment; otherwise the segment is baked to one key
per frame and a ``baked`` note says so. Values that change together in one segment must
share one ease to stay native (the rule of ``compile_transform``).

Measured on melt's glaxnimate producer (2026-12-07): bezier handles, hold keys, trim paths,
rounded rects, group rotation and alpha (straight) render as Lottie defines them; a Lottie
at another frame rate maps by time; a document larger than the profile is scaled to fit.
Text layers render but ignore the alignment, so text is left to Kdenlive titles.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from ..edit.animate import Ease, Key, check_track, ease_value, parse_ease, track_keys
from ..edit.spec import Problem, TimeFormatError, parse_time
from .geometry import PathDataError, parse_color, parse_path, polyline, subpaths_box

TYPES = ("rect", "ellipse", "path", "line", "polygon", "group")
COMMON_FIELDS = ("type", "id", "fill", "stroke", "stroke_width", "cap", "join", "opacity", "rotation", "scale",
                 "origin", "trim", "animate", "x", "y")
TYPE_FIELDS = {"rect": ("w", "h", "radius"), "ellipse": ("w", "h"), "path": ("d", "points", "closed"),
               "line": ("points",), "polygon": ("points",), "group": ("layers",)}
SCENE_FIELDS = ("size", "fps", "duration", "layers", "name", "notes", "label_boxes", "builder")
PROPERTIES = ("x", "y", "scale", "scale_x", "scale_y", "rotation", "opacity", "trim_start", "trim_end")
CAPS = {"butt": 1, "round": 2, "square": 3}
JOINS = {"miter": 1, "round": 2, "bevel": 3}
TOLERANCE = 1.0
"""A fitted bezier is used when its largest error is at most ``TOLERANCE`` output units (pixels,
degrees, percent) or ``RELATIVE_TOLERANCE`` of the change, whichever is larger."""
RELATIVE_TOLERANCE = 0.01


class VectorError(ValueError):
    """A scene that cannot be compiled; ``.problems`` holds every problem with its fix line."""

    def __init__(self, problems: list[Problem]):
        super().__init__("; ".join(p.message for p in problems))
        self.problems = problems


# -- checking --------------------------------------------------------------------------------

def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _scene_frames(scene: dict) -> tuple[float, int]:
    fps = float(scene.get("fps", 25))
    return fps, parse_time(scene.get("duration"), fps)


def check_vector(scene: Any) -> list[Problem]:
    """Every problem of a scene, each with a one-sentence fix. Empty means it compiles."""
    if not isinstance(scene, dict):
        return [Problem("bad_type", "scene", "a scene must be an object",
                        "Pass a dict with 'size', 'fps', 'duration' and 'layers'.")]
    problems = [Problem("unknown_field", k, f"unknown scene field {k!r}",
                        f"Remove {k!r}; scene fields are {', '.join(SCENE_FIELDS)}.")
                for k in scene if k not in SCENE_FIELDS]
    size = scene.get("size")
    if not (isinstance(size, (list, tuple)) and len(size) == 2 and all(_number(v) and v > 0 for v in size)):
        problems.append(Problem("bad_size", "size", f"size {size!r} is not [width, height] in pixels",
                                "Set 'size' to [width, height], for example [1920, 1080]."))
        size = (1920, 1080)
    fps = scene.get("fps", 25)
    if not (_number(fps) and fps > 0):
        problems.append(Problem("bad_fps", "fps", f"fps {fps!r} is not a positive number",
                                "Set 'fps' to the project frame rate, for example 25."))
        fps = 25
    duration = None
    try:
        duration = parse_time(scene.get("duration"), float(fps))
        if duration <= 0:
            raise TimeFormatError("not positive")
    except (TimeFormatError, TypeError, ValueError):
        problems.append(Problem("bad_duration", "duration", f"duration {scene.get('duration')!r} is not a positive time",
                                "Set 'duration' to frames or a time such as '2s'."))
        duration = None
    layers = scene.get("layers")
    if not isinstance(layers, list) or not layers:
        problems.append(Problem("no_layers", "layers", "the scene has no layers",
                                "Add at least one layer to 'layers', for example {'type': 'rect', ...}."))
        return problems
    ids: set[str] = set()
    for n, layer in enumerate(layers):
        problems += _check_layer(layer, f"layers[{n}]", float(fps), duration, tuple(size), ids)
    return problems


def _check_layer(layer: Any, where: str, fps: float, duration: int | None, size: tuple, ids: set) -> list[Problem]:
    if not isinstance(layer, dict):
        return [Problem("bad_type", where, "a layer must be an object", f"Set {where} to an object with a 'type'.")]
    kind = layer.get("type")
    if kind not in TYPES:
        return [Problem("bad_layer_type", f"{where}.type", f"layer type {kind!r} is unknown",
                        f"Set {where}.type to one of {', '.join(TYPES)}.")]
    allowed = COMMON_FIELDS + TYPE_FIELDS[kind]
    problems = [Problem("unknown_field", f"{where}.{k}", f"field {k!r} does not belong to a {kind} layer",
                        f"Remove {where}.{k}; a {kind} layer takes {', '.join(allowed)}.")
                for k in layer if k not in allowed]
    lid = layer.get("id")
    if lid is not None:
        if lid in ids:
            problems.append(Problem("duplicate_id", f"{where}.id", f"id {lid!r} is used twice",
                                    f"Give {where} an id no other layer has."))
        ids.add(lid)
    if kind in ("rect", "ellipse"):
        for k in ("w", "h"):
            if not (_number(layer.get(k)) and layer.get(k) > 0):
                problems.append(Problem("missing_field", f"{where}.{k}", f"{kind} needs a positive {k!r}",
                                        f"Set {where}.{k} to a size in pixels."))
    if kind == "path":
        if ("d" in layer) == ("points" in layer):
            problems.append(Problem("missing_field", where, "a path needs exactly one of 'd' and 'points'",
                                    f"Give {where} SVG path data in 'd' or a list of [x, y] in 'points'."))
        elif "d" in layer:
            try:
                if not parse_path(str(layer["d"])):
                    raise PathDataError("the path data draws nothing")
            except PathDataError as exc:
                problems.append(Problem("bad_path", f"{where}.d", f"path data: {exc}",
                                        f"Correct {where}.d; it is SVG path data such as 'M 0 0 L 100 50'."))
    if kind in ("line", "polygon") or (kind == "path" and "points" in layer and "d" not in layer):
        pts = layer.get("points")
        if not (isinstance(pts, list) and len(pts) >= 2 and all(
                isinstance(p, (list, tuple)) and len(p) == 2 and all(_number(c) for c in p) for p in pts)):
            problems.append(Problem("bad_points", f"{where}.points", "points must be a list of at least two [x, y]",
                                    f"Set {where}.points to [[x, y], [x, y], ...] in pixels."))
    if kind == "group":
        children = layer.get("layers")
        if not isinstance(children, list) or not children:
            problems.append(Problem("no_layers", f"{where}.layers", "a group needs layers",
                                    f"Add the grouped layers to {where}.layers."))
        else:
            for n, child in enumerate(children):
                problems += _check_layer(child, f"{where}.layers[{n}]", fps, duration, size, ids)
    for k in ("fill", "stroke"):
        if k in layer:
            try:
                parse_color(layer[k])
            except ValueError as exc:
                problems.append(Problem("bad_color", f"{where}.{k}", str(exc),
                                        f"Set {where}.{k} to a colour such as '#ff3366' or 'none'."))
    if kind != "group" and layer.get("fill") in (None, "none") and layer.get("stroke") in (None, "none"):
        problems.append(Problem("invisible", where, f"the {kind} has neither fill nor stroke",
                                f"Give {where} a 'fill' or a 'stroke' colour."))
    if layer.get("stroke") not in (None, "none") and not (_number(layer.get("stroke_width", 1)) and
                                                          layer.get("stroke_width", 1) > 0):
        problems.append(Problem("bad_stroke_width", f"{where}.stroke_width", "stroke_width must be a positive number",
                                f"Set {where}.stroke_width to a width in pixels."))
    if layer.get("cap", "butt") not in CAPS:
        problems.append(Problem("bad_cap", f"{where}.cap", f"cap {layer.get('cap')!r} is unknown",
                                f"Set {where}.cap to butt, round or square."))
    if layer.get("join", "miter") not in JOINS:
        problems.append(Problem("bad_join", f"{where}.join", f"join {layer.get('join')!r} is unknown",
                                f"Set {where}.join to miter, round or bevel."))
    trim = layer.get("trim")
    if trim is not None and not (isinstance(trim, (list, tuple)) and len(trim) == 2 and
                                 all(_number(v) and 0 <= v <= 1 for v in trim)):
        problems.append(Problem("bad_trim", f"{where}.trim", f"trim {trim!r} is not [start, end] in 0..1",
                                f"Set {where}.trim to [start, end] as fractions of the outline, for example [0, 0.5]."))
    origin = layer.get("origin", [0.5, 0.5])
    if not (isinstance(origin, (list, tuple)) and len(origin) == 2 and all(_number(v) for v in origin)):
        problems.append(Problem("bad_origin", f"{where}.origin", f"origin {origin!r} is not [fx, fy]",
                                f"Set {where}.origin to fractions of the layer box, for example [0.5, 1]."))
    scale = layer.get("scale", 1)
    if not (_number(scale) or (isinstance(scale, (list, tuple)) and len(scale) == 2 and all(_number(v) for v in scale))):
        problems.append(Problem("bad_value", f"{where}.scale", f"scale {scale!r} is not a number or [sx, sy]",
                                f"Set {where}.scale to a factor such as 1.2 or [1, 0.5]."))
    for k in ("opacity", "rotation", "x", "y"):
        if k in layer and not _number(layer[k]):
            problems.append(Problem("bad_value", f"{where}.{k}", f"{k} {layer[k]!r} is not a number",
                                    f"Set {where}.{k} to a number."))
    animate = layer.get("animate", [])
    if not isinstance(animate, list):
        return problems + [Problem("bad_type", f"{where}.animate", "animate must be a list of tracks",
                                   f"Set {where}.animate to a list of tracks.")]
    seen: set[str] = set()
    for n, track in enumerate(animate):
        tw = f"{where}.animate[{n}]"
        problems += check_track(track, fps, tw, duration, PROPERTIES)
        prop = track.get("property") if isinstance(track, dict) else None
        if prop in seen:
            problems.append(Problem("duplicate_track", tw, f"{prop} is animated twice",
                                    f"Merge the two {prop} tracks of {where} into one track with keyframes."))
        seen.add(prop)
    if "scale" in seen and seen & {"scale_x", "scale_y"}:
        problems.append(Problem("scale_conflict", f"{where}.animate", "scale and scale_x/scale_y are both animated",
                                f"Animate either 'scale' or 'scale_x' and 'scale_y' on {where}."))
    return problems


# -- eases as bezier handles ---------------------------------------------------------------------

def _s_at(x1: float, x2: float, ts: np.ndarray) -> np.ndarray:
    """Curve parameter s where x(s) = t (x is monotonic for x1, x2 in 0..1)."""
    lo, hi = np.zeros_like(ts), np.ones_like(ts)
    for _ in range(40):
        mid = (lo + hi) / 2
        x = 3 * x1 * (1 - mid) ** 2 * mid + 3 * x2 * (1 - mid) * mid ** 2 + mid ** 3
        lo, hi = np.where(x < ts, mid, lo), np.where(x < ts, hi, mid)
    return (lo + hi) / 2


def _bezier_y_at(x1: float, y1: float, x2: float, y2: float, ts: np.ndarray) -> np.ndarray:
    s = _s_at(x1, x2, ts)
    return 3 * y1 * (1 - s) ** 2 * s + 3 * y2 * (1 - s) * s ** 2 + s ** 3


def _best_y(x1: float, x2: float, target: np.ndarray) -> list[float]:
    """Least-squares y handles for fixed x handles."""
    s = _s_at(x1, x2, _TS)
    a, b = 3 * (1 - s) ** 2 * s, 3 * (1 - s) * s ** 2
    y1, y2 = np.linalg.lstsq(np.stack([a, b], 1), target - s ** 3, rcond=None)[0]
    return [x1, float(y1), x2, float(y2)]


_TS = np.linspace(0, 1, 49)


@lru_cache(maxsize=256)
def fit_bezier(ease: str, duration_s: float = 1.0) -> tuple[tuple[float, float, float, float], float]:
    """``((x1, y1, x2, y2), max_error)``: the cubic-bezier closest to ``ease`` (error in progress, 0..1)."""
    e = parse_ease(ease)
    if e.family == "cubic-bezier":
        return tuple(e.params), 0.0
    target = np.array([ease_value(e, float(t), duration_s) for t in _TS])
    if e.family == "linear":
        return (1 / 3, 1 / 3, 2 / 3, 2 / 3), 0.0

    def err(p):
        return float(np.max(np.abs(_bezier_y_at(*p, _TS) - target)))

    # start: the best of a grid of x handles, each with least-squares y handles; then refine
    grid = [i / 10 for i in range(11)] + [1 / 3, 2 / 3]
    best, best_err = None, math.inf
    for x1 in grid:
        for x2 in grid:
            trial = _best_y(x1, x2, target)
            e_trial = err(trial)
            if e_trial < best_err:
                best, best_err = trial, e_trial
    step = 0.05
    while step > 2e-4:
        improved = False
        for k in range(4):
            for sign in (1, -1):
                trial = list(best)
                trial[k] += sign * step
                if k in (0, 2):
                    trial[k] = min(1.0, max(0.0, trial[k]))
                e_trial = err(trial)
                if e_trial < best_err - 1e-9:
                    best, best_err, improved = trial, e_trial, True
        if not improved:
            step /= 2
    return tuple(round(v, 4) for v in best), round(best_err, 5)


# -- compiling -------------------------------------------------------------------------------------

@dataclass
class _Comp:
    """One dimension of a Lottie property: static value or keys, mapped as ``base + factor * value``."""

    keys: list[Key] | None
    static: float
    base: float = 0.0
    factor: float = 1.0

    def at(self, frame: float, fps: float) -> float:
        if not self.keys:
            return self.base + self.factor * self.static
        ks = self.keys
        if frame <= ks[0].frame:
            v = float(ks[0].value)
        elif frame >= ks[-1].frame:
            v = float(ks[-1].value)
        else:
            v = float(ks[-1].value)
            for a, b in zip(ks, ks[1:]):
                if a.frame <= frame <= b.frame:
                    t = (frame - a.frame) / (b.frame - a.frame)
                    v = float(a.value) + (float(b.value) - float(a.value)) * ease_value(
                        b.ease, t, (b.frame - a.frame) / fps)
                    break
        return self.base + self.factor * v


def _r(v: float) -> float:
    return round(v, 3)


def _handles(x1, y1, x2, y2, n):
    return {"o": {"x": [_r(x1)] * n, "y": [_r(y1)] * n}, "i": {"x": [_r(x2)] * n, "y": [_r(y2)] * n}}


def _property(comps: list[_Comp], fps: float, scalar: bool, where: str, notes: list[Problem]) -> dict:
    """A Lottie property from its dimensions (static, or keyframes with handles or baked)."""
    def value(frame: float) -> list[float]:
        return [_r(c.at(frame, fps)) for c in comps]

    def pack(vals):
        return vals[0] if scalar else vals

    if not any(c.keys for c in comps):
        return {"a": 0, "k": pack(value(0))}
    times = sorted({k.frame for c in comps if c.keys for k in c.keys})
    if len(times) == 1:
        return {"a": 0, "k": pack(value(times[0]))}
    n = len(comps)
    out: list[dict] = []
    for ta, tb in zip(times, times[1:]):
        va, vb = value(ta), value(tb)
        eases: set[str] = set()
        partial = False
        for c in comps:
            if not c.keys or ta >= c.keys[-1].frame or tb <= c.keys[0].frame:
                continue  # constant over this segment
            k = max(j for j, key in enumerate(c.keys) if key.frame <= ta)
            a, b = c.keys[k], c.keys[k + 1]
            if (a.frame, b.frame) == (ta, tb):
                if a.value != b.value or b.ease.family == "steps":
                    eases.add(b.ease.name)
            elif a.value != b.value:
                partial = True
        plan = _segment(eases, partial, va, vb, ta, tb, fps)
        if plan[0] == "bake":
            notes.append(Problem("baked", f"{where} frames {ta}-{tb}", plan[1],
                                 "Give the values that change together one ease over the same keyframes, or use a "
                                 "standard ease, to keep the curve editable."))
            for f in range(ta, tb):
                out.append({"t": f, "s": value(f), **_handles(1 / 3, 1 / 3, 2 / 3, 2 / 3, n)})
        elif plan[0] == "steps":
            steps = plan[1]
            for k in range(steps):
                t = ta + (tb - ta) * k / steps
                out.append({"t": _r(t), "s": [_r(a + (b - a) * k / steps) for a, b in zip(va, vb)], "h": 1})
        elif plan[0] == "hold":
            out.append({"t": ta, "s": va, "h": 1})
        else:
            out.append({"t": ta, "s": va, **_handles(*plan[1], n)})
    out.append({"t": times[-1], "s": value(times[-1])})
    return {"a": 1, "k": out}


def _segment(eases: set[str], partial: bool, va, vb, ta, tb, fps):
    if partial:
        return ("bake", "a value changes inside another value's eased segment")
    if len(eases) > 1:
        return ("bake", "values that change together use different eases: " + ", ".join(sorted(eases)))
    if not eases:
        return ("handles", (1 / 3, 1 / 3, 2 / 3, 2 / 3))
    e: Ease = parse_ease(next(iter(eases)))
    if e.family == "steps":
        return ("hold", None) if int(e.params[0]) == 1 else ("steps", int(e.params[0]))
    handles, error = fit_bezier(e.name, (tb - ta) / fps)
    change = max(abs(b - a) for a, b in zip(va, vb))
    if error * change > max(TOLERANCE, RELATIVE_TOLERANCE * change):
        return ("bake", f"{e.name} differs from its closest bezier by {error * change:.2f} units over this segment")
    return ("handles", handles)


def _box(layer: dict) -> tuple[float, float, float, float]:
    """Box of a layer at rest (no animation, no stroke), with its own x/y shift."""
    kind = layer["type"]
    if kind in ("rect", "ellipse"):
        return (float(layer.get("x", 0)), float(layer.get("y", 0)), float(layer["w"]), float(layer["h"]))
    if kind == "group":
        boxes = [_box(c) for c in layer["layers"]]
        x0 = min(b[0] for b in boxes)
        y0 = min(b[1] for b in boxes)
        x1 = max(b[0] + b[2] for b in boxes)
        y1 = max(b[1] + b[3] for b in boxes)
        dx, dy = float(layer.get("x", 0)), float(layer.get("y", 0))
        return (x0 + dx, y0 + dy, x1 - x0, y1 - y0)
    b = subpaths_box(_subpaths(layer))
    return b if b else (0.0, 0.0, 0.0, 0.0)


def _subpaths(layer: dict) -> list[dict]:
    kind = layer["type"]
    dx, dy = float(layer.get("x", 0)), float(layer.get("y", 0))
    if kind == "path" and "d" in layer:
        subs = parse_path(str(layer["d"]))
    else:
        subs = polyline(layer["points"], kind == "polygon" or (kind == "path" and layer.get("closed", False)))
    if dx or dy:
        subs = [{**s, "v": [[x + dx, y + dy] for x, y in s["v"]]} for s in subs]
    return subs


def stroke_pad(layer: dict) -> float:
    return float(layer.get("stroke_width", 1)) / 2 if layer.get("stroke") not in (None, "none") else 0.0


def content_box(scene: dict) -> tuple[float, float, float, float]:
    """``(x, y, w, h)`` around every layer at rest, strokes included (animation not included)."""
    boxes = []

    def walk(layers, pad=0.0):
        for layer in layers:
            if layer["type"] == "group":
                walk(layer["layers"], pad)
            else:
                x, y, w, h = _box(layer)
                p = stroke_pad(layer)
                boxes.append((x - p, y - p, x + w + p, y + h + p))
    walk(scene["layers"])
    x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
    x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
    return (x0, y0, x1 - x0, y1 - y0)


def _keys_by_prop(layer: dict, fps: float) -> dict[str, list[Key]]:
    return {t["property"]: track_keys(t, fps) for t in layer.get("animate", [])}


def _transform(layer: dict, fps: float, where: str, notes: list[Problem], three_d: bool) -> dict:
    """Lottie transform: pivot from ``origin``, position, scale, rotation, opacity."""
    bx, by, bw, bh = _box(layer)
    ox, oy = layer.get("origin", [0.5, 0.5])
    px, py = bx + ox * bw, by + oy * bh
    keys = _keys_by_prop(layer, fps)
    scale = layer.get("scale", 1)
    sx, sy = (float(scale[0]), float(scale[1])) if isinstance(scale, (list, tuple)) else (float(scale), float(scale))
    kx = keys.get("scale_x", keys.get("scale"))
    ky = keys.get("scale_y", keys.get("scale"))
    pos = [_Comp(keys.get("x"), 0.0, px), _Comp(keys.get("y"), 0.0, py)]
    sc = [_Comp(kx, sx, 0, 100), _Comp(ky, sy, 0, 100)]
    if three_d:
        pos.append(_Comp(None, 0.0))
        sc.append(_Comp(None, 1.0, 0, 100))
    anchor = [_r(px), _r(py)] + ([0] if three_d else [])
    return {"a": {"a": 0, "k": anchor},
            "p": _property(pos, fps, False, f"{where}.x/y", notes),
            "s": _property(sc, fps, False, f"{where}.scale", notes),
            "r": _property([_Comp(keys.get("rotation"), float(layer.get("rotation", 0)))], fps, True,
                           f"{where}.rotation", notes),
            "o": _property([_Comp(keys.get("opacity"), float(layer.get("opacity", 1)), 0, 100)], fps, True,
                           f"{where}.opacity", notes)}


def _color(value) -> list[float]:
    r, g, b, _a = parse_color(value)
    return [_r(r), _r(g), _r(b), 1]


def _shape_items(layer: dict, fps: float, where: str, notes: list[Problem]) -> list[dict]:
    """Geometry, trim, stroke and fill of a leaf layer (no transform)."""
    kind = layer["type"]
    items: list[dict] = []
    if kind == "rect":
        x, y, w, h = _box(layer)
        items.append({"ty": "rc", "d": 1, "s": {"a": 0, "k": [_r(w), _r(h)]},
                      "p": {"a": 0, "k": [_r(x + w / 2), _r(y + h / 2)]}, "r": {"a": 0, "k": float(layer.get("radius", 0))}})
    elif kind == "ellipse":
        x, y, w, h = _box(layer)
        items.append({"ty": "el", "d": 1, "s": {"a": 0, "k": [_r(w), _r(h)]},
                      "p": {"a": 0, "k": [_r(x + w / 2), _r(y + h / 2)]}})
    else:
        for s in _subpaths(layer):
            items.append({"ty": "sh", "ks": {"a": 0, "k": {
                "i": [[_r(a), _r(b)] for a, b in s["i"]], "o": [[_r(a), _r(b)] for a, b in s["o"]],
                "v": [[_r(a), _r(b)] for a, b in s["v"]], "c": bool(s["c"])}}})
    keys = _keys_by_prop(layer, fps)
    trim = layer.get("trim")
    if trim is not None or "trim_start" in keys or "trim_end" in keys:
        t0, t1 = trim if trim is not None else (0, 1)
        items.append({"ty": "tm", "m": 1, "o": {"a": 0, "k": 0},
                      "s": _property([_Comp(keys.get("trim_start"), float(t0), 0, 100)], fps, True,
                                     f"{where}.trim_start", notes),
                      "e": _property([_Comp(keys.get("trim_end"), float(t1), 0, 100)], fps, True,
                                     f"{where}.trim_end", notes)})
    stroke = layer.get("stroke")
    if stroke not in (None, "none"):
        alpha = parse_color(stroke)[3]
        items.append({"ty": "st", "c": {"a": 0, "k": _color(stroke)}, "o": {"a": 0, "k": _r(alpha * 100)},
                      "w": {"a": 0, "k": float(layer.get("stroke_width", 1))},
                      "lc": CAPS[layer.get("cap", "butt")], "lj": JOINS[layer.get("join", "miter")], "ml": 4})
    fill = layer.get("fill")
    if fill not in (None, "none"):
        alpha = parse_color(fill)[3]
        items.append({"ty": "fl", "c": {"a": 0, "k": _color(fill)}, "o": {"a": 0, "k": _r(alpha * 100)}, "r": 1})
    return items


def _group(layer: dict, fps: float, where: str, notes: list[Problem], with_transform: bool) -> dict:
    if layer["type"] == "group":
        items = [_group(c, fps, f"{where}.layers[{n}]", notes, True)
                 for n, c in reversed(list(enumerate(layer["layers"])))]
        if layer.get("x") or layer.get("y"):  # a group shift moves the children
            dx, dy = float(layer.get("x", 0)), float(layer.get("y", 0))
            items = [{"ty": "gr", "it": items + [_static_tr(dx, dy)], "nm": "shift"}]
    else:
        items = _shape_items(layer, fps, where, notes)
    tr = {"ty": "tr", **_transform(layer, fps, where, notes, False)} if with_transform else _static_tr(0, 0)
    return {"ty": "gr", "nm": str(layer.get("id", layer["type"])), "it": items + [tr]}


def _static_tr(dx: float, dy: float) -> dict:
    return {"ty": "tr", "p": {"a": 0, "k": [dx, dy]}, "a": {"a": 0, "k": [0, 0]}, "s": {"a": 0, "k": [100, 100]},
            "r": {"a": 0, "k": 0}, "o": {"a": 0, "k": 100}}


def to_lottie(scene: dict, notes: list[Problem] | None = None) -> dict:
    """Lottie JSON (a dict) of a scene. Raise ``VectorError`` when ``check_vector`` finds problems.

    ``notes`` (a list) receives a ``baked`` note for every segment baked to one key per frame.
    """
    problems = check_vector(scene)
    if problems:
        raise VectorError(problems)
    notes = notes if notes is not None else []
    fps, duration = _scene_frames(scene)
    w, h = scene["size"]
    layers = []
    count = len(scene["layers"])
    for n, layer in enumerate(scene["layers"]):
        where = f"layers[{n}]"
        if layer["type"] == "group" and (layer.get("x") or layer.get("y")):
            shapes = [_group(layer, fps, where, notes, False)]
        elif layer["type"] == "group":
            shapes = [_group(c, fps, f"{where}.layers[{m}]", notes, True)
                      for m, c in reversed(list(enumerate(layer["layers"])))]
        else:
            shapes = _shape_items(layer, fps, where, notes)
        layers.append({"ddd": 0, "ind": count - n, "ty": 4, "nm": str(layer.get("id", f"{layer['type']}{n}")),
                       "sr": 1, "ks": _transform(layer, fps, where, notes, True), "ao": 0, "shapes": shapes,
                       "ip": 0, "op": duration, "st": 0, "bm": 0})
    return {"v": "5.7.0", "fr": fps, "ip": 0, "op": duration, "w": int(w), "h": int(h),
            "nm": str(scene.get("name", "scene")), "ddd": 0, "assets": [], "layers": list(reversed(layers)),
            "meta": {"g": "mcp_kdenlive.vector", **({"builder": scene["builder"]} if scene.get("builder") else {})}}


@dataclass
class VectorFile:
    """A written Lottie file: ``duration`` in scene frames, ``content`` as ``{"w", "h", "anchor"}``."""

    path: str
    duration: int
    fps: float
    content: dict
    notes: list[Problem]


def write(scene: dict, path: str | Path) -> VectorFile:
    """Write the scene as a Lottie ``.json`` file. Raise ``VectorError`` on problems."""
    notes: list[Problem] = []
    doc = to_lottie(scene, notes)
    path = Path(path)
    if path.suffix.lower() != ".json":
        raise VectorError([Problem("bad_extension", str(path), f"{path.name} does not end in .json",
                                   "Give the file a .json name; the glaxnimate producer reads Lottie from .json.")])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, separators=(",", ":")), encoding="utf-8")
    w, h = scene["size"]
    x, y, bw, bh = content_box(scene)
    content = {"w": round(bw, 1), "h": round(bh, 1), "anchor": [round((x + bw / 2) / w, 4), round((y + bh / 2) / h, 4)]}
    return VectorFile(path.as_posix(), doc["op"], doc["fr"], content, notes)


__all__ = ["CAPS", "JOINS", "PROPERTIES", "RELATIVE_TOLERANCE", "TOLERANCE", "TYPES", "VectorError", "VectorFile", "check_vector",
           "content_box", "fit_bezier", "to_lottie", "write"]
