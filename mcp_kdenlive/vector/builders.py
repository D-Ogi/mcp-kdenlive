"""Builders for common vector pieces. Each returns a scene (see ``lottie``) ready for ``write``.

Times are frames or strings such as ``"0.6s"``; ``size`` is the scene (and usually the
project) frame size; positions are pixels with y down. Text is not drawn in vector files
(the producer ignores text alignment): ``bar_chart`` returns ``label_boxes`` where title
clips can go.
"""

from __future__ import annotations

import functools
import inspect
import math
from typing import Any

from ..edit.spec import parse_time
from .geometry import circle_path, path_d, subpaths_box

WHITE = "#ffffff"
PALETTE = ("#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948", "#b07aa1", "#ff9da7")


def _scene(size, fps, duration, layers, name, **extra) -> dict:
    return {"size": list(size), "fps": fps, "duration": duration, "layers": layers, "name": name, **extra}


def _recorded(fn):
    """The builder's name and arguments go into the scene (``builder``) and the Lottie file's
    ``meta``, so ``variants.reframe`` can build it again for another frame size."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        scene = fn(*args, **kwargs)
        bound = sig.bind(*args, **kwargs)
        bound.apply_defaults()
        values = {k: (list(v) if isinstance(v, tuple) else v) for k, v in bound.arguments.items()}
        scene["builder"] = {"name": fn.__name__, "args": values}
        return scene
    return wrapper


def _frames(value: Any, fps: float) -> int:
    return parse_time(value, fps)


@_recorded
def line_draw(d: str, duration: Any = "1s", ease: str = "power2.inOut", size=(1920, 1080), fps: float = 25,
              stroke: str = WHITE, stroke_width: float = 8, hold: Any = "1s", start: Any = 0) -> dict:
    """A stroke drawn along SVG path data ``d`` (a trim-path reveal), then held."""
    draw, at, rest = _frames(duration, fps), _frames(start, fps), _frames(hold, fps)
    layer = {"type": "path", "id": "line", "d": d, "stroke": stroke, "stroke_width": stroke_width, "cap": "round",
             "join": "round", "animate": [{"property": "trim_end", "from": 0, "to": 1, "start": at,
                                           "duration": draw, "ease": ease}]}
    return _scene(size, fps, at + draw + rest, [layer], "line_draw")


@_recorded
def bar_chart(values: list[float], labels: list[str] | None = None, size=(1920, 1080), fps: float = 25,
              box: tuple[float, float, float, float] | None = None, colors: Any = PALETTE, gap: float = 0.3,
              grow: Any = "0.6s", stagger: Any = "0.12s", ease: str = "power3.out", hold: Any = "1.5s",
              max_value: float | None = None, radius: float = 0, baseline: str | None = WHITE) -> dict:
    """Vertical bars that grow from the baseline one after another.

    ``box`` is the chart area ``(x, y, w, h)`` (default: the middle 70 % by 60 % of the frame).
    Bar heights are ``value / max_value`` of the box height (``max_value`` defaults to the
    largest value). ``gap`` is the space between bars as a fraction of a bar slot.
    ``label_boxes`` gives ``{"text", "x", "y", "w", "h"}`` under each bar for title clips.
    """
    w, h = size
    x0, y0, bw, bh = box or (w * 0.15, h * 0.2, w * 0.7, h * 0.6)
    top = max_value if max_value is not None else max(max(values), 1e-9)
    slot = bw / max(1, len(values))
    bar_w = slot * (1 - gap)
    g, s, rest = _frames(grow, fps), _frames(stagger, fps), _frames(hold, fps)
    layers, label_boxes = [], []
    colors = [colors] if isinstance(colors, str) else list(colors)
    for n, v in enumerate(values):
        height = max(0.0, min(1.0, v / top)) * bh
        x = x0 + n * slot + (slot - bar_w) / 2
        layers.append({"type": "rect", "id": f"bar{n}", "x": round(x, 2), "y": round(y0 + bh - height, 2),
                       "w": round(bar_w, 2), "h": round(max(height, 0.01), 2), "radius": radius,
                       "fill": colors[n % len(colors)], "origin": [0.5, 1],
                       "animate": [{"property": "scale_y", "from": 0, "to": 1, "start": n * s, "duration": g,
                                    "ease": ease}]})
        if labels:
            label_boxes.append({"text": str(labels[n]) if n < len(labels) else "", "x": round(x0 + n * slot, 1),
                                "y": round(y0 + bh + 8, 1), "w": round(slot, 1), "h": round(min(60.0, h * 0.06), 1)})
    if baseline:
        layers.insert(0, {"type": "line", "id": "baseline", "points": [[x0, y0 + bh], [x0 + bw, y0 + bh]],
                          "stroke": baseline, "stroke_width": 3})
    total = (len(values) - 1) * s + g + rest
    extra = {"label_boxes": label_boxes} if labels else {}
    return _scene(size, fps, total, layers, "bar_chart", **extra)


@_recorded
def progress_ring(value: float, size=(1920, 1080), fps: float = 25, center: tuple[float, float] | None = None,
                  radius: float = 160, stroke_width: float = 24, color: str = "#4e79a7",
                  track_color: str | None = "#ffffff33", duration: Any = "1s", ease: str = "power2.out",
                  hold: Any = "1s") -> dict:
    """A ring that fills clockwise from the top to ``value`` (0..1) over a faint full ring."""
    cx, cy = center or (size[0] / 2, size[1] / 2)
    d = path_d(circle_path(cx, cy, radius))
    run, rest = _frames(duration, fps), _frames(hold, fps)
    layers = []
    if track_color:
        layers.append({"type": "path", "id": "track", "d": d, "stroke": track_color, "stroke_width": stroke_width})
    layers.append({"type": "path", "id": "ring", "d": d, "stroke": color, "stroke_width": stroke_width, "cap": "round",
                   "animate": [{"property": "trim_end", "from": 0, "to": max(0.0, min(1.0, float(value))),
                                "duration": run, "ease": ease}]})
    return _scene(size, fps, run + rest, layers, "progress_ring")


@_recorded
def underline(width: float, x: float | None = None, y: float | None = None, size=(1920, 1080), fps: float = 25,
              thickness: float = 8, color: str = WHITE, duration: Any = "0.5s", ease: str = "power3.out",
              hold: Any = "1s", from_side: str = "left") -> dict:
    """A bar of ``width`` that grows from ``from_side`` (left, right or center); ``x``, ``y`` is its left end."""
    w, h = size
    x = (w - width) / 2 if x is None else x
    y = h * 0.62 if y is None else y
    origin = {"left": [0, 0.5], "right": [1, 0.5], "center": [0.5, 0.5]}[from_side]
    run, rest = _frames(duration, fps), _frames(hold, fps)
    layer = {"type": "rect", "id": "underline", "x": x, "y": y - thickness / 2, "w": width, "h": thickness,
             "radius": thickness / 2, "fill": color, "origin": origin,
             "animate": [{"property": "scale_x", "from": 0, "to": 1, "duration": run, "ease": ease}]}
    return _scene(size, fps, run + rest, [layer], "underline")


@_recorded
def box_reveal(w: float, h: float, x: float | None = None, y: float | None = None, size=(1920, 1080),
               fps: float = 25, color: str = WHITE, duration: Any = "0.4s", cover: Any = "0.2s",
               ease: str = "power3.inOut", out: bool = True, hold: Any = "0s") -> dict:
    """A box that wipes in from the left, stays for ``cover``, then wipes out to the right.

    Put a title under it on a lower track, starting when the box covers it, to reveal the
    title. With ``out=False`` the box stays.
    """
    fw, fh = size
    x = (fw - w) / 2 if x is None else x
    y = (fh - h) / 2 if y is None else y
    run, stay, rest = _frames(duration, fps), _frames(cover, fps), _frames(hold, fps)
    anim = [{"property": "scale_x", "keyframes": [{"at": 0, "value": 0}, {"at": run, "value": 1, "ease": ease}]}]
    total = run + stay + rest
    if out:
        t2, t3 = run + stay, 2 * run + stay
        anim[0]["keyframes"] += [{"at": t2, "value": 1, "ease": "none"}, {"at": t3, "value": 0, "ease": ease}]
        anim.append({"property": "x", "keyframes": [{"at": t2, "value": 0}, {"at": t3, "value": w, "ease": ease}]})
        total = t3 + rest
    layer = {"type": "rect", "id": "box", "x": x, "y": y, "w": w, "h": h, "fill": color, "origin": [0, 0.5],
             "animate": anim}
    return _scene(size, fps, total, [layer], "box_reveal")


@_recorded
def arrow(start: tuple[float, float], end: tuple[float, float], size=(1920, 1080), fps: float = 25,
          color: str = WHITE, stroke_width: float = 8, head: float = 28, duration: Any = "0.6s",
          ease: str = "power2.inOut", hold: Any = "1s", curve: float = 0.0) -> dict:
    """A line drawn from ``start`` to ``end``, then its head pops in at the tip.

    ``curve`` bends the shaft sideways by that fraction of its length (0 is straight).
    """
    (x0, y0), (x1, y1) = start, end
    length = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    if curve:
        mx, my = (x0 + x1) / 2 - uy * curve * length, (y0 + y1) / 2 + ux * curve * length
        d = f"M{x0:g} {y0:g} Q{mx:g} {my:g} {x1:g} {y1:g}"
        tx, ty = x1 - mx, y1 - my
        norm = math.hypot(tx, ty) or 1.0
        ux, uy = tx / norm, ty / norm
    else:
        d = f"M{x0:g} {y0:g} L{x1:g} {y1:g}"
    run, rest = _frames(duration, fps), _frames(hold, fps)
    pop = max(1, round(run * 0.3))
    ang = math.radians(28)
    left = (x1 - head * (ux * math.cos(ang) - uy * math.sin(ang)), y1 - head * (uy * math.cos(ang) + ux * math.sin(ang)))
    right = (x1 - head * (ux * math.cos(ang) + uy * math.sin(ang)), y1 - head * (uy * math.cos(ang) - ux * math.sin(ang)))
    pts = [list(left), [x1, y1], list(right)]
    box = subpaths_box([{"v": pts, "i": [[0, 0]] * 3, "o": [[0, 0]] * 3, "c": False}])
    origin = [(x1 - box[0]) / box[2] if box[2] else 0.5, (y1 - box[1]) / box[3] if box[3] else 0.5]
    layers = [
        {"type": "path", "id": "shaft", "d": d, "stroke": color, "stroke_width": stroke_width, "cap": "round",
         "animate": [{"property": "trim_end", "from": 0, "to": 1, "duration": run, "ease": ease}]},
        {"type": "line", "id": "head", "points": pts, "stroke": color, "stroke_width": stroke_width, "cap": "round",
         "join": "round", "origin": origin,
         "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0}, {"at": run - pop, "value": 0},
                                                          {"at": run, "value": 1, "ease": "back.out"}]}]},
    ]
    return _scene(size, fps, run + rest, layers, "arrow")


__all__ = ["PALETTE", "arrow", "bar_chart", "box_reveal", "line_draw", "progress_ring", "underline"]
