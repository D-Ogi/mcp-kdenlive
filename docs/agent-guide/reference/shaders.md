# Reference: Shadertoy shaders (`mcp_kdenlive.shaders`)

`convert_shadertoy` turns Shadertoy code (`void mainImage(out vec4 fragColor, in vec2 fragCoord)`) into a
libplacebo hook for MLT's `placebo.shader` filter and a Kdenlive effect descriptor.
Mapped: `iResolution`, `iTime`, `iFrame`, `iChannel0` (the clip's own picture, only through
`texture(iChannel0, uv)`), `iChannelResolution[0]`.
Not mapped: `iMouse`, `iChannel1` to `iChannel3`, `iDate`, `iSampleRate`, `iTimeDelta`, `iFrameRate`,
`iChannelTime`; each gives a problem with a fix line.

## Rules

- The adapter flips y. Shadertoy's `fragCoord` has y = 0 at the bottom, libplacebo's at the top.
- Inside the filter, colour is premultiplied by alpha. The adapter un-premultiplies `texture(iChannel0, ...)`
  and premultiplies the result, so your shader code sees straight colour, as on Shadertoy.
- `alpha="keep"` keeps the clip's alpha, `"opaque"` writes alpha 1, `"shader"` uses `fragColor.a`.
- `iTime` and `iFrame` need no keyframes: the filter sets them from the frame position, so a render is
  the same every time. They are not controls in the descriptor, because a control with default 0 would
  freeze time. Pass `time=` (and `frame=`) to `melt_args` only to remap time: slow motion, reverse, freeze.
- Colour values: `"#00ff80"` or `[0, 255, 128]` for a constant; `[{"at": 0, "value": "#ff0000"},
  {"at": 50, "value": "#0000ff"}]` (frames from the filter start) for an animated colour.
- A GLSL error does not stop a render. Run `compile_check(effect)`: it renders one frame with melt and
  returns each glslang error on your own source line, with a fix line.
- User params: `{"name", "type": "float" | "color" | "bool", "min", "max", "default", "label"}`.
  Use them in the code as plain names. A `color` param is a `vec3` in 0..1 in your code and three
  `<name>_r/_g/_b` params (0-255) in the filter. Its `default` is `"#RRGGBB"` or `[R, G, B]`.

## Generators

`generator_clip(name_or_effect, id, track, start, duration, params=None, out_dir=None, frame_size=...)`
(or `end=` in place of `duration`: any position, such as `end="beat:22"`) returns an edit-spec clip whose picture a shader draws: the colour clip `"color:#000000"` as the source
and a `placebo.shader` effect that ignores it. Kdenlive makes a colour clip in the bin (`create_color_clip`),
or, for a client without that call, imports a black PNG at the frame size; the preview uses MLT's colour
producer. A colour fills any frame, so `reframe` leaves it. Files go to `out_dir` (default `MCP_KDENLIVE_GENERATORS` or `~/.mcp_kdenlive/generators`);
keep them as long as the project.
When the Kdenlive client has `install_effect`, an apply puts a library generator on the clip as the
Kdenlive effect `gen.<name>` (installed once, not an undo step). It is in Kdenlive's effect list with its
controls, and the project holds the shader text, so it opens after a restart. A colour with keys keeps the
`placebo.shader` form. `describe` and the spec still say `placebo.shader`. `install_library(client)`
installs all of them at once, so they are in the effect list before any apply.

| Name | Kind | Params (default) |
|---|---|---|
| `gradient_drift` | background | `color_a`, `color_b`, `color_c`, `angle` (0.6 rad), `scale` (1.2), `period` (12 s) |
| `soft_noise` | background | `color_a`, `color_b`, `scale` (3), `period` (10 s) |
| `dots_grid` | background | `background`, `dots`, `cells` (18 across the height), `size` (0.3 of a cell), `period` (6 s) |
| `film_grain` | overlay, alpha | `amount` (0.12), `size` (1.5 px), `period` (4 s) |
| `vignette` | overlay, alpha | `color` (black), `amount` (0.6), `radius` (0.85), `softness` (0.45), `roundness` (0) |
| `light_sweep` | overlay, alpha | `color`, `angle` (0.35 rad), `width` (0.08), `intensity` (0.5), `period` (3 s) |

`period` is in seconds: the picture at `period` equals the picture at 0, so a clip of that length (or a
whole multiple) loops. Put an overlay on a track above the picture. Your own shader works too: pass a
written `ShaderEffect` with `alpha="opaque"` (or `"shader"` for an overlay) or a `.hook` path.

## Functions and types in `mcp_kdenlive.shaders`

### `convert_shadertoy`

```text
convert_shadertoy(source: str, name: str, params: list[dict] | None = None, alpha: str = keep, display_name: str | None = None, description: str = , category: str = Generate, author: str = mcp-kdenlive) -> ShaderEffect
```

Convert Shadertoy code to a `ShaderEffect` (hook text, descriptor, problems).

```python runnable
from mcp_kdenlive.shaders import convert_shadertoy
source = """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 uv = fragCoord / iResolution.xy;
    vec3 c = texture(iChannel0, uv).rgb;
    fragColor = vec4(mix(c, tint, amount * (0.5 + 0.5 * sin(iTime))), 1.0);
}
"""
params = [{"name": "amount", "type": "float", "min": 0, "max": 1, "default": 0.5, "label": "Amount"},
          {"name": "tint", "type": "color", "default": [255, 80, 0]}]
effect = convert_shadertoy(source, "pulse_tint", params)
print(effect.ok, effect.uses_time, effect.descriptor["effectId"])
print([p["name"] for p in effect.descriptor["params"]])
print([line for line in effect.hook_text.splitlines() if line.startswith("//!PARAM")])
hook_path, json_path = effect.write("shaders")
print(hook_path.name, json_path.name)
```

```text output
True True gen.pulse_tint
['amount', 'tint']
['//!PARAM iTime', '//!PARAM amount', '//!PARAM tint_r', '//!PARAM tint_g', '//!PARAM tint_b']
pulse_tint.hook pulse_tint.json
```

### `check_source`

```text
check_source(source: str) -> list[Problem]
```

Problems in Shadertoy code, each with a fix line. Empty means convertible.

```python runnable
from mcp_kdenlive.shaders import check_source
for p in check_source("void main() { gl_FragColor = vec4(iMouse.x); }"):
    print(p.code, "|", p.fix)
```

```text output
glsl_main | Rename main() to void mainImage(out vec4 fragColor, in vec2 fragCoord), write the result to fragColor and use fragCoord instead of gl_FragCoord.
gl_builtin | Use the fragCoord argument instead of gl_FragCoord and fragColor instead of gl_FragColor.
unsupported_uniform | In the source, replace iMouse with params such as 'focus_x'.
```

### `melt_args`

```text
melt_args(effect: ShaderEffect, duration_frames: int | None = None, fps: float | None = None, values: dict[str, Any] | None = None, shader_path: str | Path | None = None, time: str | None = None, frame: str | None = None) -> MeltArgs
```

Arguments that attach the effect to the preceding melt producer.

```python runnable
from mcp_kdenlive.shaders import melt_args
args = melt_args(effect, values={"amount": "0=0;49=1"})
print([a if not a.startswith("shader_path=") else "shader_path=<...>/pulse_tint.hook" for a in args])
```

```text output
['-filter', 'placebo.shader', 'shader_text=base64:Ly8hUEFSQU0gaVRpbWUKLy8hREVTQyBUaW1lIGluIHNlY29uZHMgKGlUaW1lKQovLyFUWVBFIERZTkFNSUMgZmxvYXQKLy8hTUlOSU1VTSAwLjAKLy8hTUFYSU1VTSAxMDAwMDAwLjAKMC4wCgovLyFQQVJBTSBhbW91bnQKLy8hREVTQyBBbW91bnQKLy8hVFlQRSBEWU5BTUlDIGZsb2F0Ci8vIU1JTklNVU0gMC4wCi8vIU1BWElNVU0gMS4wCjAuNQoKLy8hUEFSQU0gdGludF9yCi8vIURFU0MgVGludCBSCi8vIVRZUEUgRFlOQU1JQyBmbG9hdAovLyFNSU5JTVVNIDAuMAovLyFNQVhJTVVNIDI1NS4wCjI1NS4wCgovLyFQQVJBTSB0aW50X2cKLy8hREVTQyBUaW50IEcKLy8hVFlQRSBEWU5BTUlDIGZsb2F0Ci8vIU1JTklNVU0gMC4wCi8vIU1BWElNVU0gMjU1LjAKODAuMAoKLy8hUEFSQU0gdGludF9iCi8vIURFU0MgVGludCBCCi8vIVRZUEUgRFlOQU1JQyBmbG9hdAovLyFNSU5JTVVNIDAuMAovLyFNQVhJTVVNIDI1NS4wCjAuMAoKLy8hSE9PSyBNQUlOCi8vIUJJTkQgSE9PS0VECi8vIURFU0MgUHVsc2UgVGludAoKLy8gQ29udmVydGVkIGZyb20gU2hhZGVydG95IGJ5IG1jcF9rZGVubGl2ZS5zaGFkZXJzLiBJbnB1dCBpcyBwcmVtdWx0aXBsaWVkIGJ5IGxpYnBsYWNlYm8uCnZlYzQgX3N0X2NoYW5uZWwwKHZlYzIgdXYpIHsKICAgIHZlYzQgYyA9IEhPT0tFRF90ZXgodmVjMih1di54LCAxLjAgLSB1di55KSk7CiAgICByZXR1cm4gdmVjNChjLmEgPiAwLjAgPyBjLnJnYiAvIGMuYSA6IHZlYzMoMC4wKSwgYy5hKTsKfQoKI2xpbmUgMSA3Cgp2b2lkIG1haW5JbWFnZShvdXQgdmVjNCBmcmFnQ29sb3IsIGluIHZlYzIgZnJhZ0Nvb3JkKSB7CiAgICB2ZWMyIHV2ID0gZnJhZ0Nvb3JkIC8gdmVjMyhIT09LRURfc2l6ZSwgMS4wKS54eTsKICAgIHZlYzMgYyA9IF9zdF9jaGFubmVsMCggdXYpLnJnYjsKICAgIGZyYWdDb2xvciA9IHZlYzQobWl4KGMsICh2ZWMzKHRpbnRfciwgdGludF9nLCB0aW50X2IpIC8gMjU1LjApLCBhbW91bnQgKiAoMC41ICsgMC41ICogc2luKGlUaW1lKSkpLCAxLjApOwp9CiNsaW5lIDEgOAoKdmVjNCBob29rKCkgewogICAgdmVjMiBmcmFnQ29vcmQgPSB2ZWMyKEhPT0tFRF9wb3MueCwgMS4wIC0gSE9PS0VEX3Bvcy55KSAqIEhPT0tFRF9zaXplOwogICAgdmVjNCBmcmFnQ29sb3IgPSB2ZWM0KDAuMCwgMC4wLCAwLjAsIDEuMCk7CiAgICBtYWluSW1hZ2UoZnJhZ0NvbG9yLCBmcmFnQ29vcmQpOwogICAgZmxvYXQgYSA9IEhPT0tFRF90ZXhPZmYodmVjMigwLjApKS5hOwogICAgcmV0dXJuIHZlYzQoY2xhbXAoZnJhZ0NvbG9yLnJnYiwgMC4wLCAxLjApICogYSwgYSk7Cn0K', 'shader_param.amount=0=0;49=1']
```

### `param_properties`

```text
param_properties(effect: ShaderEffect, duration_frames: int | None = None, fps: float | None = None, values: dict[str, Any] | None = None, time: str | None = None, frame: str | None = None) -> Properties
```

`shader_param.*` properties for the given user values.

```python runnable
from mcp_kdenlive.shaders import param_properties, time_animation
print(param_properties(effect, values={"tint": "#0080ff"}))
print(param_properties(effect, values={"amount": 0.2}, time=time_animation(50, 50)))  # half speed at 25 fps
```

```text output
{'shader_param.tint_r': '0', 'shader_param.tint_g': '128', 'shader_param.tint_b': '255'}
{'shader_param.iTime': '0=0;50=1', 'shader_param.amount': '0.2'}
```

### `color_properties`

```text
color_properties(key: str, value: Any, fps: float | None = None) -> Properties
```

`shader_param.<key>_r/_g/_b` for a constant colour or a list of `{"at", "value"}` keyframes.

```python runnable
from mcp_kdenlive.shaders import color_properties
print(color_properties("tint", [{"at": 0, "value": "#ff0000"}, {"at": 50, "value": [0, 0, 255]}]))
```

```text output
{'shader_param.tint_r': '0=255;50=0', 'shader_param.tint_g': '0=0;50=0', 'shader_param.tint_b': '0=0;50=255'}
```

### `compile_check`

```text
compile_check(effect: ShaderEffect, melt: str | Path | None = None, timeout: float = 120) -> list[Problem]
```

Compile the hook by rendering one frame with melt; GLSL errors on the caller's source lines.

```python runnable
from mcp_kdenlive.shaders import compile_check
broken = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n"
                           "    fragColor = vec4(vec3(glow), 1.0);\n}", "broken")
for p in compile_check(broken):
    print(p.code, "|", p.where, "|", p.message, "|", p.fix)
print(compile_check(effect))
```

```text output
glsl_error | source line 2 | line 2: 'glow' : undeclared identifier in `fragColor = vec4(vec3(glow), 1.0);` | On source line 2, declare 'glow' before it is used, or add it to params if it is a control.
[]
```

### `time_animation`

```text
time_animation(duration_frames: int, fps: float) -> str
```

MLT animation string for `iTime`: `n / fps` seconds at frame `n` (linear).

```python runnable
from mcp_kdenlive.shaders import time_animation
print(time_animation(50, 25), time_animation(100, 29.97))
```

```text output
0=0;50=2 0=0;100=3.33667
```

### `frame_animation`

```text
frame_animation(duration_frames: int) -> str
```

MLT animation string for `iFrame_f`: `n` at frame `n` (linear).

```python runnable
from mcp_kdenlive.shaders import frame_animation
print(frame_animation(50))
```

```text output
0=0;50=50
```

### `ShaderEffect`

```text
ShaderEffect(name: str, hook_text: str, descriptor: dict, problems: list[Problem] = <factory>, params: list[dict] = <factory>, uses_time: bool = False, uses_frame: bool = False, hook_path: Path | None = None, source: str = ) -> None
```

Result of `convert_shadertoy`.

### `ALPHA_MODES`

Constant: `tuple`.

Built-in immutable sequence.

```python runnable
from mcp_kdenlive.shaders import ALPHA_MODES
print(ALPHA_MODES)
```

```text output
('keep', 'opaque', 'shader')
```

### `Properties`

```text
Properties(*args: Any, problems: list[Problem] | None = None, **kwargs: Any)
```

`shader_param.*` properties; `problems` lists keyframe times that could not be read.

### `MeltArgs`

```text
MeltArgs(*args: Any, problems: list[Problem] | None = None)
```

melt arguments from `melt_args`; `problems` as in `Properties`.

### `generator_clip`

```text
generator_clip(effect_or_name: str | ShaderEffect | Path, id: str, track: str, start: Any, duration: Any = None, params: dict | None = None, out_dir: str | Path | None = None, frame_size: tuple[int, int] = (1920, 1080), effect_id: str = generator, end: Any = None) -> dict
```

An edit-spec clip whose picture the shader draws.

### `library_effect`

```text
library_effect(name: str, out_dir: str | Path | None = None) -> ShaderEffect
```

The library shader `name` converted and written (`<name>.hook`, `<name>.json`) to `out_dir`.

### `LIBRARY`

Constant: `dict`.

### `Generator`

```text
Generator(source: str, params: tuple[dict, ...], alpha: str, summary: str, overlay: bool = False) -> None
```

A library shader: Shadertoy source, typed params, alpha mode and what it is for.

### `base_picture`

```text
base_picture(frame_size: tuple[int, int], out_dir: str | Path | None = None) -> Path
```

A black opaque PNG at `frame_size` (written once) that a generator draws over.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_alpha` | shadertoy.py | Set alpha to 'keep', 'opaque' or 'shader'. |
| `bad_name` | shadertoy.py | Set name to lower-case letters, digits and underscores, starting with a letter. |
| `bad_param` | shadertoy.py | Remove the second '{name}' from params. |
| `bad_param` | shadertoy.py | Set {where} to {'name', 'type', 'min', 'max', 'default', 'label'}. |
| `bad_param` | shadertoy.py | Set {where}.default between {where}.min and {where}.max. |
| `bad_param` | shadertoy.py | Set {where}.default to "#RRGGBB" or [R, G, B] with whole numbers 0-255. |
| `bad_param` | shadertoy.py | Set {where}.min, .max and .default to numbers. |
| `bad_param` | shadertoy.py | Set {where}.name to a GLSL identifier that is not a Shadertoy built-in. |
| `bad_param` | shadertoy.py | Set {where}.type to float, color or bool. |
| `bad_time` | shadertoy.py | Set {where} to 0 or more. |
| `bad_time` | shadertoy.py | Set {where} to frames (50), seconds ('2s') or a timecode ('00:00:02:00'). |
| `empty_source` | shadertoy.py | Pass Shadertoy code with void mainImage(out vec4 fragColor, in vec2 fragCoord). |
| `filter_missing` | shadertoy.py | Install the MLT build with the placebo module and point MELT_BIN at its melt.exe. |
| `gl_builtin` | shadertoy.py | Use the fragCoord argument instead of gl_FragCoord and fragColor instead of gl_FragColor. |
| `glsl_error` | shadertoy.py | Check the source for a GLSL 4.50 syntax error near the end of the code. |
| `glsl_error` | shadertoy.py | Report this with the Shadertoy source, because the adapter's own code failed. |
| `glsl_error` | shadertoy.py | {fix} |
| `glsl_main` | shadertoy.py | Rename main() to void mainImage(out vec4 fragColor, in vec2 fragCoord), write the result to fragColor and use fragCoord instead of gl_FragCoord. |
| `melt_missing` | shadertoy.py | Set MELT_BIN to a melt.exe that has the placebo.shader filter. |
| `missing_main_image` | shadertoy.py | Add void mainImage(out vec4 fragColor, in vec2 fragCoord) and write the pixel colour to fragColor. |
| `no_fps` | shadertoy.py | Pass fps= to melt_args or param_properties, or set {where} to a frame number. |
| `unsupported_channel_use` | shadertoy.py | In the source, sample the clip with texture(iChannel0, uv), uv in 0..1. |
| `unsupported_uniform` | shadertoy.py | In the source, use iChannelResolution[0] or iResolution. |
| `unused_param` | shadertoy.py | Remove '{p['name']}' from params or use it in the source. |

## Rendering a converted shader with melt

```python runnable needs=melt
import os, subprocess
from pathlib import Path
from PIL import Image
melt = Path(os.environ.get("MELT_BIN", r"F:\CraftRoot\bin\melt.exe"))
Path("p320.txt").write_text("width=320\nheight=180\nframe_rate_num=25\nframe_rate_den=1\nprogressive=1\n"
                            "sample_aspect_num=1\nsample_aspect_den=1\ndisplay_aspect_num=16\n"
                            "display_aspect_den=9\ncolorspace=709\n")
grey = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n"
                         "    fragColor = vec4(vec3(0.5), 1.0);\n}", "grey", alpha="opaque")
grey.write("shaders")
env = dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"])
subprocess.run([str(melt), "-profile", "p320.txt", "color:0xffffffff", "out=0", *melt_args(grey),
                "-consumer", "avformat:grey%03d.png", "vcodec=png", "pix_fmt=rgba",
                "mlt_image_format=rgba"],
               env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
print(Image.open("grey001.png").convert("RGBA").getpixel((160, 90)))
```

```text output
(127, 127, 127, 255)
```

## Known limits

- Kdenlive loads only `ae_*.json` descriptors today, so a `gen.<name>` descriptor is not listed in Kdenlive yet.
- A GLSL error does not stop the render: the filter passes the picture through unchanged and melt exits 0.
  `compile_check` reads the glslang message from melt's log.
- The filter has one input texture: no `iChannel1` to `iChannel3`, no multipass, no previous frame, no audio.
- Two-input transitions need a new MLT transition (see `mcp_kdenlive/shaders/TRANSITIONS.md`).
