"""Geometry for vector scenes: SVG path data to cubic bezier subpaths, colours, boxes.

A subpath is ``{"v": [[x, y], ...], "i": [[dx, dy], ...], "o": [[dx, dy], ...], "c": bool}``,
the Lottie form: ``i`` and ``o`` are the in and out tangents relative to each vertex.
"""

from __future__ import annotations

import math
import re
from typing import Any

Point = tuple[float, float]

NAMED_COLORS = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "lime": "#00ff00",
    "blue": "#0000ff", "yellow": "#ffff00", "cyan": "#00ffff", "aqua": "#00ffff", "magenta": "#ff00ff",
    "fuchsia": "#ff00ff", "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "orange": "#ffa500",
    "purple": "#800080", "navy": "#000080", "teal": "#008080", "maroon": "#800000", "olive": "#808000",
}


class PathDataError(ValueError):
    """SVG path data that cannot be read; the message names the position."""


def parse_color(value: Any) -> tuple[float, float, float, float] | None:
    """RGBA in 0..1 from ``#rgb``, ``#rrggbb``, ``#rrggbbaa``, ``rgb(r,g,b)``, a basic CSS name,
    or ``[r, g, b(, a)]`` in 0..255. ``None`` and ``"none"`` give None. Raise ValueError otherwise."""
    if value is None or (isinstance(value, str) and value.strip().lower() in ("none", "transparent")):
        return None
    if isinstance(value, (list, tuple)) and len(value) in (3, 4) and all(isinstance(v, (int, float)) for v in value):
        r, g, b = (float(v) / 255 for v in value[:3])
        a = float(value[3]) if len(value) == 4 else 1.0
        if not all(0 <= c <= 1 for c in (r, g, b, a)):
            raise ValueError(f"colour {value!r}: r, g, b go from 0 to 255 and alpha from 0 to 1")
        return (r, g, b, a)
    if not isinstance(value, str):
        raise ValueError(f"colour {value!r} is not a colour")
    text = NAMED_COLORS.get(value.strip().lower(), value.strip())
    m = re.fullmatch(r"rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)\s*(?:,\s*([\d.]+)\s*)?\)", text)
    if m:
        return parse_color([float(m.group(i)) for i in (1, 2, 3)] + ([float(m.group(4))] if m.group(4) else []))
    if re.fullmatch(r"#[0-9a-fA-F]{3}", text):
        text = "#" + "".join(c * 2 for c in text[1:])
    if re.fullmatch(r"#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?", text):
        vals = [int(text[i:i + 2], 16) / 255 for i in range(1, len(text), 2)]
        return (vals[0], vals[1], vals[2], vals[3] if len(vals) == 4 else 1.0)
    raise ValueError(f"colour {value!r} is not '#rrggbb', '#rrggbbaa', 'rgb(r,g,b)' or a basic CSS name")


# -- SVG path data -------------------------------------------------------------------------

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _tokens(d: str):
    """Commands and numbers; arc flags may be packed ("a1 1 0 011 1")."""
    pos, n = 0, len(d)
    out: list[Any] = []
    while pos < n:
        ch = d[pos]
        if ch in " \t\r\n,":
            pos += 1
        elif ch.upper() in _ARGS:
            out.append(ch)
            pos += 1
        else:
            m = _NUM.match(d, pos)
            if not m:
                raise PathDataError(f"unexpected {ch!r} at position {pos} of the path data")
            out.append((m.group(0), pos))
            pos = m.end()
    return out


def _arc_to_cubics(p0: Point, rx: float, ry: float, phi_deg: float, large: bool, sweep: bool, p1: Point):
    """Cubic segments ``(c1, c2, end)`` for an SVG elliptical arc (SVG 1.1 appendix F.6)."""
    if p0 == p1:
        return []
    rx, ry = abs(rx), abs(ry)
    if rx == 0 or ry == 0:
        return [(p0, p1, p1)]
    phi = math.radians(phi_deg)
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p, y1p = cos_p * dx + sin_p * dy, -sin_p * dx + cos_p * dy
    lam = x1p ** 2 / rx ** 2 + y1p ** 2 / ry ** 2
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx ** 2 * ry ** 2 - rx ** 2 * y1p ** 2 - ry ** 2 * x1p ** 2
    den = rx ** 2 * y1p ** 2 + ry ** 2 * x1p ** 2
    coef = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        coef = -coef
    cxp, cyp = coef * rx * y1p / ry, -coef * ry * x1p / rx
    cx = cos_p * cxp - sin_p * cyp + (p0[0] + p1[0]) / 2
    cy = sin_p * cxp + cos_p * cyp + (p0[1] + p1[1]) / 2

    def angle(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = angle(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = angle((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    parts = max(1, math.ceil(abs(dt) / (math.pi / 2) - 1e-9))
    step = dt / parts
    k = 4 / 3 * math.tan(step / 4)

    def pt(t):
        x, y = rx * math.cos(t), ry * math.sin(t)
        return (cos_p * x - sin_p * y + cx, sin_p * x + cos_p * y + cy)

    def deriv(t):
        x, y = -rx * math.sin(t), ry * math.cos(t)
        return (cos_p * x - sin_p * y, sin_p * x + cos_p * y)

    out = []
    for i in range(parts):
        a, b = t1 + i * step, t1 + (i + 1) * step
        pa, pb, da, db = pt(a), pt(b), deriv(a), deriv(b)
        end = p1 if i == parts - 1 else pb
        out.append(((pa[0] + k * da[0], pa[1] + k * da[1]), (pb[0] - k * db[0], pb[1] - k * db[1]), end))
    return out


def parse_path(d: str) -> list[dict]:
    """Subpaths (Lottie form) of SVG path data: M L H V C S Q T A Z, absolute and relative."""
    toks = _tokens(d)
    subpaths: list[dict] = []
    cur: dict | None = None
    pos: Point = (0.0, 0.0)
    start: Point = (0.0, 0.0)
    last_ctrl: Point | None = None
    last_cmd = ""
    i = 0

    def num() -> float:
        nonlocal i
        if i >= len(toks) or isinstance(toks[i], str):
            raise PathDataError(f"command {cmd!r} needs more numbers")
        v = float(toks[i][0])
        i += 1
        return v

    def flag() -> bool:
        nonlocal i
        if i >= len(toks) or isinstance(toks[i], str):
            raise PathDataError(f"command {cmd!r} needs an arc flag")
        text, at = toks[i]
        if text[0] in "01" and len(text) > 1 and text[1] != ".":  # packed flags: "011" -> 0, 11
            toks[i] = (text[1:], at + 1)
            return text[0] == "1"
        i += 1
        if text not in ("0", "1"):
            raise PathDataError(f"arc flag {text!r} at position {at} is not 0 or 1")
        return text == "1"

    def begin(p: Point):
        nonlocal cur
        cur = {"v": [list(p)], "i": [[0.0, 0.0]], "o": [[0.0, 0.0]], "c": False}
        subpaths.append(cur)

    def cubic(c1: Point, c2: Point, end: Point):
        nonlocal pos
        if cur is None:
            begin(pos)
        cur["o"][-1] = [c1[0] - pos[0], c1[1] - pos[1]]
        cur["v"].append(list(end))
        cur["i"].append([c2[0] - end[0], c2[1] - end[1]])
        cur["o"].append([0.0, 0.0])
        pos = end

    cmd = ""
    while i < len(toks):
        if isinstance(toks[i], str):
            cmd = toks[i]
            i += 1
        elif not cmd:
            raise PathDataError("path data must start with a command such as 'M'")
        elif cmd in "Mm":
            cmd = "l" if cmd == "m" else "L"  # numbers after a moveto are linetos
        up, rel = cmd.upper(), cmd.islower()
        ox, oy = pos if rel else (0.0, 0.0)
        if up == "Z":
            if cur is not None:
                if len(cur["v"]) > 1 and math.dist(cur["v"][-1], cur["v"][0]) < 1e-6:
                    cur["i"][0] = cur["i"].pop()
                    cur["v"].pop()
                    cur["o"].pop()
                cur["c"] = True
            pos, cur, last_ctrl = start, None, None
            last_cmd = "Z"
            continue
        if up == "M":
            pos = (ox + num(), oy + num())
            start = pos
            begin(pos)
            last_ctrl = None
        elif up in "LHV":
            if up == "L":
                end = (ox + num(), oy + num())
            elif up == "H":
                end = ((pos[0] if rel else 0.0) + num(), pos[1])
            else:
                end = (pos[0], (pos[1] if rel else 0.0) + num())
            cubic(pos, end, end)
            last_ctrl = None
        elif up == "C":
            c1 = (ox + num(), oy + num())
            c2 = (ox + num(), oy + num())
            end = (ox + num(), oy + num())
            cubic(c1, c2, end)
            last_ctrl = c2
        elif up == "S":
            c1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "CS" else pos
            c2 = (ox + num(), oy + num())
            end = (ox + num(), oy + num())
            cubic(c1, c2, end)
            last_ctrl = c2
        elif up in "QT":
            if up == "Q":
                q = (ox + num(), oy + num())
            else:
                q = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "QT" else pos
            end = (ox + num(), oy + num())
            p0 = pos
            cubic((p0[0] + 2 / 3 * (q[0] - p0[0]), p0[1] + 2 / 3 * (q[1] - p0[1])),
                  (end[0] + 2 / 3 * (q[0] - end[0]), end[1] + 2 / 3 * (q[1] - end[1])), end)
            last_ctrl = q
        elif up == "A":
            rx, ry, phi = num(), num(), num()
            large, sweep = flag(), flag()
            end = (ox + num(), oy + num())
            for c1, c2, e in _arc_to_cubics(pos, rx, ry, phi, large, sweep, end):
                cubic(c1, c2, e)
            pos = end
            last_ctrl = None
        last_cmd = up
    return [s for s in subpaths if len(s["v"]) > 1 or s["c"]]


def polyline(points: list, closed: bool) -> list[dict]:
    pts = [[float(p[0]), float(p[1])] for p in points]
    return [{"v": pts, "i": [[0.0, 0.0] for _ in pts], "o": [[0.0, 0.0] for _ in pts], "c": bool(closed)}]


def circle_path(cx: float, cy: float, r: float, start_deg: float = -90.0, clockwise: bool = True) -> list[dict]:
    """A closed circle of four cubic arcs that starts at ``start_deg`` (-90 is the top)."""
    k = 0.5522847498 * r
    sign = 1 if clockwise else -1
    v, i, o = [], [], []
    for n in range(4):
        a = math.radians(start_deg + sign * 90 * n)
        px, py = cx + r * math.cos(a), cy + r * math.sin(a)
        tx, ty = -math.sin(a) * sign, math.cos(a) * sign  # direction of travel
        v.append([px, py])
        i.append([-tx * k, -ty * k])
        o.append([tx * k, ty * k])
    return [{"v": v, "i": i, "o": o, "c": True}]


def transform_subpaths(subpaths: list[dict], m: tuple[float, float, float, float, float, float]) -> list[dict]:
    """Apply an affine matrix ``(a, b, c, d, e, f)`` (SVG order) to subpaths."""
    a, b, c, d, e, f = m

    def p(x, y):
        return [a * x + c * y + e, b * x + d * y + f]

    def v(x, y):
        return [a * x + c * y, b * x + d * y]

    return [{"v": [p(*q) for q in s["v"]], "i": [v(*q) for q in s["i"]], "o": [v(*q) for q in s["o"]], "c": s["c"]}
            for s in subpaths]


def subpaths_box(subpaths: list[dict]) -> tuple[float, float, float, float] | None:
    """``(x, y, w, h)`` around vertices and control points (a safe outer box)."""
    xs, ys = [], []
    for s in subpaths:
        for (vx, vy), (ix, iy), (ox_, oy_) in zip(s["v"], s["i"], s["o"]):
            xs += [vx, vx + ix, vx + ox_]
            ys += [vy, vy + iy, vy + oy_]
    if not xs:
        return None
    return (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))


def path_d(subpaths: list[dict], digits: int = 2) -> str:
    """SVG path data for subpaths (absolute M, C, Z)."""
    def f(x):
        return f"{round(x, digits):g}"

    parts = []
    for s in subpaths:
        v, i, o = s["v"], s["i"], s["o"]
        parts.append(f"M{f(v[0][0])} {f(v[0][1])}")
        n = len(v)
        for k in range(1, n + (1 if s["c"] else 0)):
            a, b = v[k - 1], v[k % n]
            c1 = (a[0] + o[k - 1][0], a[1] + o[k - 1][1])
            c2 = (b[0] + i[k % n][0], b[1] + i[k % n][1])
            parts.append(f"C{f(c1[0])} {f(c1[1])} {f(c2[0])} {f(c2[1])} {f(b[0])} {f(b[1])}")
        if s["c"]:
            parts.append("Z")
    return " ".join(parts)
