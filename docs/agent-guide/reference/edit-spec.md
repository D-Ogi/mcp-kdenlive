# Reference: edit spec (`mcp_kdenlive.edit`)

An edit spec is a dict that describes one whole sequence: tracks, clips and markers.
`apply_edit` makes the timeline match it as one unit that `undo_last_apply` undoes.
In Kdenlive the summary says how many undo steps the apply made. `undo_last_apply` undoes only those steps, and refuses (`undo_refused`) when nothing was recorded or the person edited after the apply. An apply with no changes opens no undo group, because opening one deletes the redo steps.
Times are frames (`12`, `"12f"`, `"12"`), seconds (`"4s"`) or timecode (`"00:00:04:00"`).
Seconds become frames with half-up rounding: `floor(seconds * fps + 0.5)`.

## Fields

| Level | Field | Required | Meaning |
|---|---|---|---|
| top | `version` | no | Always 1. |
| top | `fps` | no | Must equal the project fps when given. |
| top | `frame_size` | no | `[width, height]`; must equal the project size when given. |
| top | `tracks` | yes | List of `{id, kind}`, bottom layer first. `kind` is `video` or `audio`. Video tracks already on the timeline must be in its order; audio tracks may be in any order (a new Kdenlive project has A2, A1). |
| top | `clips` | yes | List of clips and stagger groups. |
| top | `markers` | no | List of `{at, label, color, managed}`. `color` defaults to `Purple`. |
| top | `components` | no | Component definitions for mounts in `clips`, see `components.md`. |
| clip | `id` | yes | Unique name. |
| clip | `source` | yes | File path, or a colour: `"color:#rrggbb"` (`#rrggbbaa` with alpha), a picture with no sound that fills the frame. In Kdenlive it is a colour clip (`create_color_clip`), else a PNG of the colour in the work folder. |
| clip | `track` | yes | A track `id`. |
| clip | `start` | yes | Position on the timeline (see below). |
| clip | `duration` | yes | Time value. The clip covers `[start, start + duration)`. |
| clip | `in` | no | Source in point, default 0; `"shot:3"` is the first frame of shot 3 of a video source (shots count from 0; `sources.md`). |
| clip | `speed` | no | Default 1.0. |
| clip | `animate` | no | Motion tracks, see `animate.md`. |
| clip | `effects` | no | Effects in order, first applied first: blur, brightness, saturation, tint, crop, mask, fades, shaders; see `effects.md`. |
| clip | `mix` | no | `{"duration", "type"}`: a mix with the previous clip on the track, across the cut. See `effects.md`. |
| clip | `volume`, `fade_in`, `fade_out` | no | Sound: gain in dB, sound fades as times; an `animate` track on `volume` is an envelope. See `effects.md`. |
| clip | `managed` | no | Default true. `false` marks an item made by hand; the planner never touches it. |
| clip | `from` | no | Set by `expand` on clips a component made; `fold` reads it. Do not write it by hand. |
| clip | `content` | no | `{"w", "h", "anchor"}`: the drawn box of a full-frame clip such as a title, for `staysInFrame` (see `checks.md`). |
| clip | `streams` | no | `both` (default), `video` (picture only, on a video track) or `audio` (sound only, on an audio track). |
| clip | `partner_of` | no | Only in `describe` output: the sound part of a video clip with sound. `apply_edit` ignores clips that have it. |
| clip | `end` | no | Instead of `duration`: any position (`"beat:22"`), end exclusive. |
| clip | `remap` | no | Speed ramp as time-map keys `[{"at", "source", "ease"}]`; see Speed ramps. |
| clip | `pitch` | no | `true`: keep the sound's pitch under a remap. |

### Picture and sound

A video file with sound on a video track brings its sound along, as in Kdenlive: the sound part goes to the
mirror audio track, at the same start, duration and in point, with id `<clip>.audio` and `partner_of`. The
mirror of the first video track is the audio track listed last (the one next to the video tracks), of the
second video track the one before it, and so on. A backend that knows which sources have sound
(`MemoryBackend(audio_sources=...)`, `KdenliveBackend` through ffprobe) reports, in the dry run and before any
change, a sound part whose range is taken (`partner_overlap`, naming both clips) or that has no audio track
(`no_partner_track`). Set `"streams": "video"` on the clip to leave its sound out.
| group | `group`, `start`, `stagger` | yes | Clips placed at `start + i * stagger`. Members have no `start`. |

### Speed ramps

Two ways to write a variable speed (MLT's `timeremap` link; Kdenlive's time remap):

- `"remap": [{"at": 0, "source": 0}, {"at": "2s", "source": "4s", "ease": "power2.out"}, ...]`: `at` is the
  time from the clip start, `source` the time in the source file that plays there, `ease` the way to that
  key. Before the first key its frame shows, after the last key the last one (a freeze). `in` must be 0.
- An `animate` track on `"speed"`: values 0.1 to 10 (0 holds the frame, -10 to -0.1 plays backwards), same
  track format and eases as other tracks, starting at the clip's `in`. It becomes time-map keys within a
  quarter frame of the exact curve; a note gives the count. `edit.remap.ramp([(1, "1s"), (0.25, "2s"),
  (2, "1s")], fps)` makes such a track from speed segments.

`"pitch": true` keeps the sound's pitch. `speed` with a remap, a remap and a speed lane on one clip, a remap
on a still, and `pitch` without a remap are refused. The map must stay inside the source
(`remap_past_source`, `remap_before_source`). When the source file exists, `validate` reads its length once
(`sources.source_length`, from the source index, cached by path, modification time and size) and also refuses an `in` plus duration past
its end (`in_past_source`) and a mix tail the file does not have; `preflight` lists the files it could not
read under what it did not check. Effect and motion keys count timeline frames from the clip
start, as without a remap. A mix INTO a remapped clip is refused (`remap_mix_head`: its chain has no frames
before the start); the clip before a mix holds its last key's frame under the mix (note `remap_mix_tail`).
The last key at `at` = the clip's duration is the key Kdenlive writes one frame after the last frame.

## Positions

A position is an anchor, optionally followed by `+<time>` or `-<time>`.

| Anchor | Meaning |
|---|---|
| a time value | Absolute, for example `"4s"`, `120`, `"4s+2f"`. |
| `after:<id>` | The end of that clip, so the new clip touches it. |
| `with:<id>` | The start of that clip. |
| `after:prev`, `with:prev` | The previous clip in the `clips` list. |
| `marker:<label>` | A marker from the spec, then from `context["markers"]`. |
| `beat:<n>` | Beat n (0-based) from `context = {"bpm", "beat_offset"}`. |

`frame_of(position, fps, context, spec)` gives the frame of one position (`"beat:19+0.3s"`), and
`position_frames` of several. A length (a recipe `duration`, a kinetic `stagger`, `hold`,
`entrance_length`) may be in beats, `"1beat"` or `"0.5beats"`: `length_frames` turns it into frames
and `beat_steps` gives a stagger that keeps every step on the beat grid.

## Functions and types in `mcp_kdenlive.edit`

### `apply_edit`

```text
apply_edit(backend: TimelineBackend, spec: dict, fps: float, context: dict | None = None, label: str = apply_edit, dry_run: bool = False, library: Any = None) -> ApplyResult
```

Bring the backend's timeline to the state `spec` describes, undone as one unit by `undo_last_apply`.

```python runnable
from mcp_kdenlive.edit import MemoryBackend, apply_edit

FPS = 25
spec = {
    "tracks": [{"id": "V1", "kind": "video"}],
    "clips": [
        {"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": "2s"},
        {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": "after:a", "duration": "3s"},
    ],
}
backend = MemoryBackend(fps=FPS)
print(apply_edit(backend, spec, FPS, dry_run=True).summary)
result = apply_edit(backend, spec, FPS)
print(result.ok, result.summary)
spec["clips"] = [{**spec["clips"][1], "start": 50}]  # drop "a"; "b" no longer anchors on it
print(apply_edit(backend, spec, FPS).summary)
```

```text output
Dry run, nothing changed: would apply 3 operation(s) as one undo step 'apply_edit': 1 add_track, 2 insert_clip.
True Applied 3 operation(s) as one undo step 'apply_edit': 1 add_track, 2 insert_clip.
Applied 1 operation(s) as one undo step 'apply_edit': 1 delete_clip.
Deleted 1 clip(s): a (left out; a spec describes the whole sequence).
```

### `validate`

```text
validate(spec: Any, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, library: Any = None) -> list[Problem]
```

Return every problem in `spec` for a project at `fps`. An empty list means valid.

```python runnable
from mcp_kdenlive.edit import validate

bad = {"tracks": [{"id": "V1", "kind": "video"}],
       "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V2", "start": 0, "durration": 50}]}
for p in validate(bad, 25):
    print(p.code, "|", p.where, "|", p.fix)
```

```text output
unknown_field | clips[0] (id 'a').durration | Rename clips[0] (id 'a').durration to 'duration'.
missing_field | clips[0] (id 'a').duration | Add clips[0] (id 'a').duration.
unknown_track | clip 'a'.track | Set clip 'a'.track to one of V1, or add it to tracks.
```

### `format_problems`

```text
format_problems(problems: list[Problem]) -> str
```

Return one text block per problem, each ending in a line that starts with `Fix:`.

```python runnable
from mcp_kdenlive.edit import format_problems
print(format_problems(validate(bad, 25)[:1]))
```

```text output
[unknown_field] clips[0] (id 'a').durration: unknown field 'durration'
Fix: Rename clips[0] (id 'a').durration to 'duration'.
```

### `normalize`

```text
normalize(spec: dict, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, library: Any = None) -> dict
```

Return a new dict in canonical form.

```python runnable
from mcp_kdenlive.edit import normalize
doc = normalize(spec, 25)
print(doc["clips"])
```

```text output
[{'id': 'b', 'source': 'C:/media/b.mp4', 'track': 'V1', 'start': 50, 'duration': 75, 'in': 0, 'speed': 1.0, 'animate': [], 'animation': None, 'managed': True}]
```

### `parse_time`

```text
parse_time(value: Any, fps: float | int | Fraction) -> int
```

Convert a time value to an int frame count. Raise `TimeFormatError` if invalid.

```python runnable
from mcp_kdenlive.edit import parse_time
print([parse_time(v, 25) for v in (12, "12f", "12", "0.5s", "0.02s", "00:00:01:05")])
```

```text output
[12, 12, 12, 13, 1, 30]
```

### `resolve_positions`

```text
resolve_positions(spec: dict, fps: float, context: dict | None = None) -> tuple[dict, list[Problem]]
```

Return `(resolved_spec, problems)`.

```python runnable
from mcp_kdenlive.edit import resolve_positions
staggered = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
             "clips": [{"id": "bg", "source": "C:/media/bg.mp4", "track": "V1", "start": 0, "duration": "8s"},
                       {"group": [{"id": f"w{i}", "source": f"C:/media/w{i}.png", "track": "V2", "duration": 10}
                                  for i in range(3)],
                        "start": "with:bg+1s", "stagger": "0.4s"},
                       {"id": "end", "source": "C:/media/end.png", "track": "V2", "start": "beat:12",
                        "duration": 25}]}
resolved, problems = resolve_positions(staggered, 25, {"bpm": 120, "beat_offset": "0.1s"})
print({c["id"]: c["start"] for c in resolved["clips"]}, problems)
```

```text output
{'bg': 0, 'w0': 25, 'w1': 35, 'w2': 45, 'end': 153} []
```

### `beat_frame`

```text
beat_frame(n: int, fps: float, bpm: Any, beat_offset: Any = 0, corrections: Any = None) -> int
```

Frame of beat `n`: `floor((offset_s + n * 60 / bpm + c) * fps + 0.5)`, exact fractions.

```python runnable
from mcp_kdenlive.edit import beat_frame
print([beat_frame(n, 25, 128, "0.213s") for n in range(6)])
```

```text output
[5, 17, 29, 40, 52, 64]
```

### `describe`

```text
describe(backend: TimelineBackend) -> dict
```

Return the timeline in canonical form; edit it and pass it back to `apply_edit`.

```python runnable
from mcp_kdenlive.edit import describe
print(describe(backend)["clips"])
```

```text output
[{'id': 'b', 'source': 'C:/media/b.mp4', 'track': 'V1', 'start': 50, 'duration': 75, 'in': 0, 'speed': 1.0, 'animate': [], 'animation': None, 'managed': True}]
```

### `plan`

```text
plan(current: dict, wanted: dict, context: dict | None = None, library: Any = None) -> list[Operation]
```

Return the ordered operations that turn `current` into `wanted` (canonical dicts).

```python runnable
from mcp_kdenlive.edit import plan
current = describe(backend)
wanted = normalize({"tracks": [{"id": "V1", "kind": "video"}],
                    "clips": [{"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 0,
                               "duration": "3s"}]}, 25)
for op in plan(current, wanted):
    print(op.kind, op.target, op.args)
```

```text output
move_clip b {'clip_id': 'b', 'track': 'V1', 'start': 0}
```

### `check_against_current`

```text
check_against_current(current: dict, wanted: dict) -> list[Problem]
```

Problems that only show against the live timeline: hand-made items in the way.

```python runnable
from mcp_kdenlive.edit import check_against_current
backend.add_manual_clip("hand", "C:/media/hand.mp4", "V1", 200, 50)
wanted = normalize({"tracks": [{"id": "V1", "kind": "video"}],
                    "clips": [{"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 190,
                               "duration": "3s"}]}, 25)
for p in check_against_current(describe(backend), wanted):
    print(p.code, "|", p.fix)
```

```text output
overlaps_manual_clip | Change the start or track of clip 'b' so it clears frames 200-249.
```

### `MemoryBackend`

```text
MemoryBackend(fps: float = 25, frame_size: tuple[int, int] = (1920, 1080), audio_sources=())
```

Complete in-memory `TimelineBackend`. Records every call for tests.

```python runnable
b2 = MemoryBackend(fps=25)
apply_edit(b2, spec, 25)
print(b2.operation_calls())
```

```text output
[('add_track', {'track_id': 'V1', 'kind': 'video', 'index': 0}), ('insert_clip', {'clip_id': 'b', 'source': 'C:/media/b.mp4', 'track': 'V1', 'start': 50, 'duration': 75, 'in_point': 0, 'speed': 1.0})]
```

### `TimelineBackend`

```text
TimelineBackend(*args, **kwargs)
```

Protocol with `snapshot`, `begin`, `commit`, `rollback`, `add_track`, `insert_clip`, `move_clip`, `trim_clip`, `set_speed`, `delete_clip`, `set_animation`, `set_note`, `add_marker` and `delete_marker`. `MemoryBackend` implements it.

### `ApplyResult`

```text
ApplyResult(ok: bool, operations: list[Operation], problems: list[Problem], summary: str, notes: list[Problem] = <factory>, dry_run: bool = False) -> None
```

Outcome of `apply_edit`. `ok` is False when problems stopped the apply.

```python runnable
r = apply_edit(MemoryBackend(fps=25), bad, 25)
print(r.ok, r.operations, [p.code for p in r.problems])
```

```text output
False [] ['unknown_field', 'missing_field', 'unknown_track']
```

### `Operation`

```text
Operation(kind: str, target: Any, args: dict = <factory>) -> None
```

One backend call: `kind` is the method name, `args` its keyword arguments.

### `Problem`

```text
Problem(code: str, where: str, message: str, fix: str) -> None
```

One thing wrong with a spec, with a one-sentence fix that names the field to change.

### `SpecError`

```text
SpecError(problems: list[Problem])
```

Raised by functions that need a valid spec (`normalize`) when it is not valid.

### `BackendError`

```text
BackendError(...)
```

Raised by a backend when it refuses an operation (overlap, unknown id, no open transaction). `apply_edit` rolls back and returns it as an `operation_failed` problem.

### `frame_of`

```text
frame_of(position: Any, fps: float, context: dict | None = None, spec: dict | None = None) -> int
```

The timeline frame of one position: a time, a frame number, `"beat:19+0.3s"`, `"marker:drop"` or `"after:intro"` (`context` for beats and markers, `spec` for clip ids). Raises `PositionError` (a `ValueError` whose `problem` has the fix line).

### `position_frames`

```text
position_frames(positions: list, fps: float, context: dict | None = None, spec: dict | None = None) -> tuple[list[int], list[Problem]]
```

Frames of `positions` (times, frame numbers or any position: `"beat:4"`, `"marker:drop"`, `"after:intro"` with `spec` for clip ids), and the problems of those that do not resolve.

### `length_frames`

```text
length_frames(value: Any, fps: float, context: dict | None = None, where: str = length) -> int
```

Frames of a length: a time or a frame count (`spec.parse_time`), or beats (`"1beat"`, `"0.5beats"`), which need `context["bpm"]`: `round(beats * 60 / bpm * fps)`, half up.

### `beat_steps`

```text
beat_steps(anchor: Any, step: Any, count: int, fps: float, context: dict | None = None, spec: dict | None = None, where: str = stagger) -> list[int]
```

Frame offsets from `anchor` of `count` points `step` apart (step 0 is 0).

### `beats_of`

```text
beats_of(value: Any) -> Fraction | None
```

The number of beats in a length such as `"1beat"`, `"0.5beats"` or `"2 beats"`; None for any other value (a time or a frame count).

### `PositionError`

```text
PositionError(problem: Problem)
```

A position or a length that did not resolve; `problem` has the fix line.

## Functions and types in `mcp_kdenlive.edit.remap`

### `ramp`

```text
ramp(segments: list, fps: float, transition: Any = 0.25s, ease: str = sine.inOut) -> dict
```

A `speed` lane from speed segments: `[(speed, duration), ...]` (durations in frames, `"2s"` or a timecode). Each change of speed takes `transition` with `ease`, centred on the boundary (shorter where a segment is too short). Put the result in the clip's `animate`.

```python runnable
from mcp_kdenlive.edit import MemoryBackend, apply_edit
from mcp_kdenlive.edit.remap import ramp
lane = ramp([(1, "1s"), (0.25, "2s"), (2, "1s")], 25, transition="0.3s")
print(lane["keyframes"])
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "run", "source": "C:/media/run.mp4", "track": "V1", "start": 0, "duration": "4s",
                   "in": "1s", "animate": [lane], "pitch": True}]}
r = apply_edit(MemoryBackend(fps=25), spec, 25)
print(r.summary)
for n in r.notes:
    print(n.code, "|", n.message)
```

```text output
[{'at': 0, 'value': 1.0, 'ease': 'none'}, {'at': 21, 'value': 1.0, 'ease': 'none'}, {'at': 29, 'value': 0.25, 'ease': 'sine.inOut'}, {'at': 71, 'value': 0.25, 'ease': 'none'}, {'at': 79, 'value': 2.0, 'ease': 'sine.inOut'}, {'at': 100, 'value': 2.0, 'ease': 'none'}]
Applied 3 operation(s) as one undo step 'apply_edit': 1 add_track, 1 insert_clip, 1 set_remap.
speed_lane_keys | the speed lane became 12 remap keys (a key at every key of the lane; straight lines within 0.25 frame of the exact curve that show the same source frame at every frame)
```

### `compile_remap`

```text
compile_remap(state: dict, duration: int, fps: float, where: str = ) -> CompiledRemap
```

Compile `remap_state` for a clip `duration` frames long to an MLT `time_map`.

```python runnable
from mcp_kdenlive.edit.remap import compile_remap
keys = [{"at": 0, "source": 0.0, "ease": "none"}, {"at": 25, "source": 100.0, "ease": "power2.out"},
        {"at": 50, "source": 110.0, "ease": "none"}]
got = compile_remap({"keys": keys}, 50, 25)
print(got.time_map, got.keys, [round(f, 1) for f in got.source[::10]])
```

```text output
0h=0;25=4;50=4.4 3 [0.0, 78.4, 99.2, 102.0, 106.0, 110.0]
```

### `remap_state`

```text
remap_state(clip: dict) -> dict
```

What the planner compares and `set_remap` takes: `{"keys": [...]}` or `{"speed": track}`, plus `"pitch": True`; empty for a clip without a remap.

```python runnable
from mcp_kdenlive.edit.remap import remap_state
print(remap_state({"remap": [{"at": 0, "source": 0}, {"at": 50, "source": 100}], "pitch": True}))
print(remap_state({"in": 12, "animate": [{"property": "speed", "from": 1, "to": 2, "duration": 25}]}))
print(remap_state({}))
```

```text output
{'keys': [{'at': 0, 'source': 0}, {'at': 50, 'source': 100}], 'pitch': True}
{'speed': {'property': 'speed', 'from': 1, 'to': 2, 'duration': 25}, 'in': 12}
{}
```

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `ambiguous_marker` | positions.py | Give each marker a unique label, then point {where} at one of them. |
| `ambiguous_marker` | positions.py | Rename the duplicate markers in the project, or change {where} to a time. |
| `bad_beat_grid` | positions.py | Set context bpm to a positive number and context beat_offset to a time such as '0.2s'. |
| `bad_content` | validate.py | Set {where}.content to {'w': px, 'h': px, 'anchor': [0.5, 0.5]}, for example from text.content_box. |
| `bad_duration` | validate.py | Set {where}.duration to a positive time such as 25 or '1s'. |
| `bad_ease` | remap.py | Set {kw}.ease to an ease such as 'none', 'power2.inOut' or 'sine.out'. |
| `bad_group` | positions.py | Set clips[{i}].group to a list of clip objects. |
| `bad_in` | validate.py | Set {where}.in to 0 or more. |
| `bad_length` | positions.py | Give {where} as a time such as '0.5s', a frame count, or beats such as '1beat'. |
| `bad_position` | positions.py |  |
| `bad_position` | positions.py | Set {where} to a frame count, a time such as '4s', or a position such as 'after:intro'. |
| `bad_position` | positions.py | Set {where} to a time, or to 'after:<id>', 'with:<id>', 'marker:<label>' or 'beat:<n>' with an optional +/- offset. |
| `bad_position` | positions.py | Write the offset in {where} as a time, for example 'beat:{n}+2f'. |
| `bad_remap` | remap.py | Set {w} to keys such as [{'at': 0, 'source': 0}, {'at': '2s', 'source': '4s'}]. |
| `bad_speed` | remap.py | Set the speed values in {where} to 0 (hold), {SPEED_MIN} to {SPEED_MAX}, or -{SPEED_MAX} to -{SPEED_MIN} (backwards). |
| `bad_speed` | validate.py | Set {where}.speed to a number such as 1.0 (negative plays in reverse). |
| `bad_streams` | validate.py | Set {where}.streams to 'both', 'video' (picture only) or 'audio' (sound only). |
| `bad_time` | positions.py | Set clips[{i}].stagger to a time such as '0.08s' or 2. |
| `bad_time` | remap.py | Set {kw}.at to a time such as 12 or '0.5s'. |
| `bad_time` | remap.py | Set {kw}.source to a time in the source such as 50 or '2s'. |
| `bad_time` | validate.py | Set {where}.{name} to frames like 12 or seconds like '0.5s'. |
| `bad_track_kind` | validate.py | Set {where}.kind to 'video' or 'audio'. |
| `bad_type` | remap.py | Set {kw} to {'at': ..., 'source': ...}. |
| `bad_type` | remap.py | Set {where}.pitch to true (keep the pitch) or false. |
| `bad_type` | validate.py | Pass a dict with version, tracks, clips and markers. |
| `bad_type` | validate.py | Set clips[{i}] to an object with id, source, track, start and duration. |
| `bad_type` | validate.py | Set spec.frame_size to [width, height] in pixels, such as [1920, 1080]. |
| `bad_type` | validate.py | Set spec.{name} to a list. |
| `bad_type` | validate.py | Set {base} to an object with id, source, track and duration. |
| `bad_type` | validate.py | Set {where} to an object with 'at' and 'label'. |
| `bad_type` | validate.py | Set {where} to an object with 'id' and 'kind'. |
| `bad_type` | validate.py | Set {where}.animate to a list such as [{'property': 'opacity', 'from': 0, 'to': 1, 'duration': '0.5s'}]. |
| `bad_type` | validate.py | Set {where}.id to a name such as 'intro'. |
| `bad_type` | validate.py | Set {where}.label to a text label. |
| `bad_type` | validate.py | Set {where}.source to the media file path. |
| `bad_type` | validate.py | Set {where}.track to one track id as a string, one of {', '.join(tracks) or '(none)'}. |
| `bad_value` | validate.py | Set {where}.focus to [x, y] with x and y from 0 to 1 (0.5, 0.5 is the centre of the source). |
| `cycle` | positions.py | Change the start or at of {cycle[0]} to a position that does not depend on {cycle[-2]}. |
| `duplicate_id` | validate.py | Change {where}.id to a unique name. |
| `duplicate_marker_frame` | validate.py | Move {where}.at to another frame or merge the two labels. |
| `duplicate_property` | validate.py | Merge the '{prop}' tracks of {where}.animate into one keyframes list. |
| `empty_track` | plan.py | Remove track '{t['id']}' from tracks, or put the clip meant for it there (kinetic_text: kt.tracks_needed says how many tracks it uses). |
| `end_and_duration` | validate.py | Keep {where}.duration or {where}.end (a position, end exclusive), not both. |
| `end_before_start` | positions.py | Set {fc.where}.end to a position after its start. |
| `fps_mismatch` | validate.py | Set spec.fps to {fps} or remove it; times are counted in project frames. |
| `frame_size_mismatch` | validate.py | Set spec.frame_size to {list(frame_size)} or remove it. |
| `id_taken_by_manual_clip` | plan.py | Change the id of clip '{c['id']}' to a unique name. |
| `in_past_source` | validate.py | Shorten {w} to at most {room} frames{or_in}. |
| `keyframe_order` | remap.py | Sort {w} by 'at' and give each key a different time. |
| `keyframe_outside` | remap.py | Set {kw}.at between 0 and the clip's duration. |
| `marker_frame_taken` | plan.py | Change the at of marker '{m['label']}' to another frame. |
| `marker_outside` | validate.py | Set {where}.at to a frame between 0 and {seq_end}. |
| `missing_field` | positions.py | Add clips[{i}].start with a position such as 0 or 'after:prev'. |
| `missing_field` | remap.py | Add {kw}.{name}. |
| `missing_field` | validate.py | Add {where}.{name}. |
| `missing_field` | validate.py | Set {where}.id to a name such as 'V1'. |
| `negative_start` | validate.py | Set {where}.start to a position at frame 0 or later. |
| `no_beat_grid` | positions.py | Pass context={'bpm': ..., 'beat_offset': ...} (spec_context gives it) or give {where} as a time such as '0.5s'. |
| `no_beat_grid` | positions.py | Pass context={'bpm': ..., 'beat_offset': ...} or change {where} to a time. |
| `no_prev` | positions.py | Change {where} to an absolute time such as 0. |
| `not_normalizable` | spec.py | Run validate on the spec and fix the fields it reports. |
| `operation_failed` | plan.py | Check {op.target} against describe(backend) (track, free space, source file), change the spec or the timeline, then apply again. / Undo the partial apply in Kdenlive (Edit > Undo), check describe(backend), then apply again. |
| `overlap` | validate.py | Set the start of '{b['id']}' to 'after:{a['id']}' or move it to another track. |
| `overlaps_manual_clip` | plan.py | Change the start or track of clip '{mine['id']}' so it clears frames {first}-{last}. |
| `pitch_without_remap` | remap.py | Remove {where}.pitch, or add {where}.remap or a 'speed' track to animate. |
| `prev_in_marker` | positions.py | Change {where} to 'with:<clip id>' or 'after:<clip id>'. |
| `remap_backwards` | remap.py | Use an ease that does not overshoot, such as 'power2.out', for frames {a['at']}-{b['at']}, or accept the moment backwards. |
| `remap_before_source` | remap.py | Set {kw}.source to 0 or later. |
| `remap_before_source` | remap.py | Start the lane later in the source (a larger {w}.in) or play backwards for less time. |
| `remap_in` | remap.py | Remove {where}.in and add its time to every 'source' in {w}. |
| `remap_mix_head` | remap.py | Remove {w}.mix, or put the remap on a clip after the cut that has no mix. |
| `remap_mix_tail` | remap.py | Add a remap key at the end of '{a['id']}' that keeps it moving, or accept the hold. |
| `remap_panel_ease` | remap.py | Nothing to do unless the map will be edited by hand in Kdenlive; then use two keys with '.in' and '.out' eases. |
| `remap_past_source` | remap.py | End the map at source frame {length - 1} or earlier: lower the speed, shorten '{c['id']}', or move the last 'source' back. |
| `remap_still` | remap.py | Remove the remap from {where}, or use a video source. |
| `remap_twice` | remap.py | Keep {where}.remap or the 'speed' track in {where}.animate, not both. |
| `remap_with_speed` | remap.py | Remove {where}.speed: the remap sets the speed (a lane value of {speed} everywhere is the same). |
| `speed_lane_keys` | remap.py | Nothing to do; give raw remap keys instead to keep the map as a few editable keys. |
| `start_in_group` | positions.py | Remove {where}.start; set clips[{i}].start and clips[{i}].stagger instead. |
| `streams_track_mismatch` | validate.py | Put '{clip.get('id')}' on {other} track, or set {where}.streams to 'both'. |
| `track_kind_conflict` | plan.py | Set the kind of track '{t['id']}' to '{cur_tracks[t['id']]}' or use a new track id. |
| `track_order_conflict` | plan.py | Reorder the spec's video tracks to match the timeline (bottom first); apply does not reorder tracks (audio tracks may be listed in any order). |
| `unknown_field` | remap.py | Remove {kw}.{extra[0]}; a remap key has {', '.join(REMAP_FIELDS)}. |
| `unknown_field` | validate.py | Remove {where}.{key}; valid fields are {allowed}. |
| `unknown_field` | validate.py | Rename {where}.{key} to '{nearest valid name}'. |
| `unknown_field` | validate.py | {fix} |
| `unknown_id` | positions.py | Change the id in {where} to an existing clip id ({', '.join(sorted(self.clips)) or 'none defined'}). |
| `unknown_marker` | positions.py | Change the label in {where} to an existing marker label, or add that marker. |
| `unknown_track` | validate.py | Set {where}.track to one of {', '.join(tracks) or '(none)'}, or add it to tracks. |
| `unsupported_version` | validate.py | Set spec.version to {SPEC_VERSION}. |
| `wrong_track_kind` | validate.py | Set {where}.track to a video track. |
| `wrong_track_kind` | validate.py | Set {where}.track to an audio track. |
