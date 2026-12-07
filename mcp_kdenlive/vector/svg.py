"""Static SVG shapes to a vector scene: ``from_svg``.

Read: ``svg`` size (``viewBox``, else ``width``/``height``), ``g``, ``path``, ``rect`` (with
``rx``), ``circle``, ``ellipse``, ``line``, ``polyline``, ``polygon``; ``transform``
(``matrix``, ``translate``, ``scale``, ``rotate``, ``skewX``, ``skewY``); ``fill``,
``stroke``, ``stroke-width``, ``stroke-linecap``, ``stroke-linejoin``, ``opacity``,
``fill-opacity``, ``stroke-opacity`` as attributes or inline ``style``, inherited from groups.

Skipped, each named once in ``scene["notes"]``: text, images, ``use``, gradients and
patterns (``url(...)`` paints), clip paths, masks, filters, markers, dash arrays,
``<style>`` sheets and CSS classes, animation elements. Shapes with a transform other
than a plain translation become paths (a rotated rect is a path of its corners).
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from typing import Any

from .geometry import parse_color, parse_path, path_d, polyline, transform_subpaths

Matrix = tuple[float, float, float, float, float, float]
IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)
SHAPES = ("path", "rect", "circle", "ellipse", "line", "polyline", "polygon")
SKIPPED = {"text": "text (use a Kdenlive title)", "image": "images", "use": "use references",
           "linearGradient": "gradients", "radialGradient": "gradients", "pattern": "patterns",
           "clipPath": "clip paths", "mask": "masks", "filter": "filters", "marker": "markers",
           "style": "<style> sheets", "animate": "SVG animation", "animateTransform": "SVG animation",
           "symbol": "symbols", "foreignObject": "foreign objects"}
INHERITED = ("fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin", "fill-opacity", "stroke-opacity")


def _mul(m: Matrix, n: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    a2, b2, c2, d2, e2, f2 = n
    return (a * a2 + c * b2, b * a2 + d * b2, a * c2 + c * d2, b * c2 + d * d2, a * e2 + c * f2 + e, b * e2 + d * f2 + f)


def parse_transform(text: str | None) -> Matrix:
    m = IDENTITY
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0)
        elif name == "scale":
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif name == "rotate":
            r = math.radians(v[0])
            t = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif name == "skewX":
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY":
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)
    return m


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _style(el: ET.Element, inherited: dict) -> dict:
    out = dict(inherited)
    for k in INHERITED + ("opacity",):
        if el.get(k) is not None:
            out[k] = el.get(k)
    for part in (el.get("style") or "").split(";"):
        if ":" in part:
            k, v = (s.strip() for s in part.split(":", 1))
            if k in INHERITED + ("opacity",):
                out[k] = v
    return out


def _num(v: Any, default: float = 0.0) -> float:
    if v is None:
        return default
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)", str(v))
    return float(m.group(1)) if m else default


def _rect_d(x: float, y: float, w: float, h: float, rx: float, ry: float) -> str:
    if not rx and not ry:
        return f"M{x} {y} H{x + w} V{y + h} H{x} Z"
    rx, ry = min(rx or ry, w / 2), min(ry or rx, h / 2)
    return (f"M{x + rx} {y} H{x + w - rx} A{rx} {ry} 0 0 1 {x + w} {y + ry} V{y + h - ry} "
            f"A{rx} {ry} 0 0 1 {x + w - rx} {y + h} H{x + rx} A{rx} {ry} 0 0 1 {x} {y + h - ry} "
            f"V{y + ry} A{rx} {ry} 0 0 1 {x + rx} {y} Z")


def from_svg(svg_text: str, fps: float = 25, duration: Any = "2s") -> dict:
    """A scene with the static shapes of an SVG document (see the module docstring)."""
    root = ET.fromstring(svg_text)
    notes: list[str] = []
    vb = [float(v) for v in re.split(r"[\s,]+", (root.get("viewBox") or "").strip()) if v]
    if len(vb) == 4:
        ox, oy, w, h = vb
    else:
        ox, oy, w, h = 0.0, 0.0, _num(root.get("width"), 300), _num(root.get("height"), 150)
    base: Matrix = (1, 0, 0, 1, -ox, -oy)

    def note(text: str) -> None:
        if text not in notes:
            notes.append(text)

    def paint(value: str | None, opacity: float) -> Any:
        if value is None or value.strip() in ("none", "transparent"):
            return None
        if value.strip().startswith("url("):
            note("gradient or pattern paint (drawn as no paint)")
            return None
        if value.strip() == "currentColor":
            value = "black"
        try:
            r, g, b, a = parse_color(value.strip())
        except ValueError:
            note(f"colour {value!r} (drawn as no paint)")
            return None
        a *= opacity
        return "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255)) + (
            "%02x" % round(a * 255) if a < 1 else "")

    def walk(el: ET.Element, m: Matrix, style: dict) -> list[dict]:
        out: list[dict] = []
        for child in el:
            tag = _local(child.tag)
            if tag in SKIPPED:
                note(SKIPPED[tag])
                continue
            if tag in ("defs", "title", "desc", "metadata"):
                continue
            if child.get("class"):
                note("CSS classes (their styles are not read)")
            if child.get("stroke-dasharray") or "dasharray" in (child.get("style") or ""):
                note("dash arrays (drawn solid)")
            cm = _mul(m, parse_transform(child.get("transform")))
            st = _style(child, style)
            if tag in ("g", "a", "svg"):
                kids = walk(child, cm, st)
                if kids:
                    group = {"type": "group", "layers": kids}
                    if child.get("id"):
                        group["id"] = child.get("id")
                    out.append(group)
                continue
            if tag not in SHAPES:
                note(f"<{tag}> elements")
                continue
            layer = shape(child, tag, cm, st)
            if layer:
                out.append(layer)
        return out

    def shape(el: ET.Element, tag: str, m: Matrix, st: dict) -> dict | None:
        opacity = _num(st.get("opacity"), 1.0)
        fill = paint(st.get("fill", "black"), _num(st.get("fill-opacity"), 1.0) * opacity)
        stroke = paint(st.get("stroke"), _num(st.get("stroke-opacity"), 1.0) * opacity)
        if tag in ("line", "polyline"):
            fill = None
        if fill is None and stroke is None:
            return None
        g = lambda k, d=0.0: _num(el.get(k), d)  # noqa: E731
        only_shift = m[0] == 1 and m[1] == 0 and m[2] == 0 and m[3] == 1
        layer: dict
        if tag == "rect" and only_shift and not (g("rx") and g("ry") and g("rx") != g("ry")):
            layer = {"type": "rect", "x": g("x") + m[4], "y": g("y") + m[5], "w": g("width"), "h": g("height")}
            if g("rx") or g("ry"):
                layer["radius"] = g("rx") or g("ry")
        elif tag in ("circle", "ellipse") and only_shift:
            rx = g("r") if tag == "circle" else g("rx")
            ry = g("r") if tag == "circle" else g("ry")
            layer = {"type": "ellipse", "x": g("cx") - rx + m[4], "y": g("cy") - ry + m[5], "w": 2 * rx, "h": 2 * ry}
        else:
            if tag == "path":
                subs = parse_path(el.get("d") or "")
            elif tag == "rect":
                subs = parse_path(_rect_d(g("x"), g("y"), g("width"), g("height"), g("rx"), g("ry")))
            elif tag in ("circle", "ellipse"):
                rx = g("r") if tag == "circle" else g("rx")
                ry = g("r") if tag == "circle" else g("ry")
                cx, cy = g("cx"), g("cy")
                subs = parse_path(f"M{cx - rx} {cy} A{rx} {ry} 0 1 1 {cx + rx} {cy} A{rx} {ry} 0 1 1 {cx - rx} {cy} Z")
            elif tag == "line":
                subs = polyline([[g("x1"), g("y1")], [g("x2"), g("y2")]], False)
            else:
                nums = [float(v) for v in re.findall(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", el.get("points") or "")]
                pts = [nums[i:i + 2] for i in range(0, len(nums) - 1, 2)]
                if len(pts) < 2:
                    return None
                subs = polyline(pts, tag == "polygon")
            if not subs:
                return None
            layer = {"type": "path", "d": path_d(transform_subpaths(subs, m), 3)}
        if fill:
            layer["fill"] = fill
        if stroke:
            scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2])) or 1.0
            layer["stroke"] = stroke
            layer["stroke_width"] = round(_num(st.get("stroke-width"), 1.0) * scale, 3)
            if st.get("stroke-linecap") in ("butt", "round", "square"):
                layer["cap"] = st["stroke-linecap"]
            if st.get("stroke-linejoin") in ("miter", "round", "bevel"):
                layer["join"] = st["stroke-linejoin"]
        if el.get("id"):
            layer["id"] = el.get("id")
        return layer

    layers = walk(root, base, _style(root, {}))
    scene = {"size": [w, h], "fps": fps, "duration": duration, "layers": layers, "name": root.get("id", "svg")}
    if notes:
        scene["notes"] = ["skipped: " + n for n in notes]
    return scene


__all__ = ["from_svg", "parse_transform"]
