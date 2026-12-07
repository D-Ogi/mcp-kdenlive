"""Shadertoy ``mainImage`` code converted to a libplacebo hook effect (plan item M6).

Rules implemented here:

- Input: Shadertoy fragment code with ``void mainImage(out vec4 fragColor, in vec2 fragCoord)``.
  Output: a hook in our fork's format (``//!PARAM`` blocks first, then ``//!HOOK MAIN``)
  for MLT's ``placebo.shader`` filter, plus a descriptor in the ``ae_*.json`` format with
  ``effectId`` ``gen.<name>`` so Kdenlive shows the effect with controls.
- Coordinates: libplacebo's ``HOOKED_pos`` has y = 0 at the top (measured with melt);
  Shadertoy's ``fragCoord`` has y = 0 at the bottom. The wrapper flips y:
  ``fragCoord = vec2(pos.x, 1 - pos.y) * size``, so pixel centres sit at ``+0.5`` as in
  Shadertoy, and ``texture(iChannel0, uv)`` samples at ``(uv.x, 1 - uv.y)``.
- Uniforms: ``iResolution`` -> ``vec3(HOOKED_size, 1.0)``; ``iChannelResolution[0]`` the
  same; ``iTime`` -> dynamic param ``iTime``; ``iFrame`` -> ``int(iFrame_f + 0.5)`` over
  the dynamic param ``iFrame_f``; ``iChannel0`` -> the clip's own picture, only through
  ``texture(iChannel0, uv)``. ``iMouse``, ``iChannel1..3``, ``iDate``, ``iSampleRate``,
  ``iTimeDelta``, ``iFrameRate``, ``iChannelTime`` and other ``iChannelResolution``
  entries are problems with a fix line (see ``check_source``).
- Time: ``iTime`` (seconds) and ``iFrame_f`` (frame number) are ``//!PARAM`` blocks in the
  hook but not controls in the descriptor. The ``placebo.shader`` filter sets them from the
  frame position when no ``shader_param.iTime`` / ``shader_param.iFrame_f`` property is
  set, so time is a function of the frame and renders are repeatable. A set property
  wins: ``param_properties(..., time=..., frame=...)`` sends one only for time remapping
  (slow motion, reverse, freeze), for example ``time_animation(n, fps * 2)`` for half speed.
- Line numbers: the hook puts ``#line 1 7`` before the Shadertoy source and ``#line 1 8``
  after it, so glslang reports source-string 7 with the caller's own line numbers and
  string 8 for the wrapper. ``compile_check`` renders one frame with melt and maps the
  errors back (the filter passes the picture through and melt exits 0 on a GLSL error).
- Alpha: libplacebo hands the hook premultiplied colour and un-premultiplies the result.
  The wrapper un-premultiplies what ``texture(iChannel0, ...)`` returns (Shadertoy code
  expects straight colour) and premultiplies the result by the output alpha:
  ``keep`` = input alpha with the shader's rgb as straight colour; ``opaque`` = alpha 1;
  ``shader`` = the shader's own alpha (clamped to 0..1). rgb is clamped to 0..1.
- User params (``float``, ``color``, ``bool``): the source uses them as plain uniforms
  (a ``uniform`` declaration for them is removed). ``float`` is one ``//!PARAM``;
  ``color`` is ``<name>_r/_g/_b`` in 0..255 (the descriptor's colour convention) and the
  source's ``<name>`` becomes a ``vec3`` in 0..1; ``bool`` is a 0..1 float and the source's
  ``<name>`` becomes ``(<name> > 0.5)``. Rewrites are whole-word replacements and keep
  every line, so source line numbers stay valid.
- Colour values: ``"#RRGGBB"`` (``"#RRGGBBAA"``: alpha ignored) or ``[R, G, B]`` 0-255 for
  a constant; a list of ``{"at": frame, "value": colour}`` keyframes for an animated colour,
  which becomes three linear ``<name>_r/_g/_b`` animation strings.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.animate import _num
from ..edit.spec import Problem, TimeFormatError, parse_time

ALPHA_MODES = ("keep", "opaque", "shader")
PARAM_TYPES = ("float", "color", "bool")
TIME_PARAM, FRAME_PARAM = "iTime", "iFrame_f"
SOURCE_STRING, WRAPPER_STRING = 7, 8  # glslang source-string numbers set with #line
DEFAULT_MELT = r"F:\CraftRoot\bin\melt.exe"
_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
RESERVED = {"iTime", "iFrame", "iFrame_f", "iResolution", "iChannel0", "iChannelResolution", "fragColor",
            "fragCoord", "mainImage", "hook", "main", "HOOKED"}

UNSUPPORTED = {
    "iMouse": "it is interactive and has no value in a render; replace iMouse with params such as 'focus_x'",
    "iChannel1": "only iChannel0 (the clip's own picture) is bound; remove iChannel1",
    "iChannel2": "only iChannel0 (the clip's own picture) is bound; remove iChannel2",
    "iChannel3": "only iChannel0 (the clip's own picture) is bound; remove iChannel3",
    "iSampleRate": "audio input is not available to video effects; remove iSampleRate",
    "iChannelTime": "channel time is not available; replace iChannelTime with iTime",
    "iTimeDelta": "frame duration is not passed; replace iTimeDelta with a float param set to 1/fps",
    "iFrameRate": "frame rate is not passed; replace iFrameRate with a float param set to the project fps",
}
NON_REPEATABLE = {
    "iDate": "it reads the wall clock, so each render differs; replace iDate with iTime or a param",
}


@dataclass
class ShaderEffect:
    """Result of ``convert_shadertoy``."""

    name: str
    hook_text: str
    descriptor: dict
    problems: list[Problem] = field(default_factory=list)
    params: list[dict] = field(default_factory=list)
    uses_time: bool = False
    uses_frame: bool = False
    hook_path: Path | None = None
    source: str = ""

    @property
    def ok(self) -> bool:
        return not self.problems

    def write(self, directory: str | Path) -> tuple[Path, Path]:
        """Write ``<name>.hook`` and ``<name>.json``; return both paths."""
        out = Path(directory)
        out.mkdir(parents=True, exist_ok=True)
        hook = out / f"{self.name}.hook"
        desc = out / f"{self.name}.json"
        hook.write_text(self.hook_text, encoding="utf-8", newline="\n")
        desc.write_text(json.dumps(self.descriptor, indent=2) + "\n", encoding="utf-8", newline="\n")
        self.hook_path = hook
        return hook, desc


# -- static checks ---------------------------------------------------------------------

def strip_comments(source: str) -> str:
    """Remove // and /* */ comments, keeping newlines so line numbers stay valid."""
    def blank(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m.group(0))
    return re.sub(r"/\*.*?\*/|//[^\n]*", blank, source, flags=re.S)


def _line(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _uses(code: str, name: str) -> bool:
    return re.search(rf"\b{re.escape(name)}\b", code) is not None


def check_source(source: str) -> list[Problem]:
    """Problems in Shadertoy code, each with a fix line. Empty means convertible."""
    if not isinstance(source, str) or not source.strip():
        return [Problem("empty_source", "source", "the shader source is empty",
                        "Pass Shadertoy code with void mainImage(out vec4 fragColor, in vec2 fragCoord).")]
    code = strip_comments(source)
    problems: list[Problem] = []
    has_main_image = re.search(r"\bvoid\s+mainImage\s*\(", code)
    glsl_main = re.search(r"\bvoid\s+main\s*\(\s*(void)?\s*\)", code)
    if glsl_main:
        problems.append(Problem("glsl_main", f"source line {_line(code, glsl_main.start())}",
                                "the code defines GLSL main() instead of Shadertoy's mainImage",
                                "Rename main() to void mainImage(out vec4 fragColor, in vec2 fragCoord), "
                                "write the result to fragColor and use fragCoord instead of gl_FragCoord."))
    elif not has_main_image:
        problems.append(Problem("missing_main_image", "source",
                                "the code has no mainImage function",
                                "Add void mainImage(out vec4 fragColor, in vec2 fragCoord) and write the "
                                "pixel colour to fragColor."))
    for m in re.finditer(r"\bgl_Frag(Coord|Color)\b", code):
        problems.append(Problem("gl_builtin", f"source line {_line(code, m.start())}",
                                f"gl_Frag{m.group(1)} is not available inside mainImage",
                                "Use the fragCoord argument instead of gl_FragCoord and fragColor instead "
                                "of gl_FragColor."))
    for table, code_name in ((UNSUPPORTED, "unsupported_uniform"), (NON_REPEATABLE, "non_repeatable")):
        for name, reason in table.items():
            m = re.search(rf"\b{name}\b", code)
            if m:
                problems.append(Problem(code_name, f"source line {_line(code, m.start())}",
                                        f"{name} is not supported: {reason.split(';')[0]}",
                                        f"In the source, {reason.split('; ', 1)[1]}."))
    for m in re.finditer(r"\biChannelResolution\s*\[\s*([^\]]*)\]", code):
        if m.group(1).strip() != "0":
            problems.append(Problem("unsupported_uniform", f"source line {_line(code, m.start())}",
                                    f"iChannelResolution[{m.group(1).strip()}] is not available",
                                    "In the source, use iChannelResolution[0] or iResolution."))
    for m in re.finditer(r"\biChannel0\b", code):
        before = code[max(0, m.start() - 40):m.start()]
        if not re.search(r"\btexture\s*\(\s*$", before):
            func = re.search(r"(\w+)\s*\(\s*$", before)
            what = f"{func.group(1)}(iChannel0, ...)" if func else "iChannel0 outside texture()"
            problems.append(Problem("unsupported_channel_use", f"source line {_line(code, m.start())}",
                                    f"{what} is not supported; only texture(iChannel0, uv) is mapped",
                                    "In the source, sample the clip with texture(iChannel0, uv), uv in 0..1."))
    return problems


# -- params ------------------------------------------------------------------------------

def _check_params(params: list[dict] | None) -> tuple[list[dict], list[Problem]]:
    out: list[dict] = []
    problems: list[Problem] = []
    seen: set[str] = set()
    for i, p in enumerate(params or []):
        where = f"params[{i}]"
        if not isinstance(p, dict):
            problems.append(Problem("bad_param", where, "a param must be an object",
                                    f"Set {where} to {{'name', 'type', 'min', 'max', 'default', 'label'}}."))
            continue
        name, ptype = p.get("name"), p.get("type", "float")
        if not isinstance(name, str) or not _IDENT.match(name) or name in RESERVED or name.startswith("gl_"):
            problems.append(Problem("bad_param", f"{where}.name", f"param name {name!r} is not usable",
                                    f"Set {where}.name to a GLSL identifier that is not a Shadertoy built-in."))
            continue
        if name in seen:
            problems.append(Problem("bad_param", f"{where}.name", f"param '{name}' is declared twice",
                                    f"Remove the second '{name}' from params."))
            continue
        seen.add(name)
        if ptype not in PARAM_TYPES:
            problems.append(Problem("bad_param", f"{where}.type", f"param type {ptype!r} is unknown",
                                    f"Set {where}.type to float, color or bool."))
            continue
        label = p.get("label") or name.replace("_", " ").capitalize()
        if ptype == "float":
            lo, hi, default = p.get("min", 0.0), p.get("max", 1.0), p.get("default", p.get("min", 0.0))
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lo, hi, default)):
                problems.append(Problem("bad_param", where, "min, max and default must be numbers",
                                        f"Set {where}.min, .max and .default to numbers."))
                continue
            if not lo < hi or not lo <= default <= hi:
                problems.append(Problem("bad_param", f"{where}.default",
                                        f"need min < max and min <= default <= max (got {lo}, {hi}, {default})",
                                        f"Set {where}.default between {where}.min and {where}.max."))
                continue
            out.append({"name": name, "type": "float", "min": float(lo), "max": float(hi),
                        "default": float(default), "label": label})
        elif ptype == "color":
            default = p.get("default", [255, 255, 255])
            if isinstance(default, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", default.strip()):
                default = [int(default.strip()[i:i + 2], 16) for i in (1, 3, 5)]  # "#RRGGBBAA": alpha ignored
            if (not isinstance(default, (list, tuple)) or len(default) != 3
                    or not all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 255 for v in default)):
                problems.append(Problem("bad_param", f"{where}.default",
                                        f"colour default {default!r} is not \"#RRGGBB\" or [R, G, B]",
                                        f"Set {where}.default to \"#RRGGBB\" or [R, G, B] with whole numbers 0-255."))
                continue
            out.append({"name": name, "type": "color", "default": list(default), "label": label})
        else:
            out.append({"name": name, "type": "bool", "default": bool(p.get("default", False)), "label": label})
    return out, problems


def _param_block(name: str, desc: str, lo: float, hi: float, default: float) -> str:
    return (f"//!PARAM {name}\n//!DESC {desc}\n//!TYPE DYNAMIC float\n"
            f"//!MINIMUM {lo:.1f}\n//!MAXIMUM {hi:.1f}\n{_float(default)}\n")


def _float(v: float) -> str:
    text = _num(v)
    return text if "." in text else text + ".0"


def _descriptor_param(p: dict) -> dict:
    if p["type"] == "float":
        return {"name": p["name"], "displayName": p["label"], "type": "animated", "min": p["min"], "max": p["max"],
                "default": p["default"], "decimals": 3, "suffix": ""}
    if p["type"] == "color":
        return {"name": p["name"], "displayName": p["label"], "type": "color", "default": p["default"]}
    return {"name": p["name"], "displayName": p["label"], "type": "list", "default": "1" if p["default"] else "0",
            "paramlist": "0;1", "paramlistdisplay": "Off,On"}


# -- conversion ----------------------------------------------------------------------------

_ALPHA_CODE = {
    "keep": "float a = HOOKED_texOff(vec2(0.0)).a;",
    "opaque": "float a = 1.0;",
    "shader": "float a = clamp(fragColor.a, 0.0, 1.0);",
}


def _rewrite(source: str, params: list[dict]) -> str:
    text = source
    for p in params:  # the PARAM block declares them; drop the source's own declaration
        text = re.sub(rf"^[ \t]*uniform\s+\w+\s+{p['name']}\s*;[ \t]*$", "", text, flags=re.M)
    text = re.sub(r"\btexture\s*\(\s*iChannel0\s*,", "_st_channel0(", text)
    text = re.sub(r"\biChannelResolution\s*\[\s*0\s*\]", "vec3(HOOKED_size, 1.0)", text)
    text = re.sub(r"\biResolution\b", "vec3(HOOKED_size, 1.0)", text)
    text = re.sub(r"\biFrame\b", f"int({FRAME_PARAM} + 0.5)", text)
    for p in params:
        n = p["name"]
        if p["type"] == "color":
            text = re.sub(rf"\b{n}\b", f"(vec3({n}_r, {n}_g, {n}_b) / 255.0)", text)
        elif p["type"] == "bool":
            text = re.sub(rf"\b{n}\b", f"({n} > 0.5)", text)
    return text


def convert_shadertoy(source: str, name: str, params: list[dict] | None = None, alpha: str = "keep",
                      display_name: str | None = None, description: str = "", category: str = "Generate",
                      author: str = "mcp-kdenlive") -> ShaderEffect:
    """Convert Shadertoy code to a ``ShaderEffect`` (hook text, descriptor, problems).

    The hook is always produced; check ``problems`` (or ``ok``) before using it.
    """
    problems = check_source(source)
    if not isinstance(name, str) or not _NAME.match(name):
        problems.append(Problem("bad_name", "name", f"effect name {name!r} is not usable",
                                "Set name to lower-case letters, digits and underscores, starting with a letter."))
        name = "shader"
    if alpha not in ALPHA_MODES:
        problems.append(Problem("bad_alpha", "alpha", f"alpha mode {alpha!r} is unknown",
                                "Set alpha to 'keep', 'opaque' or 'shader'."))
        alpha = "keep"
    checked, param_problems = _check_params(params)
    problems += param_problems
    code = strip_comments(source or "")
    for p in checked:
        if not _uses(code, p["name"]):
            problems.append(Problem("unused_param", f"param '{p['name']}'",
                                    f"param '{p['name']}' is declared but the source never uses it",
                                    f"Remove '{p['name']}' from params or use it in the source."))
    uses_time = _uses(code, "iTime")
    uses_frame = _uses(code, "iFrame")
    title = display_name or name.replace("_", " ").title()

    blocks: list[str] = []
    if uses_time:
        blocks.append(_param_block(TIME_PARAM, "Time in seconds (iTime)", 0.0, 1000000.0, 0.0))
    if uses_frame:
        blocks.append(_param_block(FRAME_PARAM, "Frame number (iFrame)", 0.0, 100000000.0, 0.0))
    for p in checked:
        if p["type"] == "float":
            blocks.append(_param_block(p["name"], p["label"], p["min"], p["max"], p["default"]))
        elif p["type"] == "color":
            for ch, v in zip("rgb", p["default"]):
                blocks.append(_param_block(f"{p['name']}_{ch}", f"{p['label']} {ch.upper()}", 0.0, 255.0, v))
        else:
            blocks.append(_param_block(p["name"], p["label"], 0.0, 1.0, 1.0 if p["default"] else 0.0))

    body = _rewrite(source or "", checked).rstrip() + "\n"
    hook_text = (
        "\n".join(blocks) + ("\n" if blocks else "")
        + f"//!HOOK MAIN\n//!BIND HOOKED\n//!DESC {title}\n\n"
        + "// Converted from Shadertoy by mcp_kdenlive.shaders. Input is premultiplied by libplacebo.\n"
        + "vec4 _st_channel0(vec2 uv) {\n"
        + "    vec4 c = HOOKED_tex(vec2(uv.x, 1.0 - uv.y));\n"
        + "    return vec4(c.a > 0.0 ? c.rgb / c.a : vec3(0.0), c.a);\n"
        + "}\n\n"
        + f"#line 1 {SOURCE_STRING}\n"
        + body
        + f"#line 1 {WRAPPER_STRING}\n"
        + "\nvec4 hook() {\n"
        + "    vec2 fragCoord = vec2(HOOKED_pos.x, 1.0 - HOOKED_pos.y) * HOOKED_size;\n"
        + "    vec4 fragColor = vec4(0.0, 0.0, 0.0, 1.0);\n"
        + "    mainImage(fragColor, fragCoord);\n"
        + f"    {_ALPHA_CODE[alpha]}\n"
        + "    return vec4(clamp(fragColor.rgb, 0.0, 1.0) * a, a);\n"
        + "}\n"
    )

    # iTime and iFrame_f get no control: a control with default 0 sets the property and freezes time.
    desc_params = [_descriptor_param(p) for p in checked]
    descriptor = {
        "matchName": "",
        "effectId": f"gen.{name}",
        "displayName": title,
        "description": description or f"Shadertoy shader '{name}' converted for the GPU shader filter.",
        "author": author,
        "category": category,
        "status": "implemented",
        "shader": hook_text,
        "params": desc_params,
    }
    return ShaderEffect(name, hook_text, descriptor, problems, checked, uses_time, uses_frame, source=source or "")


# -- driving the filter -----------------------------------------------------------------------

def time_animation(duration_frames: int, fps: float) -> str:
    """MLT animation string for ``iTime``: ``n / fps`` seconds at frame ``n`` (linear)."""
    last = max(1, int(duration_frames))
    return f"0=0;{last}={_num(last / float(fps))}"


def frame_animation(duration_frames: int) -> str:
    """MLT animation string for ``iFrame_f``: ``n`` at frame ``n`` (linear)."""
    last = max(1, int(duration_frames))
    return f"0=0;{last}={last}"


def _rgb(value: Any, key: str) -> list[int]:
    if isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?", value):
        return [int(value[i:i + 2], 16) for i in (1, 3, 5)]
    if (isinstance(value, (list, tuple)) and len(value) == 3
            and all(isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= 255 for v in value)):
        return [v for v in value]
    raise ValueError(f"colour param {key!r} needs '#RRGGBB', [R, G, B] in 0-255 or a list of "
                     "{'at': frame, 'value': colour} keyframes")


class Properties(dict):
    """``shader_param.*`` properties; ``problems`` lists keyframe times that could not be read."""

    def __init__(self, *args: Any, problems: list[Problem] | None = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.problems: list[Problem] = list(problems or [])


class MeltArgs(list):
    """melt arguments from ``melt_args``; ``problems`` as in ``Properties``."""

    def __init__(self, *args: Any, problems: list[Problem] | None = None):
        super().__init__(*args)
        self.problems: list[Problem] = list(problems or [])


def _key_frame(at: Any, fps: float | None, key: str, i: int) -> tuple[int | None, Problem | None]:
    where = f"values.{key}[{i}].at"
    if isinstance(at, int) and not isinstance(at, bool):
        frame = at
    elif fps is None:
        return None, Problem("no_fps", where, f"keyframe time {at!r} needs the frame rate",
                             f"Pass fps= to melt_args or param_properties, or set {where} to a frame number.")
    else:
        try:
            frame = parse_time(at, fps)
        except TimeFormatError as exc:
            return None, Problem("bad_time", where, str(exc),
                                 f"Set {where} to frames (50), seconds ('2s') or a timecode ('00:00:02:00').")
    if frame < 0:
        return None, Problem("bad_time", where, f"keyframe time {at!r} is before the clip start",
                             f"Set {where} to 0 or more.")
    return frame, None


def color_properties(key: str, value: Any, fps: float | None = None) -> Properties:
    """``shader_param.<key>_r/_g/_b`` for a constant colour or a list of ``{"at", "value"}`` keyframes.

    ``at`` is frames, ``"1s"`` or a timecode (converted with ``fps``). A time that cannot be
    read is left out and listed in the result's ``problems`` (``no_fps``, ``bad_time``).
    A bad colour value raises ``ValueError``.
    """
    if isinstance(value, list) and value and all(isinstance(k, dict) for k in value):
        problems, keys = [], []
        for i, k in enumerate(value):
            frame, problem = _key_frame(k.get("at", 0), fps, key, i)
            if problem:
                problems.append(problem)
            else:
                keys.append((frame, _rgb(k.get("value"), key)))
        keys.sort(key=lambda k: k[0])
        if not keys:
            return Properties(problems=problems)
        return Properties({f"shader_param.{key}_{ch}": ";".join(f"{at}={_num(c[i])}" for at, c in keys)
                           for i, ch in enumerate("rgb")}, problems=problems)
    return Properties({f"shader_param.{key}_{ch}": _num(v) for ch, v in zip("rgb", _rgb(value, key))})


def param_properties(effect: ShaderEffect, duration_frames: int | None = None, fps: float | None = None,
                     values: dict[str, Any] | None = None, time: str | None = None,
                     frame: str | None = None) -> Properties:
    """``shader_param.*`` properties for the given user values.

    A float value may be a number or an MLT animation string; a colour is ``"#RRGGBB"``,
    ``[R, G, B]`` or a list of ``{"at", "value"}`` keyframes (three ``_r/_g/_b``
    properties); a bool becomes 1 or 0. Time is left to the filter; pass ``time`` (an
    animation string for ``iTime`` in seconds, such as ``time_animation(n, fps * 2)`` for half speed)
    and ``frame`` (for ``iFrame_f``) only to remap time. ``fps`` converts colour keyframe
    times given as ``"1s"`` or timecode; ``duration_frames`` is not used. Times that cannot
    be read are in the result's ``problems``.
    """
    props = Properties()
    if time is not None and effect.uses_time:
        props[f"shader_param.{TIME_PARAM}"] = time
    if frame is not None and effect.uses_frame:
        props[f"shader_param.{FRAME_PARAM}"] = frame
    by_name = {p["name"]: p for p in effect.params}
    for key, value in (values or {}).items():
        p = by_name.get(key)
        if p is None:
            raise ValueError(f"unknown param {key!r}; declared params: {', '.join(by_name) or 'none'}")
        if p["type"] == "color":
            colour = color_properties(key, value, fps)
            props.update(colour)
            props.problems += colour.problems
        elif p["type"] == "bool":
            props[f"shader_param.{key}"] = "1" if value else "0"
        else:
            props[f"shader_param.{key}"] = value if isinstance(value, str) else _num(value)
    return props


def melt_args(effect: ShaderEffect, duration_frames: int | None = None, fps: float | None = None,
              values: dict[str, Any] | None = None, shader_path: str | Path | None = None,
              time: str | None = None, frame: str | None = None) -> MeltArgs:
    """Arguments that attach the effect to the preceding melt producer.

    The hook goes inline as ``shader_text=base64:...`` (the text of ``shader_path`` when given,
    else ``effect.hook_text``): ``placebo.shader`` opens a path with the ANSI file API, so a
    non-ASCII path would draw black (``melt_paths``). ``values``, ``time`` and ``frame`` are as in
    ``param_properties``; the result's ``problems`` lists keyframe times that could not be read.
    """
    text = Path(shader_path).read_text(encoding="utf-8") if shader_path else effect.hook_text
    args = ["-filter", "placebo.shader",
            "shader_text=base64:" + base64.b64encode(text.encode("utf-8")).decode("ascii")]
    props = param_properties(effect, fps=fps, values=values, time=time, frame=frame)
    return MeltArgs(args + [f"{k}={v}" for k, v in props.items()], problems=props.problems)


# -- compile check --------------------------------------------------------------------------

_GLSL_ERROR = re.compile(r"ERROR: (\d+):(\d+): (.*?)\s*$", re.M)


def _glsl_problem(string: int, line: int, message: str, source_lines: list[str]) -> Problem:
    if string != SOURCE_STRING:
        return Problem("glsl_error", f"wrapper line {line}", f"the generated wrapper fails to compile: {message}",
                       "Report this with the Shadertoy source, because the adapter's own code failed.")
    text = source_lines[line - 1].strip() if 0 < line <= len(source_lines) else ""
    shown = f"line {line}: {message}" + (f" in `{text}`" if text else "")
    name = re.match(r"'(\w+)' : undeclared identifier", message)
    if name:
        fix = (f"On source line {line}, declare '{name.group(1)}' before it is used, or add it to params "
               "if it is a control.")
    elif "no matching overloaded function" in message:
        fix = f"On source line {line}, call the function with the argument types it declares."
    else:
        fix = f"Fix source line {line} so that it compiles as GLSL 4.50 ({message})."
    return Problem("glsl_error", f"source line {line}", shown, fix)


def compile_check(effect: ShaderEffect, melt: str | Path | None = None, timeout: float = 120) -> list[Problem]:
    """Compile the hook by rendering one frame with melt; GLSL errors on the caller's source lines.

    ``melt`` defaults to ``MELT_BIN``, then ``F:\\CraftRoot\\bin\\melt.exe``. Empty means the
    shader compiles. A missing melt or filter is one problem with a fix line.
    """
    exe = Path(melt or os.environ.get("MELT_BIN", DEFAULT_MELT))
    if not exe.exists():
        return [Problem("melt_missing", "melt", f"melt is not at {exe}",
                        "Set MELT_BIN to a melt.exe that has the placebo.shader filter.")]
    env = dict(os.environ, PATH=str(exe.parent) + os.pathsep + os.environ.get("PATH", ""))
    hook = base64.b64encode(effect.hook_text.encode("utf-8")).decode("ascii")
    cmd = [str(exe), "color:0xffffffff", "out=0", "-filter", "placebo.shader", f"shader_text=base64:{hook}",
           "-consumer", f"avformat:{os.devnull}", "f=null", "vcodec=rawvideo", "width=64", "height=36"]
    import time

    from ..melt_paths import log_run
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
    log = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    log_run(cmd, proc.returncode, log, time.perf_counter() - t0)
    if "placebo.shader" in log and ("failed to load" in log.lower() or "not found" in log.lower()):
        return [Problem("filter_missing", "melt", "melt has no placebo.shader filter",
                        "Install the MLT build with the placebo module and point MELT_BIN at its melt.exe.")]
    lines = effect.source.splitlines()
    problems, seen = [], set()
    for m in _GLSL_ERROR.finditer(log):
        string, line, message = int(m.group(1)), int(m.group(2)), m.group(3)
        if "compilation terminated" in message or (string, line, message) in seen:
            continue
        seen.add((string, line, message))
        problems.append(_glsl_problem(string, line, message, lines))
    if not problems and "glslang failed" in log:
        problems.append(Problem("glsl_error", "source", "glslang failed without a line number",
                                "Check the source for a GLSL 4.50 syntax error near the end of the code."))
    return problems
