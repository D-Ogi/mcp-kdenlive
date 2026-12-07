"""Shader generators: a clip whose picture a shader draws (task 16B).

``generator_clip(effect_or_name, id, track, start, duration, params=None)`` (or ``end=`` in place of
``duration``) returns an edit-spec clip:
a still picture as its source and a ``placebo.shader`` effect that ignores that picture. Use it where
a web page would use a CSS gradient or a canvas, and for grain or a vignette over the film.

The source is the colour clip ``color:#000000`` (``edit.colour``): the live backend makes a Kdenlive
colour clip with ``create_color_clip`` (scripting 2), or imports a black PNG at the frame size when
the client has no such call; the preview uses MLT's ``color`` producer. A colour fills any frame,
so ``variants.reframe`` leaves it as it is. ``base_picture`` (a black PNG, ``base_<w>x<h>.png``)
stays for specs written before.

``LIBRARY`` holds shaders written for this toolset in the Shadertoy convention (``mainImage``,
``iTime``, ``iResolution``), each with typed parameters. Every one that moves takes ``period``
(seconds): the picture at ``period`` is the picture at 0, so a clip ``period`` long (or a whole
multiple) loops without a jump. Two of them are overlays with their own alpha, for a track above
the picture: ``film_grain`` and ``vignette`` (and ``light_sweep``).

Files (``<name>.hook``, ``<name>.json``) go to ``out_dir``, default
``MCP_KDENLIVE_GENERATORS`` or ``~/.mcp_kdenlive/generators``. They are small, but the project
refers to them, so keep them as long as the project.

In Kdenlive, with a client that has ``install_effect``, ``KdenliveBackend`` puts a library shader on
the clip as its installed effect ``gen.<name>`` (``installed_form``): in the effect list with
controls, the shader text in the project. ``install_library`` installs all of them at once.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..edit.spec import DEFAULT_FRAME_SIZE
from .shadertoy import ShaderEffect, convert_shadertoy


@dataclass(frozen=True)
class Generator:
    """A library shader: Shadertoy source, typed params, alpha mode and what it is for."""

    source: str
    params: tuple[dict, ...]
    alpha: str
    summary: str
    overlay: bool = False


def _period(default: float = 8.0) -> dict:
    return {"name": "period", "type": "float", "min": 0.5, "max": 120.0, "default": default,
            "label": "Loop period (s)"}


_TAU = "const float TAU = 6.28318530718;\n"
_HASH = """
float hash12(vec2 p) {
    vec3 q = fract(vec3(p.xyx) * 0.1031);
    q += dot(q, q.yzx + 33.33);
    return fract((q.x + q.y) * q.z);
}
float vnoise(vec2 p) {
    vec2 i = floor(p);
    vec2 f = fract(p);
    vec2 u = f * f * (3.0 - 2.0 * f);
    float a = hash12(i);
    float b = hash12(i + vec2(1.0, 0.0));
    float c = hash12(i + vec2(0.0, 1.0));
    float d = hash12(i + vec2(1.0, 1.0));
    return mix(mix(a, b, u.x), mix(c, d, u.x), u.y);
}
"""

LIBRARY: dict[str, Generator] = {
    "gradient_drift": Generator(_TAU + """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 p = (fragCoord - 0.5 * iResolution.xy) / iResolution.y;
    float phase = TAU * fract(iTime / period);
    float a = angle + 0.6 * sin(phase);
    vec2 dir = vec2(cos(a), sin(a));
    float t = dot(p, dir) * scale + 0.15 * sin(phase);
    float k = smoothstep(-0.6, 0.6, t);
    vec3 col = mix(color_a, color_b, k);
    col = mix(col, color_c, 0.35 * (0.5 - 0.5 * cos(phase + p.x * 2.0)) * smoothstep(0.2, 0.9, length(p)));
    fragColor = vec4(col, 1.0);
}
""", ({"name": "color_a", "type": "color", "default": [24, 32, 96]},
      {"name": "color_b", "type": "color", "default": [224, 96, 128]},
      {"name": "color_c", "type": "color", "default": [64, 160, 200]},
      {"name": "angle", "type": "float", "min": -3.15, "max": 3.15, "default": 0.6, "label": "Angle (radians)"},
      {"name": "scale", "type": "float", "min": 0.2, "max": 4.0, "default": 1.2},
      _period(12.0)), "opaque",
        "Background: a three-colour gradient whose direction swings and returns each period "
        "(CSS linear-gradient that drifts)."),
    "soft_noise": Generator(_TAU + _HASH + """
float fbm(vec2 p) {
    float v = 0.0;
    float a = 0.5;
    for (int i = 0; i < 4; i++) {
        v += a * vnoise(p);
        p = p * 2.03 + vec2(17.0, 9.0);
        a *= 0.5;
    }
    return v;
}
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 p = fragCoord / iResolution.y * scale;
    float phase = TAU * fract(iTime / period);
    vec2 drift = 1.5 * vec2(cos(phase), sin(phase));
    float n = fbm(p + drift);
    float m = fbm(p * 0.7 - drift + n);
    vec3 col = mix(color_a, color_b, smoothstep(0.25, 0.75, m));
    fragColor = vec4(col, 1.0);
}
""", ({"name": "color_a", "type": "color", "default": [16, 20, 40]},
      {"name": "color_b", "type": "color", "default": [120, 90, 200]},
      {"name": "scale", "type": "float", "min": 0.5, "max": 20.0, "default": 3.0},
      _period(10.0)), "opaque",
        "Background: soft flowing clouds of two colours; the flow walks a circle, so it loops."),
    "film_grain": Generator(_HASH + """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    float step_t = floor(mod(iTime, period) * 24.0);
    vec2 cell = floor(fragCoord / size);
    float g = hash12(cell + vec2(step_t * 37.0, step_t * 11.0));
    float d = g - 0.5;
    fragColor = vec4(vec3(d > 0.0 ? 1.0 : 0.0), clamp(abs(d) * 2.0 * amount, 0.0, 1.0));
}
""", ({"name": "amount", "type": "float", "min": 0.0, "max": 1.0, "default": 0.12, "label": "Strength"},
      {"name": "size", "type": "float", "min": 1.0, "max": 6.0, "default": 1.5, "label": "Grain size (px)"},
      _period(4.0)), "shader",
        "Overlay: film grain, new 24 times a second, light and dark specks with alpha; put it on a track "
        "above the picture.", True),
    "vignette": Generator("""
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 p = (fragCoord - 0.5 * iResolution.xy) / (0.5 * iResolution.xy);
    p.x *= mix(1.0, iResolution.x / iResolution.y, roundness);
    float d = length(p) / mix(1.0, iResolution.x / iResolution.y, roundness);
    float a = smoothstep(radius - softness, radius + softness, d) * amount;
    fragColor = vec4(color, clamp(a, 0.0, 1.0));
}
""", ({"name": "color", "type": "color", "default": [0, 0, 0]},
      {"name": "amount", "type": "float", "min": 0.0, "max": 1.0, "default": 0.6, "label": "Strength"},
      {"name": "radius", "type": "float", "min": 0.2, "max": 1.6, "default": 0.85},
      {"name": "softness", "type": "float", "min": 0.02, "max": 1.0, "default": 0.45},
      {"name": "roundness", "type": "float", "min": 0.0, "max": 1.0, "default": 0.0,
       "label": "Roundness (0 follows the frame, 1 a circle)"}), "shader",
        "Overlay: darkened (or tinted) edges with alpha; still, so it needs no period.", True),
    "light_sweep": Generator("""
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 p = (fragCoord - 0.5 * iResolution.xy) / iResolution.y;
    vec2 dir = vec2(cos(angle), sin(angle));
    float travel = 0.5 * iResolution.x / iResolution.y + width * 2.0 + 0.6;
    float pos = mix(-travel, travel, fract(iTime / period));
    float d = dot(p, dir) - pos;
    float a = exp(-d * d / (width * width)) * intensity;
    fragColor = vec4(color, clamp(a, 0.0, 1.0));
}
""", ({"name": "color", "type": "color", "default": [255, 250, 235]},
      {"name": "angle", "type": "float", "min": -3.15, "max": 3.15, "default": 0.35, "label": "Angle (radians)"},
      {"name": "width", "type": "float", "min": 0.01, "max": 0.6, "default": 0.08},
      {"name": "intensity", "type": "float", "min": 0.0, "max": 1.0, "default": 0.5},
      _period(3.0)), "shader",
        "Overlay: a soft band of light crossing the frame once per period (off frame at the loop point).", True),
    "dots_grid": Generator(_TAU + """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    float cell = iResolution.y / cells;
    float shift = fract(iTime / period) * cell;
    vec2 q = fragCoord + vec2(shift, shift);
    vec2 local = mod(q, cell) - 0.5 * cell;
    float r = size * 0.5 * cell;
    float edge = max(1.0, cell * 0.02);
    float dotv = 1.0 - smoothstep(r - edge, r + edge, length(local));
    fragColor = vec4(mix(background, dots, dotv), 1.0);
}
""", ({"name": "background", "type": "color", "default": [18, 18, 24]},
      {"name": "dots", "type": "color", "default": [90, 200, 220]},
      {"name": "cells", "type": "float", "min": 2.0, "max": 80.0, "default": 18.0, "label": "Cells across the height"},
      {"name": "size", "type": "float", "min": 0.05, "max": 1.0, "default": 0.3, "label": "Dot size (of a cell)"},
      _period(6.0)), "opaque",
        "Background: a grid of dots drifting one cell diagonally per period (CSS radial-gradient pattern)."),
}


def default_dir() -> Path:
    env = os.environ.get("MCP_KDENLIVE_GENERATORS")
    return Path(env) if env else Path.home() / ".mcp_kdenlive" / "generators"


def library_effect(name: str, out_dir: str | Path | None = None) -> ShaderEffect:
    """The library shader ``name`` converted and written (``<name>.hook``, ``<name>.json``) to ``out_dir``."""
    if name not in LIBRARY:
        raise ValueError(f"no generator {name!r}; choose one of {', '.join(LIBRARY)}")
    g = LIBRARY[name]
    effect = convert_shadertoy(g.source, name, [dict(p) for p in g.params], alpha=g.alpha, description=g.summary)
    if not effect.ok:  # a library bug, not a user error
        raise RuntimeError(f"library shader {name}: " + "; ".join(p.message for p in effect.problems))
    effect.write(Path(out_dir) if out_dir else default_dir())
    return effect


def install_library(client: Any, names: list[str] | None = None) -> dict[str, str]:
    """Install library shaders in Kdenlive (``client.install_effect``: ``gen_<name>.json`` in the user's
    effect folder), so they are in Kdenlive's effect list and a project that uses them opens after a
    restart. Returns name -> effect id (``gen.<name>``). An apply installs what it uses by itself."""
    return {name: client.install_effect(name, _converted(name).descriptor) for name in (names or list(LIBRARY))}


_CONVERTED: dict[str, ShaderEffect] = {}


def _converted(name: str) -> ShaderEffect:
    if name not in _CONVERTED:
        g = LIBRARY[name]
        effect = convert_shadertoy(g.source, name, [dict(p) for p in g.params], alpha=g.alpha, description=g.summary)
        if not effect.ok:  # a library bug, not a user error
            raise RuntimeError(f"library shader {name}: " + "; ".join(p.message for p in effect.problems))
        _CONVERTED[name] = effect
    return _CONVERTED[name]


def library_match(shader_path: str | Path | None) -> ShaderEffect | None:
    """The library shader a ``.hook`` file holds: its name is a ``LIBRARY`` name and its text is the
    library's converted text (a user's own shader with the same name is not a match); else None."""
    if not shader_path:
        return None
    path = Path(str(shader_path))
    if path.suffix.lower() != ".hook" or path.stem not in LIBRARY:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    effect = _converted(path.stem)
    return effect if text == effect.hook_text else None


def installed_form(properties: dict[str, str]) -> tuple[ShaderEffect, dict[str, str]] | None:
    """The library shader behind a ``placebo.shader`` effect's MLT properties and the properties of
    its installed Kdenlive effect ``gen.<name>`` (Kdenlive's loader, ``effectsrepository.cpp``: the
    shader text is in the effect, ``shader_path`` stays empty, every param is ``shader_param.<name>``,
    and a colour is ONE ``shader_param.<name>`` = ``0xRRGGBBff`` that the filter spreads over the
    hook's ``_r/_g/_b``). None when the shader is not a library shader or a colour is animated
    (Kdenlive's colour control cannot hold the three keyed channels): the effect stays ``placebo.shader``."""
    effect = library_match(properties.get("shader_path"))
    if effect is None:
        return None
    colours = [p["name"] for p in effect.params if p["type"] == "color"]
    out = {k: v for k, v in properties.items() if k != "shader_path"}
    for name in colours:
        keys = [f"shader_param.{name}_{ch}" for ch in "rgb"]
        if not any(k in out for k in keys):
            continue
        try:
            rgb = [int(round(float(out.pop(k)))) for k in keys]
        except (KeyError, ValueError):  # a channel missing or keyed
            return None
        out[f"shader_param.{name}"] = "0x" + "".join(f"{max(0, min(255, v)):02x}" for v in rgb) + "ff"
    return effect, out


def base_picture(frame_size: tuple[int, int], out_dir: str | Path | None = None) -> Path:
    """A black opaque PNG at ``frame_size`` (written once) that a generator draws over."""
    from PIL import Image
    folder = Path(out_dir) if out_dir else default_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"base_{frame_size[0]}x{frame_size[1]}.png"
    if not path.is_file():
        tmp = path.with_name(f"{path.name}.{os.getpid()}.part")
        Image.new("RGB", tuple(frame_size), (0, 0, 0)).save(tmp, format="PNG")
        os.replace(tmp, path)
    return path


def generator_clip(effect_or_name: str | ShaderEffect | Path, id: str, track: str, start: Any, duration: Any = None,
                   params: dict | None = None, out_dir: str | Path | None = None,
                   frame_size: tuple[int, int] = DEFAULT_FRAME_SIZE, effect_id: str = "generator",
                   end: Any = None) -> dict:
    """An edit-spec clip whose picture the shader draws.

    ``effect_or_name``: a ``LIBRARY`` name, a written ``ShaderEffect`` (``convert_shadertoy(...)``
    then ``.write``; use ``alpha="opaque"`` or ``"shader"`` so the black base does not show), or a
    ``.hook`` path. ``params``: the shader's parameters (colours as ``"#RRGGBB"`` or ``[R, G, B]``).
    The clip plays as a still picture, so it can be as long as needed. Give its length as
    ``duration`` or as ``end`` (any edit-spec position, such as ``"beat:22"``), not both."""
    if (duration is None) == (end is None):
        raise ValueError(f"generator clip '{id}' needs duration or end, not "
                         f"{'both' if duration is not None else 'neither'}. Fix: pass duration= (a length) or end= "
                         "(a position such as 'beat:22').")
    if isinstance(effect_or_name, ShaderEffect):
        if effect_or_name.hook_path is None:
            effect_or_name.write(Path(out_dir) if out_dir else default_dir())
        hook = effect_or_name.hook_path
    elif isinstance(effect_or_name, Path) or str(effect_or_name).lower().endswith(".hook"):
        hook = Path(effect_or_name)
    else:
        hook = library_effect(str(effect_or_name), out_dir).hook_path
    effect = {"id": effect_id, "effect": "placebo.shader", "shader": Path(hook).resolve().as_posix()}
    if params:
        effect["params"] = dict(params)
    clip = {"id": id, "source": "color:#000000", "track": track, "start": start}
    clip.update({"duration": duration} if duration is not None else {"end": end})
    clip.update({"streams": "video", "effects": [effect]})
    return clip


__all__ = ["Generator", "LIBRARY", "base_picture", "default_dir", "generator_clip", "install_library", "installed_form",
           "library_effect", "library_match"]
