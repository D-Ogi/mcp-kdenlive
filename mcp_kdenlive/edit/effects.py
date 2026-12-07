"""``effects`` on a clip: friendly names, parameters, animation (plan items M1, M14).

A clip's ``effects`` is a list, applied in order (the first is applied first)::

    {"id": "soft", "effect": "blur", "params": {"radius": 6},
     "animate": [{"property": "radius", "from": 0, "to": 6, "duration": "0.5s"}], "enabled": true}

- ``effect`` is a friendly name from ``EFFECTS`` (resolved to the MLT service and the
  Kdenlive effect id), ``"placebo.shader"`` for a converted shader (``"shader"``: the
  ``.hook`` file from ``shaders.convert_shadertoy(...).write``), or any other effect id with
  ``"raw": true`` (parameters passed through unchecked, MLT property names).
- ``params`` use the friendly units in the table; ``animate`` tracks use the same format and
  eases as clip motion, with a parameter name as ``property``, times from the clip start.
  A track compiles to an MLT animation string; native ease types where MLT has them,
  otherwise one key per frame with a ``baked`` note.
- ``enabled: false`` keeps the effect but switches it off (MLT ``disable=1``).

Each table entry was measured with melt on 2026-12-07 (a red and grey test picture, pixels
read back; ``tests/test_effects.py`` renders them again): ``blur`` (``avfilter.gblur``,
``av.sigma`` across and ``av.sigmaV`` down in pixels; 0 in one of them blurs the other way only), ``brightness`` (``brightness``, ``level`` 1 = unchanged),
``saturation`` (``frei0r.saturat0r``: 0.125 is unchanged, so ``amount`` 1 maps to 0.125),
``tint`` (``frei0r.tint0r``), ``crop`` and the rect ``mask`` (``qtcrop``: a rect ``x y w h`` with
transparent padding; ``radius`` is a fraction of half the shorter side for corners; qtcrop's
own ``circle=1`` ignores the rect and always draws at the frame centre, so it is not used),
the circle and ellipse ``mask`` (``frei0r.alpha0ps_alphaspot``, see ``ALPHASPOT``), ``fade_in`` and
``fade_out`` (``brightness`` with an animated ``level`` from or to black, or ``alpha`` for
transparency). ``LIVE`` records which Kdenlive ids a live run has seen.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .animate import EASE_MAP, Key, _join, _num, check_track, compile_track, ease_value, track_keys
from .spec import Problem, TimeFormatError, parse_time

# ``mlt`` is read-only: describe returns it, apply recompiles it from the other fields.
EFFECT_FIELDS = ("id", "effect", "params", "animate", "enabled", "shader", "raw", "managed", "mlt")
SHADER = "placebo.shader"


@dataclass(frozen=True)
class Param:
    """One friendly parameter: ``kind`` number, color, choice or time; range; default; animatable."""

    kind: str = "number"
    lo: float | None = None
    hi: float | None = None
    default: Any = None
    animatable: bool = False
    choices: tuple[str, ...] = ()
    unit: str = ""


@dataclass(frozen=True)
class Spec:
    service: str          # MLT filter
    kdenlive: str         # Kdenlive effect id for add_clip_effect
    params: dict[str, Param]
    summary: str
    kind: str = "video"


EFFECTS: dict[str, Spec] = {
    "blur": Spec("avfilter.gblur", "avfilter.gblur",
                 {"radius": Param("number", 0, 600, 4, True, unit="px, gaussian sigma"),
                  "direction": Param("choice", default="both", choices=("both", "horizontal", "vertical"))},
                 "Gaussian blur; CSS filter: blur(). direction horizontal or vertical smears one way."),
    "brightness": Spec("brightness", "brightness",
                       {"level": Param("number", 0, 15, 1, True, unit="factor, 1 = unchanged")},
                       "Multiply the picture; CSS filter: brightness()."),
    "saturation": Spec("frei0r.saturat0r", "frei0r.saturat0r",
                       {"amount": Param("number", 0, 8, 1, True, unit="factor, 0 = grey, 1 = unchanged")},
                       "Colour saturation; CSS filter: saturate() and grayscale() (amount 0)."),
    "tint": Spec("frei0r.tint0r", "frei0r.tint0r",
                 {"black": Param("color", default="#000000"), "white": Param("color", default="#80ff80"),
                  "amount": Param("number", 0, 1, 0.25, True, unit="0..1")},
                 "Map dark to one colour and light to another; CSS filter: sepia() with black '#000000', "
                 "white '#ffe4b0', amount 1."),
    "crop": Spec("qtcrop", "qtcrop",
                 {k: Param("number", 0, None, 0, True, unit="px") for k in ("left", "right", "top", "bottom")},
                 "Cut the edges away (transparent); CSS clip-path: inset()."),
    "mask": Spec("qtcrop", "qtcrop",
                 {"shape": Param("choice", default="rect", choices=("rect", "circle", "ellipse")),
                  "x": Param("number", None, None, 0, True, unit="px, rect left"),
                  "y": Param("number", None, None, 0, True, unit="px, rect top"),
                  "w": Param("number", 0, None, None, True, unit="px, rect width"),
                  "h": Param("number", 0, None, None, True, unit="px, rect height"),
                  "radius": Param("number", 0, None, 0, True, unit="px, rect corner radius"),
                  "cx": Param("number", None, None, None, True, unit="px, circle or ellipse centre"),
                  "cy": Param("number", None, None, None, True, unit="px, circle or ellipse centre"),
                  "r": Param("number", 0, None, None, True, unit="px, circle radius"),
                  "rx": Param("number", 0, None, None, True, unit="px, ellipse half width"),
                  "ry": Param("number", 0, None, None, True, unit="px, ellipse half height"),
                  "rotation": Param("number", -180, 180, 0, True, unit="degrees clockwise, ellipse"),
                  "feather": Param("number", 0, None, 0, True,
                                   unit="px, soft edge inside the circle or ellipse")},
                 "Show only a rect (optionally rounded), a circle or an ellipse; CSS clip-path: inset(), "
                 "circle(), ellipse()."),
    "fade_in": Spec("brightness", "fade_from_black",
                    {"duration": Param("time", default="0.5s"),
                     "from": Param("choice", default="black", choices=("black", "transparent"))},
                    "Fade the picture in from black or from transparent."),
    "fade_out": Spec("brightness", "fade_to_black",
                     {"duration": Param("time", default="0.5s"),
                      "to": Param("choice", default="black", choices=("black", "transparent"))},
                     "Fade the picture out to black or to transparent."),
}
"""Friendly name -> MLT service, Kdenlive id, parameters (see the module docstring)."""

ALPHASPOT = "frei0r.alpha0ps_alphaspot"
"""Circle and ellipse masks. Measured with melt on 2026-12-07 (160x90, alpha read back by pixel):
``Shape`` 0 rectangle, 0.38 ellipse, 0.62 triangle, 1 diamond (Kdenlive's list values);
``Position X``/``Y`` is the centre as a fraction of the frame width/height; ``Size X``/``Y`` is
the half width/height as a fraction of the frame width/height (values past 0..1 work);
``Tilt`` 0.5 is upright and the angle is ``(tilt - 0.5) * 360`` degrees clockwise on screen;
``Transition width`` is a ramp inside the edge, a fraction of each half axis (alpha 0 at the
edge, full at ``(1 - tw)`` of the radius); ``Min``/``Max`` are the alpha outside/inside;
``Operation`` 0 writes (replaces the clip's alpha), 0.3 max, 0.5 min (keeps the clip's own
alpha inside: a title stays a title), 0.7 add, 1 subtract. The mask uses min. ``Size`` 0
draws a default-sized shape (not nothing), so sizes are floored at ``SIZE_FLOOR``; a radius of
0 then still shows the one centre pixel."""
SIZE_FLOOR = 0.0001

LIVE: dict[str, bool] = {"qtblend": True}
"""Kdenlive effect ids a live run has seen work through ``add_clip_effect`` (2026-12-07)."""


def friendly_names() -> str:
    return ", ".join(list(EFFECTS) + [SHADER])


# -- checking ------------------------------------------------------------------------------------

def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _param_problems(name: str, spec: Spec, params: dict, where: str, fps: float) -> list[Problem]:
    problems = []
    for key, value in params.items():
        p = spec.params.get(key)
        w = f"{where}.params.{key}"
        if p is None:
            problems.append(Problem("unknown_param", w, f"{name} has no parameter {key!r}",
                                    f"Use one of {', '.join(spec.params)} for {name}."))
            continue
        if p.kind == "number":
            if not _is_number(value):
                problems.append(Problem("bad_value", w, f"{key} = {value!r} is not a number",
                                        f"Set {w} to a number ({p.unit})."))
            elif (p.lo is not None and value < p.lo) or (p.hi is not None and value > p.hi):
                rng = f"{p.lo if p.lo is not None else '-inf'} to {p.hi if p.hi is not None else 'inf'}"
                problems.append(Problem("out_of_range", w, f"{key} = {value} is outside {rng}",
                                        f"Set {w} to a value from {rng} ({p.unit})."))
        elif p.kind == "choice" and value not in p.choices:
            problems.append(Problem("bad_value", w, f"{key} = {value!r} is not one of {', '.join(p.choices)}",
                                    f"Set {w} to one of {', '.join(p.choices)}."))
        elif p.kind == "color":
            try:
                _hex(value)
            except ValueError as exc:
                problems.append(Problem("bad_color", w, str(exc), f"Set {w} to a colour such as '#ff8800'."))
        elif p.kind == "time":
            try:
                if parse_time(value, fps) <= 0:
                    raise TimeFormatError("not positive")
            except (TimeFormatError, TypeError, ValueError):
                problems.append(Problem("bad_time", w, f"{key} = {value!r} is not a positive time",
                                        f"Set {w} to frames or a time such as '0.5s'."))
    return problems


def _hex(value: Any) -> str:
    from ..vector.geometry import parse_color
    rgba = parse_color(value)
    if rgba is None:
        raise ValueError(f"colour {value!r} is 'none'")
    return "#%02x%02x%02x" % tuple(round(c * 255) for c in rgba[:3])


def _shader_params(effect: dict) -> dict | None:
    """Declared params of the shader (from ``<name>.json`` beside the hook), or None when unknown."""
    hook = Path(str(effect.get("shader", "")))
    desc = hook.with_suffix(".json")
    try:
        data = json.loads(desc.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return {str(p.get("name", p.get("id", ""))).removeprefix("shader_param."): p for p in data.get("params", [])}


def check_effects(effects: Any, fps: float, where: str, clip_duration: int | None = None) -> list[Problem]:
    """Problems in a clip's ``effects`` list, each with a fix line. Empty means valid."""
    from .validate import _unknown_fields
    if not isinstance(effects, list):
        return [Problem("bad_type", f"{where}.effects", "effects must be a list",
                        f"Set {where}.effects to a list of {{'id', 'effect', 'params'}} objects.")]
    problems: list[Problem] = []
    ids, kdenlive_ids = set(), {}
    for i, e in enumerate(effects):
        w = f"{where}.effects[{i}]"
        if not isinstance(e, dict):
            problems.append(Problem("bad_type", w, "an effect must be an object", f"Set {w} to {{'id', 'effect'}}."))
            continue
        problems += _unknown_fields(e, EFFECT_FIELDS, w)
        eid = e.get("id")
        if not isinstance(eid, str) or not eid:
            problems.append(Problem("missing_field", f"{w}.id", "an effect needs an id",
                                    f"Give {w} an 'id' such as 'blur1'; the id keeps the effect across applies."))
        elif eid in ids:
            problems.append(Problem("duplicate_id", f"{w}.id", f"effect id {eid!r} is used twice on this clip",
                                    f"Give {w} an id no other effect of this clip has."))
        ids.add(eid)
        name = e.get("effect")
        params = e.get("params", {})
        if not isinstance(params, dict):
            problems.append(Problem("bad_type", f"{w}.params", "params must be an object",
                                    f"Set {w}.params to {{name: value}}."))
            params = {}
        if not isinstance(e.get("enabled", True), bool):
            problems.append(Problem("bad_type", f"{w}.enabled", "enabled must be true or false",
                                    f"Set {w}.enabled to true or false."))
        animatable: set[str] = set()
        if e.get("raw"):
            if not isinstance(name, str) or not name:
                problems.append(Problem("unknown_effect", f"{w}.effect", "a raw effect needs an effect id",
                                        f"Set {w}.effect to an MLT or Kdenlive effect id."))
            animatable = set(params)
            kid = name
        elif name == SHADER:
            if not str(e.get("shader", "")).lower().endswith(".hook"):
                problems.append(Problem("missing_field", f"{w}.shader", "a shader effect needs its .hook file",
                                        f"Set {w}.shader to the .hook path that ShaderEffect.write returned."))
            declared = _shader_params(e)
            if declared is not None:
                for key in params:
                    if key not in declared:
                        problems.append(Problem("unknown_param", f"{w}.params.{key}", f"the shader has no parameter {key!r}",
                                                f"Use one of {', '.join(declared) or '(none)'}."))
            animatable = {k for k, v in params.items() if _is_number(v)}
            kid = SHADER
        elif name in EFFECTS:
            spec = EFFECTS[name]
            problems += _param_problems(name, spec, params, w, fps)
            problems += _shape_problems(name, params, w)
            animatable = {k for k, p in spec.params.items() if p.animatable}
            kid = _kdenlive_id(name, params)
        else:
            problems.append(Problem("unknown_effect", f"{w}.effect", f"effect {name!r} is not known",
                                    f"Set {w}.effect to one of {friendly_names()}, or add 'raw': true to pass an "
                                    "effect id unchecked."))
            continue
        if kid in kdenlive_ids:
            problems.append(Problem("duplicate_effect_id", w,
                                    f"{name!r} and {kdenlive_ids[kid]!r} are the same Kdenlive effect ({kid})",
                                    f"Keep one of the two effects that use {kid} on this clip; Kdenlive addresses "
                                    "effects by id."))
        kdenlive_ids[kid] = name
        tracks = e.get("animate", [])
        if not isinstance(tracks, list):
            problems.append(Problem("bad_type", f"{w}.animate", "animate must be a list of tracks",
                                    f"Set {w}.animate to a list of tracks."))
            continue
        for j, track in enumerate(tracks):
            tw = f"{w}.animate[{j}]"
            allowed = tuple(sorted(animatable)) or ("(none)",)
            problems += check_track(track, fps, tw, clip_duration, allowed)
    return problems


def _shape_problems(name: str, params: dict, w: str) -> list[Problem]:
    if name != "mask":
        return []
    shape = params.get("shape", "rect")
    need, extra = _MASK_FIELDS.get(shape, ((), ()))
    allowed = set(need) | set(extra) | {"shape"}
    out = [Problem("missing_field", f"{w}.params.{k}", f"a {shape} mask needs {k!r}",
                   f"Add {w}.params.{k} in pixels.") for k in need if k not in params]
    out += [Problem("unknown_param", f"{w}.params.{k}", f"{k!r} does not belong to a {shape} mask",
                    f"Remove {w}.params.{k}; a {shape} mask takes {', '.join(need)}"
                    + (f" and optionally {', '.join(extra)}." if extra else "."))
            for k in params if k not in allowed and k in EFFECTS["mask"].params]
    return out


_MASK_FIELDS = {"rect": (("x", "y", "w", "h"), ("radius",)),
                "circle": (("cx", "cy", "r"), ("feather",)),
                "ellipse": (("cx", "cy", "rx", "ry"), ("rotation", "feather"))}


def _kdenlive_id(name: str, params: dict) -> str:
    if name == "mask" and params.get("shape", "rect") in ("circle", "ellipse"):
        return ALPHASPOT
    return EFFECTS[name].kdenlive


# -- compiling ---------------------------------------------------------------------------------------

@dataclass
class Compiled:
    service: str
    kdenlive: str
    properties: dict[str, str]
    notes: list[Problem] = field(default_factory=list)


def _keys(track: dict, fps: float) -> list[Key]:
    return track_keys(track, fps)


def _scaled_track(track: dict, scale: float, offset: float = 0.0, floor: float | None = None) -> dict:
    def v(x):
        x = float(x) * scale + offset
        return x if floor is None else max(floor, x)
    out = {"property": track["property"], "keyframes": [
        {"at": k["at"], "value": v(k["value"]), "ease": k["ease"]} for k in track["keyframes"]]}
    if track.get("exact"):
        out["exact"] = True
    return out


def _scalar(value: float, track: dict | None, fps: float, scale: float, where: str, notes: list,
            offset: float = 0.0, floor: float | None = None) -> str:
    if track is None:
        v = value * scale + offset
        return _num(v if floor is None else max(floor, v))
    c = compile_track(_scaled_track(track, scale, offset, floor), fps, where=where)
    notes += c.notes
    return c.animation


def _combine(static: dict[str, float], tracks: dict[str, dict], fps: float, fmt, where: str,
             notes: list) -> str:
    """One MLT string from several animated numbers (a rect): native when they share keys and eases."""
    if not tracks:
        return fmt(static)
    keys = {k: _keys(t, fps) for k, t in tracks.items()}
    frames = sorted({k.frame for ks in keys.values() for k in ks})

    def value(name: str, frame: int) -> float:
        ks = keys.get(name)
        if not ks:
            return static[name]
        if frame <= ks[0].frame:
            return float(ks[0].value)
        for a, b in zip(ks, ks[1:]):
            if a.frame <= frame <= b.frame:
                t = (frame - a.frame) / (b.frame - a.frame)
                return float(a.value) + (float(b.value) - float(a.value)) * ease_value(b.ease, t, (b.frame - a.frame) / fps)
        return float(ks[-1].value)

    def at(frame: int) -> str:
        return fmt({n: value(n, frame) for n in static})

    shared = all([k.frame for k in ks] == frames for ks in keys.values())
    eases_ok = shared and all(len({ks[i].ease.name for ks in keys.values()}) == 1 for i in range(1, len(frames)))
    first = next(iter(keys.values()))
    if eases_ok and all(first[i].ease.native is not None for i in range(1, len(frames))):
        items = [(f, EASE_MAP[first[i + 1].ease.name] if i + 1 < len(frames) else "", at(f))
                 for i, f in enumerate(frames)]
        return _join(items)
    notes.append(Problem("baked", f"{where} frames {frames[0]}-{frames[-1]}",
                         "values of one box change with different keyframes or eases, so the box is baked to one "
                         "key per frame",
                         "Give the values that make one box (x, y, w and h, the four crop sides, or a "
                         "mask's radii and feather) the same keyframe times and one named ease to keep it "
                         "editable."))
    return _join([(f, "", at(f)) for f in range(frames[0], frames[-1] + 1)])


def compile_effect(e: dict, fps: float, clip_duration: int, frame_size: tuple[int, int],
                   where: str = "") -> Compiled:
    """MLT properties of one valid effect (see ``check_effects``)."""
    name = e["effect"]
    params = dict(e.get("params") or {})
    from .animate import canonical_track
    tracks = {t["property"]: (t if "keyframes" in t and all("ease" in k for k in t["keyframes"])
                              else canonical_track(t, fps)) for t in e.get("animate") or []}
    notes: list[Problem] = []
    props: dict[str, str] = {}
    w = f"{where}{e['id']}."
    if e.get("raw"):
        service = kid = name
        for k, v in params.items():
            props[k] = _scalar(v, tracks.get(k), fps, 1.0, w, notes) if _is_number(v) else str(v)
    elif name == SHADER:
        from ..shaders.shadertoy import color_properties
        service = kid = SHADER
        # the real path for Kdenlive; the preview sends the text instead (melt_paths.shader_text)
        props["shader_path"] = str(Path(str(e["shader"])).resolve())
        for k, v in params.items():
            if _is_number(v):
                props[f"shader_param.{k}"] = _scalar(v, tracks.get(k), fps, 1.0, w, notes)
            elif isinstance(v, bool):
                props[f"shader_param.{k}"] = "1" if v else "0"
            else:
                colour = color_properties(k, v, fps)
                props.update(colour)
                notes += colour.problems
    else:
        spec = EFFECTS[name]
        service, kid = spec.service, spec.kdenlive
        full = {k: (params[k] if k in params else p.default) for k, p in spec.params.items()}
        fw, fh = frame_size
        if name == "blur":
            # Kdenlive's gblur defaults av.sigmaV to 10 and av.planes to 7 (no alpha): set both.
            sigma = _scalar(full["radius"], tracks.get("radius"), fps, 1.0, w, notes)
            props["av.sigma"] = "0" if full["direction"] == "vertical" else sigma
            props["av.sigmaV"] = "0" if full["direction"] == "horizontal" else sigma
            props["av.planes"] = "15"
        elif name == "brightness":
            props["level"] = _scalar(full["level"], tracks.get("level"), fps, 1.0, w, notes)
        elif name == "saturation":
            props["Saturation"] = _scalar(full["amount"], tracks.get("amount"), fps, 0.125, w, notes)
        elif name == "tint":
            props["Map black to"] = _hex(full["black"])
            props["Map white to"] = _hex(full["white"])
            props["Tint amount"] = _scalar(full["amount"], tracks.get("amount"), fps, 1.0, w, notes)
        elif name == "crop":
            sides = {k: float(full[k]) for k in ("left", "right", "top", "bottom")}

            def fmt(v):
                return f"{_num(v['left'])} {_num(v['top'])} {_num(fw - v['left'] - v['right'])} " \
                       f"{_num(fh - v['top'] - v['bottom'])}"
            props["rect"] = _combine(sides, {k: t for k, t in tracks.items() if k in sides}, fps, fmt, w + "crop", notes)
            props["color"] = "#00000000"
        elif name == "mask":
            props["color"] = "#00000000"
            if full["shape"] == "rect":
                box = {k: float(full[k]) for k in ("x", "y", "w", "h")}
                props["rect"] = _combine(box, {k: t for k, t in tracks.items() if k in box}, fps,
                                         lambda v: " ".join(_num(v[k]) for k in ("x", "y", "w", "h")), w + "mask", notes)
                half = min(float(full["w"]), float(full["h"])) / 2 or 1.0
                props["radius"] = _scalar(float(full["radius"]), tracks.get("radius"), fps, 1 / half, w, notes)
                props["circle"] = "0"
            else:
                service = kid = ALPHASPOT
                props.clear()
                circle = full["shape"] == "circle"
                rx_name, ry_name = ("r", "r") if circle else ("rx", "ry")
                props["Shape"] = "0.38"
                props["Position X"] = _scalar(float(full["cx"]), tracks.get("cx"), fps, 1 / fw, w, notes)
                props["Position Y"] = _scalar(float(full["cy"]), tracks.get("cy"), fps, 1 / fh, w, notes)
                # Size 0 reads as a default-sized shape, so a zero radius is kept just above 0
                # (one centre pixel stays visible).
                props["Size X"] = _scalar(float(full[rx_name]), tracks.get(rx_name), fps, 1 / fw, w, notes,
                                          floor=SIZE_FLOOR)
                props["Size Y"] = _scalar(float(full[ry_name]), tracks.get(ry_name), fps, 1 / fh, w, notes,
                                          floor=SIZE_FLOOR)
                props["Tilt"] = _scalar(float(full["rotation"]), tracks.get("rotation"), fps, 1 / 360, w, notes,
                                        offset=0.5)
                soft = {k: float(full[k]) for k in dict.fromkeys(("feather", rx_name, ry_name))}

                def ramp(v):
                    radius = min(v[rx_name], v[ry_name])
                    return _num(min(1.0, v["feather"] / radius) if radius > 0 else 0.0)
                props["Transition width"] = _combine(soft, {k: t for k, t in tracks.items() if k in soft}, fps,
                                                     ramp, w + "mask", notes)
                props["Min"], props["Max"], props["Operation"] = "0", "1", "0.5"
        elif name in ("fade_in", "fade_out"):
            n = max(1, min(parse_time(full["duration"], fps), clip_duration))
            target = full.get("from") if name == "fade_in" else full.get("to")
            key = "alpha" if target == "transparent" else "level"
            last = clip_duration - 1
            props[key] = f"0=0;{n}=1" if name == "fade_in" else f"{max(0, last - n)}=1;{last}=0"
    if e.get("enabled", True) is False:
        props["disable"] = "1"
    return Compiled(service, kid, props, notes)


def canonical_effects(effects: list[dict] | None, fps: float, clip_duration: int,
                      frame_size: tuple[int, int]) -> tuple[list[dict], list[Problem]]:
    """Canonical effect entries (frames, canonical tracks, compiled ``mlt``) and the compile notes."""
    from .animate import canonical_track
    out, notes = [], []
    for e in effects or []:
        tracks = [canonical_track(t, fps) for t in e.get("animate") or []]
        entry = {"id": e["id"], "effect": e["effect"], "params": dict(e.get("params") or {}),
                 "animate": tracks, "enabled": bool(e.get("enabled", True))}
        if e.get("raw"):
            entry["raw"] = True
        if e.get("shader") is not None:
            entry["shader"] = str(e["shader"])
        if entry["effect"] in ("fade_in", "fade_out") and "duration" in entry["params"]:
            entry["params"]["duration"] = parse_time(entry["params"]["duration"], fps)
        c = compile_effect(entry, fps, clip_duration, frame_size)
        entry["mlt"] = {"service": c.service, "kdenlive": c.kdenlive, "properties": c.properties}
        entry["managed"] = bool(e.get("managed", True))
        notes += c.notes
        out.append(entry)
    return out, notes


def effect_key(e: dict) -> tuple:
    """What the planner compares to decide whether a managed effect changed."""
    return (e["effect"], json.dumps(e.get("params", {}), sort_keys=True), json.dumps(e.get("animate", []), sort_keys=True),
            e.get("enabled", True), e.get("shader"), json.dumps(e.get("mlt", {}), sort_keys=True))


__all__ = ["EFFECTS", "EFFECT_FIELDS", "LIVE", "Param", "SHADER", "Spec", "canonical_effects", "check_effects",
           "compile_effect", "effect_key", "friendly_names"]
