# Reference: `animate` (motion on a clip)

`animate` is a list of tracks on a clip. Each track moves one property.
Properties: `x` and `y` (pixel offsets from the centred position, or `"10%"` of the frame),
`scale` (1 is the full frame, about the frame centre), `rotation` (degrees) and `opacity` (0 to 1).
Times inside `animate` count from the clip start, not from the timeline start.

## Track forms

Tween form: `{"property", "from", "to", "duration", "start" (optional, default 0), "ease"}`.

Keyframe form: `{"property", "keyframes": [{"at", "value", "ease"}, ...]}`.
The `ease` of a keyframe shapes the motion that arrives at it, as in GSAP.
The ease on the first keyframe has no effect.

Add `"exact": true` to a track to bake GSAP's curve where MLT's native type differs (`back`, `elastic`).

The compiler writes one MLT `rect` string (`x y w h opacity`) for `x`, `y`, `scale` and `opacity`, and a
separate `rotation` string. MLT has one type per keyframe for the whole `rect`. When two properties move
over different times or with different eases, that segment is baked to one key per frame, with a note.
See `ease-table.md` for every ease name.

## Functions and types in `mcp_kdenlive.edit`

### `compile_transform`

```text
compile_transform(tracks: list[dict], fps: float, frame_size: tuple[int, int] = (1920, 1080), anchor: tuple[float, float] = (0.5, 0.5), exact: bool = False, where: str = ) -> CompiledTransform
```

Compile x, y, scale, opacity and rotation tracks to a `rect` and a `rotation` string.

```python runnable
from mcp_kdenlive.edit import compile_transform
tracks = [
    {"property": "opacity", "from": 0, "to": 1, "duration": "0.4s", "ease": "power2.out"},
    {"property": "y", "from": 80, "to": 0, "duration": "0.4s", "ease": "power2.out"},
]
result = compile_transform(tracks, 25, (1920, 1080))
print(result.rect)
print(result.baked, result.notes)
mixed = compile_transform([tracks[0], {**tracks[1], "ease": "expo.out"}], 25, (1920, 1080))
print(mixed.baked_segments)
```

```text output
0h=0 80 1920 1080 0;10=0 0 1920 1080 1
False []
[(0, 10, 'the moving properties use different eases (y expo.out, opacity power2.out)')]
```

### `compile_track`

```text
compile_track(track: dict, fps: float, clamped: bool = False, exact: bool | None = None, where: str = ) -> CompiledTrack
```

Compile one numeric track to an MLT animation string.

```python runnable
from mcp_kdenlive.edit import compile_track
print(compile_track({"property": "level", "keyframes": [
    {"at": 0, "value": 0}, {"at": 10, "value": 1, "ease": "expo.out"},
    {"at": 20, "value": 0.5, "ease": "steps(1)"}]}, 25).animation)
t = compile_track({"property": "opacity", "from": 0, "to": 1, "duration": 4, "ease": "back.out"}, 25, clamped=True)
print(t.animation)
for n in t.notes:
    print(n.code, "|", n.fix)
```

```text output
0q=0;10|=1;20=0.5
0w=0;4=1
overshoot_clipped | Change the ease of opacity over frames 0-4 to one that does not overshoot, such as 'power2.out'.
curve_differs | Set exact: true on the opacity track to bake GSAP's curve, or accept MLT's shape.
```

### `ease_value`

```text
ease_value(name: str | Ease, t: float, duration_s: float = 1.0) -> float
```

Progress (0 at t=0, 1 at t=1) of the named ease as GSAP defines it.

```python runnable
from mcp_kdenlive.edit import ease_value
print([round(ease_value("power2.out", t / 4), 4) for t in range(5)])
print(round(ease_value("spring(0.5,2)", 0.5, duration_s=1.0), 4))
```

```text output
[0.0, 0.5781, 0.875, 0.9844, 1.0]
0.9892
```

### `parse_ease`

```text
parse_ease(name: Any) -> Ease
```

Parse a GSAP-style ease name. Raise ValueError with a readable message if unknown.

```python runnable
from mcp_kdenlive.edit import parse_ease
print(parse_ease("cubic"), parse_ease("cubic").native)
try:
    parse_ease("power5.out")
except ValueError as exc:
    print(exc)
```

```text output
Ease(family='power2', direction='out', params=(), name='power2.out') h
ease 'power5.out' is unknown
```

### `EASE_MAP`

Constant: `dict`.

```python runnable
from mcp_kdenlive.edit import EASE_MAP
print(len(EASE_MAP), EASE_MAP["power2.out"], EASE_MAP["bounce.inOut"], repr(EASE_MAP["none"]))
```

```text output
60 h D ''
```

### `CompiledTransform`

```text
CompiledTransform(rect: str | None, rotation: str | None, baked: bool, baked_segments: list[tuple[int, int, str]] = <factory>, notes: list[Problem] = <factory>) -> None
```

Result of `compile_transform`. `baked_segments` lists (first, last frame, reason).

### `CompiledTrack`

```text
CompiledTrack(property: str, animation: str, baked: bool, notes: list[Problem] = <factory>) -> None
```

Result of `compile_track`.

### `AnimateError`

```text
AnimateError(problems: list[Problem])
```

Raised by compile functions on invalid input; carries the problems.

```python runnable
from mcp_kdenlive.edit import AnimateError
try:
    compile_track({"property": "x", "keyframes": [{"at": 10, "value": 0}, {"at": 5, "value": 1}]}, 25)
except AnimateError as exc:
    print([(p.code, p.fix) for p in exc.problems])
```

```text output
[('keyframe_order', "Sort track.keyframes by 'at' and give each a different frame.")]
```

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_duration` | animate.py | Set {where}.duration to a positive time such as '0.5s'. |
| `bad_ease` | animate.py | Set {where}{sub} to a GSAP ease such as 'power2.out', 'expo.inOut' or 'none'. |
| `bad_property` | animate.py | Set {where}.property to one of {allowed}. |
| `bad_time` | animate.py | Set {where}{sub} to a time such as 12 or '0.5s'. |
| `bad_type` | animate.py | Set {where} to an object with 'property' and 'keyframes'. |
| `bad_type` | animate.py | Set {where}.keyframes to a list of {at, value, ease} objects. |
| `bad_type` | animate.py | Set {where}.keyframes[{i}] to {'at': ..., 'value': ...}. |
| `bad_value` | animate.py | Set the value in {where} to a number or a percentage such as '10%'. / . |
| `baked` | animate.py | Use a named ease such as 'power2.out' for {prop} over frames {a.frame}-{b.frame} to keep it editable as two keyframes. |
| `baked_segment` | animate.py | Give {names} the same ease and the same keyframe times over frames {u0}-{u1} to keep this segment editable. |
| `curve_differs` | animate.py | Set exact: true on the {prop} track to bake GSAP's curve, or accept MLT's shape. |
| `duplicate_property` | animate.py | Merge the two '{prop}' tracks into one keyframes list. |
| `keyframe_order` | animate.py | Sort {where}.keyframes by 'at' and give each a different frame. |
| `keyframe_outside` | animate.py | Set the 'at' (or 'duration') in {where} so keyframes end by frame {clip_duration}. |
| `keyframe_outside` | animate.py | Set the 'at' (or 'start') in {where} to 0 or later; times count from the clip start. |
| `missing_field` | animate.py | Add {where}.keyframes[{i}].{name}. |
| `missing_field` | animate.py | Add {where}.{name}, or give {where}.keyframes instead. |
| `mixed_forms` | animate.py | Remove {where}.{name} or remove {where}.keyframes. |
| `overshoot_clipped` | animate.py | Change the ease of {prop} over frames {f0}-{f1} to one that does not overshoot, such as 'power2.out'. |
