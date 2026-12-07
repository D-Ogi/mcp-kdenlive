# Reference: vector clips (`mcp_kdenlive.vector`)

Shapes, line drawings, charts and animated icons written as data (plan item L8). A scene compiles to a
Lottie `.json` file; MLT's `glaxnimate` producer renders it with alpha, and a person can open it in
Glaxnimate from Kdenlive to edit it. In the edit spec such a file is a normal clip on a video track:
`vector_clip` writes the file and returns the clip with its duration and its `content` box.

What the producer does (measured with melt on 2026-12-07, 320x180, pixels read back): bezier ease
handles, hold keys, trim paths, rounded rectangles, group transforms and straight alpha render as
Lottie defines them. A Lottie at another frame rate maps by time; a scene larger than the project
frame is scaled to fit, so make the scene the project size. Text layers render but ignore their
alignment, so text is not drawn in vector files: use Kdenlive titles (`bar_chart` gives
`label_boxes` for them).

Scene format:

```text
{"size": [w, h], "fps": 25, "duration": "2s", "layers": [layer, ...]}      layers bottom first
layer: {"type": "rect" | "ellipse" | "path" | "line" | "polygon" | "group", "id",
        "x", "y", "w", "h", "radius"          rect and ellipse: box with its top-left corner
        "d" or "points" (+ "closed")          path; "points" for line and polygon
        "layers"                              group
        "fill", "stroke", "stroke_width", "cap", "join", "opacity", "rotation", "scale",
        "origin": [0.5, 0.5]                  pivot of scale and rotation, fractions of the box
        "trim": [start, end]                  part of the outline drawn, 0..1
        "animate": [track, ...]}              as in edit.animate; times from the scene start
```

Animated properties: `x`, `y` (pixels added to the layer's place), `scale`, `scale_x`, `scale_y`,
`rotation` (degrees), `opacity`, `trim_start`, `trim_end` (0..1). Eases: `cubic-bezier` is exact,
`steps(n)` becomes hold keys, other eases use the closest bezier when it is within 1 unit (pixel,
degree, percent) or 1 % of the change; otherwise the segment is baked to one key per frame and
`write` returns a `baked` note. `power1` and `power2` in and out, `back.out` and `circ.out` fit
exactly or almost; `elastic`, `bounce` and springs are baked.

## Functions and types in `mcp_kdenlive.vector`

### `line_draw`

```text
line_draw(d: str, duration: Any = 1s, ease: str = power2.inOut, size=(1920, 1080), fps: float = 25, stroke: str = #ffffff, stroke_width: float = 8, hold: Any = 1s, start: Any = 0) -> dict
```

A stroke drawn along SVG path data `d` (a trim-path reveal), then held.

```python runnable
from mcp_kdenlive.vector import line_draw, write
scene = line_draw("M 200 800 C 600 200 1300 200 1720 800", duration="1.2s", ease="power2.inOut")
vf = write(scene, "out/swoosh.json")
print(vf.path, vf.duration, vf.content, vf.notes)
```

```text output
out/swoosh.json 55 {'w': 1528.0, 'h': 608.0, 'anchor': [0.5, 0.463]} []
```

### `bar_chart`

```text
bar_chart(values: list[float], labels: list[str] | None = None, size=(1920, 1080), fps: float = 25, box: tuple[float, float, float, float] | None = None, colors: Any = (#4e79a7, #f28e2b, #e15759, #76b7b2, #59a14f, #edc948, #b07aa1, #ff9da7), gap: float = 0.3, grow: Any = 0.6s, stagger: Any = 0.12s, ease: str = power3.out, hold: Any = 1.5s, max_value: float | None = None, radius: float = 0, baseline: str | None = #ffffff) -> dict
```

Vertical bars that grow from the baseline one after another.

```python runnable
from mcp_kdenlive.vector import bar_chart
scene = bar_chart([12, 30, 21, 44], labels=["Q1", "Q2", "Q3", "Q4"])
print(scene["duration"], [l["id"] for l in scene["layers"]])
print(scene["label_boxes"][0])
```

```text output
62 ['baseline', 'bar0', 'bar1', 'bar2', 'bar3']
{'text': 'Q1', 'x': 288.0, 'y': 872.0, 'w': 336.0, 'h': 60.0}
```

### `progress_ring`

```text
progress_ring(value: float, size=(1920, 1080), fps: float = 25, center: tuple[float, float] | None = None, radius: float = 160, stroke_width: float = 24, color: str = #4e79a7, track_color: str | None = #ffffff33, duration: Any = 1s, ease: str = power2.out, hold: Any = 1s) -> dict
```

A ring that fills clockwise from the top to `value` (0..1) over a faint full ring.

### `underline`

```text
underline(width: float, x: float | None = None, y: float | None = None, size=(1920, 1080), fps: float = 25, thickness: float = 8, color: str = #ffffff, duration: Any = 0.5s, ease: str = power3.out, hold: Any = 1s, from_side: str = left) -> dict
```

A bar of `width` that grows from `from_side` (left, right or center); `x`, `y` is its left end.

### `box_reveal`

```text
box_reveal(w: float, h: float, x: float | None = None, y: float | None = None, size=(1920, 1080), fps: float = 25, color: str = #ffffff, duration: Any = 0.4s, cover: Any = 0.2s, ease: str = power3.inOut, out: bool = True, hold: Any = 0s) -> dict
```

A box that wipes in from the left, stays for `cover`, then wipes out to the right.

### `arrow`

```text
arrow(start: tuple[float, float], end: tuple[float, float], size=(1920, 1080), fps: float = 25, color: str = #ffffff, stroke_width: float = 8, head: float = 28, duration: Any = 0.6s, ease: str = power2.inOut, hold: Any = 1s, curve: float = 0.0) -> dict
```

A line drawn from `start` to `end`, then its head pops in at the tip.

### `write`

```text
write(scene: dict, path: str | Path) -> VectorFile
```

Write the scene as a Lottie `.json` file. Raise `VectorError` on problems.

### `to_lottie`

```text
to_lottie(scene: dict, notes: list[Problem] | None = None) -> dict
```

Lottie JSON (a dict) of a scene. Raise `VectorError` when `check_vector` finds problems.

```python runnable
from mcp_kdenlive.vector import to_lottie
scene = {"size": [1920, 1080], "fps": 25, "duration": "1s", "layers": [
    {"type": "ellipse", "id": "dot", "x": 910, "y": 490, "w": 100, "h": 100, "fill": "#e15759",
     "animate": [{"property": "scale", "from": 0, "to": 1, "duration": "0.5s", "ease": "back.out"}]}]}
notes = []
doc = to_lottie(scene, notes)
print(doc["op"], doc["layers"][0]["ks"]["s"]["k"][0], notes)
```

```text output
25 {'t': 0, 's': [0.0, 0.0, 100.0], 'o': {'x': [0.333, 0.333, 0.333], 'y': [1.567, 1.567, 1.567]}, 'i': {'x': [0.667, 0.667, 0.667], 'y': [1.0, 1.0, 1.0]}} []
```

### `check_vector`

```text
check_vector(scene: Any) -> list[Problem]
```

Every problem of a scene, each with a one-sentence fix. Empty means it compiles.

```python runnable
from mcp_kdenlive.vector import check_vector
scene = {"size": [1920, 1080], "fps": 25, "duration": "1s",
         "layers": [{"type": "rect", "w": 100, "h": 50, "animate": [{"property": "y", "from": 0, "to": 9,
                                                                    "duration": "2s"}]}]}
for p in check_vector(scene):
    print(p.code, "|", p.message, "|", p.fix)
```

```text output
invisible | the rect has neither fill nor stroke | Give layers[0] a 'fill' or a 'stroke' colour.
keyframe_outside | keyframe at frame 50 is after the clip end (frame 25) | Set the 'at' (or 'duration') in layers[0].animate[0] so keyframes end by frame 25.
```

### `from_svg`

```text
from_svg(svg_text: str, fps: float = 25, duration: Any = 2s) -> dict
```

A scene with the static shapes of an SVG document (see the module docstring).

```python runnable
from mcp_kdenlive.vector import from_svg
scene = from_svg('<svg viewBox="0 0 100 50"><rect width="40" height="20" fill="teal"/>'
                 '<text>hi</text><path d="M50 40 L90 10" stroke="white" stroke-width="3"/></svg>')
print(scene["layers"], scene["notes"])
```

```text output
[{'type': 'rect', 'x': 0.0, 'y': 0.0, 'w': 40.0, 'h': 20.0, 'fill': '#008080'}, {'type': 'path', 'd': 'M50 40 C50 40 90 10 90 10', 'fill': '#000000', 'stroke': '#ffffff', 'stroke_width': 3.0}] ['skipped: text (use a Kdenlive title)']
```

### `vector_clip`

```text
vector_clip(scene: dict, clip_id: str, track: str, start: Any, out_dir: str | Path, fps: float | None = None, frame_size: tuple[int, int] | None = None, **fields: Any) -> dict
```

Write `<out_dir>/<clip_id>.json` and return the edit-spec clip for it.

```python runnable
from mcp_kdenlive.vector import underline, vector_clip
clip = vector_clip(underline(600, y=700), "ul", "V3", "beat:8", "out", fps=25)
print(clip)
```

```text output
{'id': 'ul', 'source': 'out/ul.json', 'track': 'V3', 'start': 'beat:8', 'duration': 38, 'content': {'w': 600.0, 'h': 8.0, 'anchor': [0.5, 0.6481]}}
```

### `render_check`

```text
render_check(path: str | Path, frames: list[int], melt: str | Path | None = None, work_dir: str | Path | None = None, timeout: float = 300) -> RenderCheck
```

Render a Lottie `.json` file with melt at its own size and rate; keep `frames`.

```python runnable needs=ffmpeg,melt
from mcp_kdenlive.vector import progress_ring, render_check, write
vf = write(progress_ring(0.5, size=(320, 180), radius=60, stroke_width=10, track_color=None), "out/ring.json")
rc = render_check(vf.path, [0, vf.duration - 1], work_dir="out/check")
print(rc.problems, rc.box(0), rc.box(vf.duration - 1), rc.sample(vf.duration - 1, 220, 90))
```

```text output
[] None (155, 25, 70, 130) (78, 121, 168, 255)
```

### `fit_bezier`

```text
fit_bezier(ease: str, duration_s: float = 1.0) -> tuple[tuple[float, float, float, float], float]
```

`((x1, y1, x2, y2), max_error)`: the cubic-bezier closest to `ease` (error in progress, 0..1).

```python runnable
from mcp_kdenlive.vector import fit_bezier
for ease in ("power2.out", "power3.inOut", "expo.out", "elastic.out"):
    print(ease, fit_bezier(ease))
```

```text output
power2.out ((0.3333, 1.0, 0.6667, 1.0), 0.0)
power3.inOut ((0.7, -0.1049, 0.3, 1.1049), 0.00684)
expo.out ((0.1828, 1.3454, 0.6, 0.8875), 0.01731)
elastic.out ((0.1371, 2.3256, 0.0, 0.4249), 0.17887)
```

### `content_box`

```text
content_box(scene: dict) -> tuple[float, float, float, float]
```

`(x, y, w, h)` around every layer at rest, strokes included (animation not included).

### `is_vector_source`

```text
is_vector_source(source: str) -> bool
```

True for a file the glaxnimate producer reads (`.json`, `.rawr`, `.svg`).

### `VectorFile`

```text
VectorFile(path: str, duration: int, fps: float, content: dict, notes: list[Problem]) -> None
```

A written Lottie file: `duration` in scene frames, `content` as `{"w", "h", "anchor"}`.

### `RenderCheck`

```text
RenderCheck(path: str, size: tuple[int, int], images: dict[int, np.ndarray] = <factory>, problems: list[Problem] = <factory>) -> None
```

Frames rendered by melt's glaxnimate producer as RGBA arrays (straight alpha).

### `VectorError`

```text
VectorError(problems: list[Problem])
```

A scene that cannot be compiled; `.problems` holds every problem with its fix line.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_cap` | lottie.py | Set {where}.cap to butt, round or square. |
| `bad_color` | lottie.py | Set {where}.{k} to a colour such as '#ff3366' or 'none'. |
| `bad_duration` | lottie.py | Set 'duration' to frames or a time such as '2s'. |
| `bad_extension` | lottie.py | Give the file a .json name; the glaxnimate producer reads Lottie from .json. |
| `bad_fps` | lottie.py | Set 'fps' to the project frame rate, for example 25. |
| `bad_join` | lottie.py | Set {where}.join to miter, round or bevel. |
| `bad_layer_type` | lottie.py | Set {where}.type to one of {', '.join(TYPES)}. |
| `bad_origin` | lottie.py | Set {where}.origin to fractions of the layer box, for example [0.5, 1]. |
| `bad_path` | lottie.py | Correct {where}.d; it is SVG path data such as 'M 0 0 L 100 50'. |
| `bad_points` | lottie.py | Set {where}.points to [[x, y], [x, y], ...] in pixels. |
| `bad_size` | lottie.py | Set 'size' to [width, height], for example [1920, 1080]. |
| `bad_stroke_width` | lottie.py | Set {where}.stroke_width to a width in pixels. |
| `bad_trim` | lottie.py | Set {where}.trim to [start, end] as fractions of the outline, for example [0, 0.5]. |
| `bad_type` | lottie.py | Pass a dict with 'size', 'fps', 'duration' and 'layers'. |
| `bad_type` | lottie.py | Set {where} to an object with a 'type'. |
| `bad_type` | lottie.py | Set {where}.animate to a list of tracks. |
| `bad_value` | lottie.py | Set {where}.scale to a factor such as 1.2 or [1, 0.5]. |
| `bad_value` | lottie.py | Set {where}.{k} to a number. |
| `baked` | lottie.py | Give the values that change together one ease over the same keyframes, or use a standard ease, to keep the curve editable. |
| `duplicate_id` | lottie.py | Give {where} an id no other layer has. |
| `duplicate_track` | lottie.py | Merge the two {prop} tracks of {where} into one track with keyframes. |
| `frame_outside` | render.py | Ask for frames from 0 to {op - 1}. |
| `invisible` | lottie.py | Give {where} a 'fill' or a 'stroke' colour. |
| `melt_missing` | render.py | Set MELT_BIN to a melt.exe that has the glaxnimate producer. |
| `missing_field` | lottie.py | Give {where} SVG path data in 'd' or a list of [x, y] in 'points'. |
| `missing_field` | lottie.py | Set {where}.{k} to a size in pixels. |
| `no_layers` | lottie.py | Add at least one layer to 'layers', for example {'type': 'rect', ...}. |
| `no_layers` | lottie.py | Add the grouped layers to {where}.layers. |
| `render_failed` | render.py | Check the file with check_vector and that melt has the glaxnimate producer. |
| `scale_conflict` | lottie.py | Animate either 'scale' or 'scale_x' and 'scale_y' on {where}. |
| `unknown_field` | lottie.py | Remove {k}; scene fields are {', '.join(SCENE_FIELDS)}. |
| `unknown_field` | lottie.py | Remove {where}.{k}; a {kind} layer takes {', '.join(allowed)}. |
| `unreadable` | render.py | Write the file with vector.write(scene, path) and pass that path. |
