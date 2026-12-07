# Reference: kinetic text and motion recipes (`text.kinetic`, `edit.recipes`)

Text that enters word by word or letter by letter, and the entrances, exits and transitions
that move clips. All of it compiles to clips, `animate` tracks and clip effects of the edit
spec, so `apply_edit`, `describe` and the checks treat it like any other clip.

`split_layout` places each piece where one title with the whole text would draw it (the same
wrapping as `wrap`; x from the advance of the text before the piece, so kerning stays).
Measured with melt on 2026-12-07: a Kdenlive title item at `x, y` draws with the pen at `x` and
the line top at `y`, as PIL measures it; `tests/test_kinetic.py` renders every Polish letter of
a line inside its piece.

`kinetic_text` has two modes. `mode="ass"` (the default for `by="letter"` and for more than 4
pieces) writes ONE `.ass` subtitle file: no video tracks, one subtitle layer in Kdenlive that a
person edits in its subtitle editor. `mode="titles"` writes title clips and keeps every ease
exact (below).

ASS mode (`text.kinetic_ass`), measured with melt on 2026-12-07:

- Each piece is `Dialogue` events with `\an5\pos` at the centre of its `split_layout` box; the
  style's `Fontsize` is the em size times the font's OS/2 `(winAscent + winDescent) / unitsPerEm`
  (Arial: 1.117), which is how libass sizes fonts. The landed line then sits within 2 px of the
  title layout (`tests/test_kinetic.py` compares the two renders by pixel).
- Tags: opacity `\alpha`, blur `\blur` (`\blur k` matches a gaussian of sigma k), scale
  `\fscx\fscy` (about the piece centre), `tint` `\c`, `x`/`y`/`offset` `\move`.
- Eases: `\t(t1, t2, accel, ...)` moves with progress `u ** accel`. `power1.in` is accel 2,
  `power2.in` 3, `power3.in` 4, `power4.in` 5, exactly. Other eases are cut into chained `\t`,
  each with its best accel, until each is within 2 % of the change: `power2.out` takes 3,
  `power4.out` 4, `back.out` 4 (the overshoot is its own `\t`).
- `\move` has no ease. By default each slide of a piece is ONE event with one straight `\move`
  over the slide's frames (constant speed; `kt.notes` has `ass_linear_move`): three words with
  `slide_in` are 3 events a person can read in the subtitle editor. `exact=True` cuts the eased
  move into straight pieces within 0.5 px of the path (a 0.45 s `slide_in` is about one event a
  frame while it moves).
- A recipe with a property or effect ASS cannot draw raises `AssError` (`ass_unsupported`)
  naming `mode="titles"`.
- `start`: events have absolute times, so `start` is a time or a frame, or any edit-spec position
  (`"beat:8"`, `"marker:drop+0.5s"`, `"after:intro"`) when you pass `context=` (bpm, markers) and,
  for clip ids, `spec=`. A position that does not resolve raises `ValueError` with the fix.
- Output: `kt.ass_path` and `kt.events` (`start_frame`, `end_frame`, `text` with the tags).
  Kdenlive: `client.import_subtitle(kt.ass_path, 0, "UTF-8")`. melt: put
  `subtitle_filter(kt.ass_path)` (`mcp_kdenlive.preview`) into an MLT XML file; never on melt's
  command line, where a non-ASCII path draws nothing. Never escape the path (`F\:/...` draws
  nothing and melt still exits 0).
  `check_holds` does not read ASS events.

Title mode: `kinetic_text` writes full-frame title files and returns clips: one clip for each group of
pieces while it enters or leaves, and one clip with all pieces that stand still, changing as
pieces land. So it needs 1 track plus the most pieces moving at the same time:
`tracks_needed`. Three words with `blur_in` (5 frames, 2 frames apart) need 4 tracks; a
12-letter name with `scale_settle` (13 frames, 1 frame apart) needs 13. Use a longer stagger or
a shorter entrance to need fewer. Too few `tracks` raises `ValueError` with the count.

Recipes are data (`mcp_kdenlive/edit/library/recipes/*.json`). Their numbers follow measured
films: entrances 0.13 to 0.6 s, exits 40 to 50 % shorter, words 60 to 120 ms apart, letters a
frame apart. Within a recipe, opacity uses the ease of the move, so the transform compiles to
native MLT keys (`pop` is baked: its `back.out` stays off opacity).

| Recipe | Kind | Duration | Stagger word / letter / line | What it does |
|---|---|---|---|---|
| `blur_in` | entrance | 0.2s | 0.067s / 1 / 0.1s | Blur 6 px to sharp with a fade in, no movement; per word or the whole line. |
| `fade_up` | entrance | 0.4s | 0.08s / 1 / 0.12s | Fade in while rising 24 px; use it sparingly, it is the default look of generated films. |
| `grey_to_ink` | entrance | 0.3s | 0.085s / 1 / 0.12s | Each piece starts light grey and turns to its own colour, no movement. |
| `scale_settle` | entrance | 0.5s | 0.1s / 1 / 0.15s | Fade in from 112 % and settle on a long tail. |
| `slide_in` | entrance | 0.45s | 0.08s / 1 / 0.12s | Slide in from one side (direction: left, right, up or down: where it comes from) with a fade. |
| `pop` | entrance | 0.35s | 0.08s / 1 / 0.12s | Grow from 60 % with a small overshoot; playful, keep it off serious titles. |
| `blur_out` | exit | 0.12s | 0.05s / 1 / 0.08s | Blur to 8 px while fading out. |
| `fade_out` | exit | 0.25s | 0.05s / 1 / 0.08s | Fade out. |
| `drop` | exit | 0.22s | 0.05s / 1 / 0.08s | Fall 40 px while fading out, accelerating. |
| `dip_cut` | transition |  |  | The outgoing shot darkens about 40 % for its last 3 frames, then a hard cut. |
| `blur_swap` | transition |  |  | Out: fade and blur to 8 px; in: blur 8 px to sharp. For pieces on one stage. |
| `whip` | transition | 0.2s |  | Both shots smear sideways; the cut sits at the fastest frame. distance is a fraction of the frame width. |
| `colour_flood` | transition | 0.4s |  | A colour fills the ground behind the hero clip. |
| `punch_in` | transition | 0 |  | A cut to a tighter framing of the same shot, held on a point. |
| `ken_burns` | transition |  |  | A slow move from one box of the picture to another. |

- `add_entrance` and `add_exit` merge into the clip: one `animate` track per property and one
  effect per name (id = the effect name), keyframes joined in time. Two recipes that change the
  same property over the same frames raise `RecipeError` (`recipes_overlap`).
- `scale` on a full-frame title grows around the frame centre; `pivot` (the piece centre) adds
  `x` and `y` tracks with the same keys, so the piece grows in place (`kinetic_text` does this).
- `slide_in(direction=...)`: where the piece comes from: `left`, `right`, `up`, `down`.
- `grey_to_ink` tints the piece to one grey (`tint`, both ends mapped to `grey`) and lets go,
  so it works for any ink colour.
- Transitions: `dip_cut` (the last 3 frames of the outgoing clip 40 % darker, a step), `blur_swap`,
  `whip` (both sides move and blur along the move, `blur` `direction` horizontal or vertical,
  the cut at the fastest frame), `colour_flood` (a PNG of one colour fading in under the hero),
  `punch_in` (a cut or quick push closer, held on a point) and `ken_burns` (from one box of the
  picture to another; each box fills the frame).
- Exits default to 55 % of the entrance (`exit_length` to change it); the last frame of an exit
  shows its end (gone).
- `hold_time(text)` is 0.5 s plus 0.3 s a word, the last title at least 2 s (pass `last=True`
  to `kinetic_text` for the film's last line). `check_holds` reads
  title files and reports `short_hold` for a title fully visible for less; `kinetic_text`
  marks its moving and partial titles so only the full one is checked.

## Functions and types in `mcp_kdenlive.text`

### `split_layout`

```text
split_layout(text: str, family: str, size_px: float, box: tuple[float, float, float, float], by: str = word, weight: int = 400, letter_spacing: float = 0.0, align: str = center, valign: str = center) -> Layout
```

Pieces of `text` laid out in `box` (x, y, w, h in frame pixels), wrapped as `wrap` does.

```python runnable
from mcp_kdenlive.text import split_layout
layout = split_layout("Zażółć gęślą jaźń", "Arial", 96, (160, 700, 1600, 300), by="word")
for p in layout.pieces:
    print(p.text, p.x, p.y, p.w)
```

```text output
Zażółć 591.84 796.0 282.75
gęślą 901.27 796.0 229.5
jaźń 1157.44 796.0 176.11
```

### `kinetic_text`

```text
kinetic_text(text: str, family: str, size_px: float, box: tuple[float, float, float, float], out_dir: str | Path, fps: float, start: Any = 0, by: str = word, entrance: str = blur_in, exit: str | None = blur_out, stagger: Any = None, exit_stagger: Any = 0, hold: Any = None, tracks: list[str] | None = None, frame_size: tuple[int, int] = (1920, 1080), colour: str = #ffffff, weight: int = 400, align: str = center, prefix: str = kt, last: bool = False, entrance_params: dict | None = None, exit_params: dict | None = None, exit_length: Any = None, mode: str | None = None, context: dict | None = None, spec: dict | None = None, exact: bool = False, letter_spacing: float = 0, entrance_length: Any = None, exit_at: Any = None, land_at: Any = None, colours: dict | list | None = None) -> KineticText
```

Write the titles (or one ASS file) for `text` split `by` word, letter or line.

```python runnable
from mcp_kdenlive.edit import MemoryBackend, apply_edit
from mcp_kdenlive.text import kinetic_text
kt = kinetic_text("Arrive slow, leave clean", "Arial", 96, (160, 700, 1600, 300), "out/kt", 25,
                  start="beat:8", by="word", entrance="blur_in", exit="blur_out", tracks=["V3", "V4", "V5", "V6"])
print(kt.tracks_needed, kt.duration, kt.hold)
for c in kt.clips:
    print(c["id"], c["track"], c["start"], c["duration"])
spec = {"tracks": [{"id": t, "kind": "video"} for t in ("V1", "V2", "V3", "V4", "V5", "V6")], "clips": kt.clips}
print(apply_edit(MemoryBackend(fps=25), spec, 25, {"bpm": 120, "beat_offset": 0}).summary)
# the same idea letter by letter: one .ass file, no tracks
kt = kinetic_text("Zażółć gęślą jaźń", "Arial", 96, (160, 700, 1600, 300), "out/kt_ass", 25, start="2s",
                  by="letter", entrance="pop", exit="blur_out")
print(kt.mode, kt.tracks_needed, len(kt.events), kt.ass_path)
for e in kt.events[:2]:
    print(e["start"], e["end"], e["text"])
```

```text output
4 57 43
kt_in0 V4 beat:8 5
kt_in1 V5 with:kt_in0+2 5
kt_in2 V6 with:kt_in0+4 5
kt_still0 V3 with:kt_in0+5 2
kt_in3 V4 with:kt_in0+6 5
kt_still1 V3 with:kt_in0+7 2
kt_still2 V3 with:kt_in0+9 2
kt_still3 V3 with:kt_in0+11 43
kt_out0 V4 with:kt_in0+54 3
Applied 25 operation(s) as one undo step 'apply_edit': 6 add_track, 9 insert_clip, 5 set_animation, 5 add_effect.
ass 0 15 out\kt_ass\kt.ass
0:00:02.00 0:00:04.52 {\an5\pos(621.16,850)\alpha&HFF&\fscx60\fscy60\blur0\t(0,90,0.84,\alpha&H6C&)\t(0,52,0.87,\fscx82.31\fscy82.31)\t(52,105,0.84,\fscx95.74\fscy95.74)\t(90,180,0.79,\alpha&H20&)\t(105,210,0.51,\fscx104\fscy104)\t(180,360,0.43,\alpha&H00&)\t(210,360,0.99,\fscx100\fscy100)\t(2320,2480,3,\alpha&HFF&)\t(2320,2480,3,\blur8)}Z
0:00:02.04 0:00:04.52 {\an5\pos(677.18,850)\alpha&HFF&\fscx60\fscy60\blur0\t(0,90,0.84,\alpha&H6C&)\t(0,52,0.87,\fscx82.31\fscy82.31)\t(52,105,0.84,\fscx95.74\fscy95.74)\t(90,180,0.79,\alpha&H20&)\t(105,210,0.51,\fscx104\fscy104)\t(180,360,0.43,\alpha&H00&)\t(210,360,0.99,\fscx100\fscy100)\t(2280,2440,3,\alpha&HFF&)\t(2280,2440,3,\blur8)}a
```

### `title_clip`

```text
title_clip(text: str, family: str, size_px: float, out_dir: str | Path, fps: float, clip_id: str = title, track: str = V2, start: Any = 0, duration: Any = 3s, box: tuple[float, float, float, float] | None = None, frame_size: tuple[int, int] = (1920, 1080), colour: str = #ffffff, weight: int = 400, letter_spacing: float = 0, align: str = center, **fields: Any) -> dict
```

One line (or a few wrapped lines) of still text as a title clip, in one call.

```python runnable
from mcp_kdenlive.edit.recipes import add_entrance
from mcp_kdenlive.text import title_clip
clip = title_clip("NIGHT DRIVE", "Arial", 120, "out/titles", 25, clip_id="title", track="V2", start="2s",
                  duration="4s", letter_spacing=6)
clip = add_entrance(clip, "fade_up", 25)
print(clip["source"].endswith("title.kdenlivetitle"), clip["content"], [t["property"] for t in clip["animate"]])
```

```text output
True {'w': 831.2, 'h': 135.0, 'anchor': [0.4992, 0.5]} ['opacity', 'y']
```

### `hold_time`

```text
hold_time(text: str, last: bool = False) -> float
```

Seconds a line must stay fully visible to be read: 0.5 s plus 0.3 s a word; the last line of a film at least 2 s.

### `check_holds`

```text
check_holds(spec: dict, fps: float, texts: dict[str, str] | None = None, last: str | None = None) -> list[Problem]
```

`short_hold` for each title shown fully for less than `hold_time` of its text.

```python runnable
from mcp_kdenlive.edit import normalize
from mcp_kdenlive.text import check_holds, kinetic_text
kt = kinetic_text("Arrive slow, leave clean", "Arial", 96, (160, 700, 1600, 300), "out/kt2", 25, hold="0.5s")
spec = normalize({"tracks": [{"id": t, "kind": "video"} for t in kt.tracks], "clips": kt.clips}, 25)
for p in check_holds(spec, 25):
    print(p.code, "|", p.message, "|", p.fix)
```

```text output
short_hold | 'Arrive slow, leave clean' is fully visible 0.52 s; 4 word(s) need 2.00 s (the last title) | Hold 'kt_still3' 37 frame(s) longer: lengthen the clip or start its exit later.
```

### `pieces_title`

```text
pieces_title(pieces: list[Piece], family: str, size_px: float, frame_size: tuple[int, int], frames: int, colour: str = #ffffff, weight: int = 400, role: str = full, args: dict | None = None, letter_spacing: float = 0, colours: list[str] | None = None) -> str
```

A full-frame `.kdenlivetitle` with each piece as its own left-aligned item at its place.

### `title_text`

```text
title_text(path: str | Path) -> tuple[str, str]
```

The words of a `.kdenlivetitle` (its items, in order) and its `kinetic` role (or "").

### `Piece`

```text
Piece(text: str, x: float, y: float, w: float, h: float, line: int, index: int) -> None
```

One word, letter or line: `x`, `y` is the pen at the line top (title item position).

### `Layout`

```text
Layout(pieces: list[Piece], lines: list[str], line_height: float, problems: list[Problem] = <factory>) -> None
```

### `KineticText`

```text
KineticText(clips: list[dict], files: list[str], tracks: list[str], tracks_needed: int, duration: int, hold: int, layout: Layout, notes: list[Problem] = <factory>, mode: str = titles, ass_path: str = , events: list[dict] = <factory>) -> None
```

Clips (edit-spec form), the title files, the tracks they use and the timing in frames.

## Functions and types in `mcp_kdenlive.text.kinetic_ass`

### `tween_pieces`

```text
tween_pieces(value: Callable[[float], float], t0: float, t1: float, samples: int = 24, tolerance: float = 0.02, depth: int = 6, whole: float | None = None) -> list[tuple[float, float, float, float]]
```

`(t_start, t_end, end_value, accel)` pieces whose `\t` chain follows `value` on [t0, t1].

### `line_pieces`

```text
line_pieces(x: Callable[[int], float], y: Callable[[int], float], f0: int, f1: int, tolerance: float = 0.5) -> list[int]
```

Frames that cut [f0, f1] into straight pieces within `tolerance` pixels of the path.

### `ass_font_size`

```text
ass_font_size(family: str, size_px: float, weight: int = 400) -> float
```

The ASS `Fontsize` that draws `family` at `size_px` em pixels.

### `AssError`

```text
AssError(problem: Problem)
```

Inappropriate argument value (of correct type).

## Functions and types in `mcp_kdenlive.edit.recipes`

### `add_entrance`

```text
add_entrance(clip: dict, name: str, fps: float, frame_size: tuple[int, int] = (1920, 1080), duration: Any = None, delay: Any = 0, pivot: tuple[float, float] | None = None, land_at: Any = None, context: dict | None = None, spec: dict | None = None, **params) -> dict
```

A copy of `clip` that enters with recipe `name`, starting `delay` after the clip start.

```python runnable
from mcp_kdenlive.edit.recipes import add_entrance, add_exit
clip = {"id": "title", "source": "title.kdenlivetitle", "track": "V2", "start": 0, "duration": "3s"}
clip = add_exit(add_entrance(clip, "slide_in", 25, direction="left"), "drop", 25)
print(clip["animate"])
```

```text output
[{'property': 'opacity', 'keyframes': [{'at': 0, 'value': 0.0, 'ease': 'power1.out'}, {'at': 11, 'value': 1.0, 'ease': 'power4.out'}, {'at': 68, 'value': 1.0}, {'at': 74, 'value': 0.0, 'ease': 'power3.in'}]}, {'property': 'x', 'keyframes': [{'at': 0, 'value': -80.0, 'ease': 'power1.out'}, {'at': 11, 'value': -0.0, 'ease': 'power4.out'}]}, {'property': 'y', 'keyframes': [{'at': 68, 'value': 0.0}, {'at': 74, 'value': 40.0, 'ease': 'power3.in'}]}]
```

### `add_exit`

```text
add_exit(clip: dict, name: str, fps: float, frame_size: tuple[int, int] = (1920, 1080), duration: Any = None, end: Any = None, pivot: tuple[float, float] | None = None, context: dict | None = None, spec: dict | None = None, **params) -> dict
```

A copy of `clip` that leaves with recipe `name`, ending at `end` (from the clip start; default the clip end). A clip with `end` in place of `duration` needs `context` and `spec` when its positions name beats, markers or clips (see `clip_frames`).

### `dip_cut`

```text
dip_cut(clip: dict, fps: float, frames: int | None = None, level: float | None = None, context: dict | None = None, spec: dict | None = None) -> dict
```

The outgoing clip darkens (`brightness` `level`, 0.6 = 40 % darker) for its last `frames`.

```python runnable
from mcp_kdenlive.edit.recipes import dip_cut
print(dip_cut({"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 50}, 25)["effects"])
```

```text output
[{'id': 'brightness', 'effect': 'brightness', 'params': {'level': 1.0}, 'animate': [{'property': 'level', 'keyframes': [{'at': 46, 'value': 1.0}, {'at': 47, 'value': 0.6, 'ease': 'steps(1)'}]}]}]
```

### `blur_swap`

```text
blur_swap(out_clip: dict, in_clip: dict, fps: float, out: Any = None, into: Any = None, blur: float | None = None, context: dict | None = None, spec: dict | None = None) -> tuple[dict, dict]
```

Out: fade and blur up over its last `out`; in: blur down to sharp over its first `into`.

### `whip`

```text
whip(out_clip: dict, in_clip: dict, fps: float, frame_size: tuple[int, int] = (1920, 1080), direction: str = left, duration: Any = None, distance: float | None = None, blur: float | None = None, context: dict | None = None, spec: dict | None = None) -> tuple[dict, dict]
```

A smear across a hard cut: the picture moves towards `direction` (left, right, up, down), the outgoing clip accelerating out over the last half of `duration` and the incoming one landing over the first half, each with a blur along the move; the cut is the fastest frame.

```python runnable
from mcp_kdenlive.edit.recipes import whip
a, b = whip({"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 50},
            {"id": "b", "source": "b.mp4", "track": "V1", "start": 50, "duration": 50}, 25, direction="left")
print(a["animate"], a["effects"][0]["params"])
print(b["animate"])
```

```text output
[{'property': 'x', 'keyframes': [{'at': 47, 'value': 0}, {'at': 49, 'value': -672.0, 'ease': 'power3.in'}]}] {'direction': 'horizontal', 'radius': 0}
[{'property': 'x', 'keyframes': [{'at': 0, 'value': 672.0}, {'at': 2, 'value': 0, 'ease': 'power3.out'}]}]
```

### `colour_flood`

```text
colour_flood(colour: str, clip_id: str, track: str, start: Any, duration: Any, out_dir: str | Path, fps: float, frame_size: tuple[int, int] = (1920, 1080), flood: Any = None, ease: str | None = None) -> dict
```

A clip of one colour (a PNG written to `out_dir`) that fades in over `flood`; put it on a track under the hero clip and over the old ground.

### `punch_in`

```text
punch_in(clip: dict, at: Any, fps: float, frame_size: tuple[int, int] = (1920, 1080), scale: float | None = None, focus: tuple[float, float] | None = None, duration: Any = None, ease: str = power3.out) -> dict
```

From `at` (from the clip start) the shot is `scale` times closer, held on `focus` (pixels, default the frame centre). `duration` 0 is a cut; more is a quick push with `ease`.

### `ken_burns`

```text
ken_burns(clip: dict, from_box: tuple[float, float, float, float], to_box: tuple[float, float, float, float], fps: float, frame_size: tuple[int, int] = (1920, 1080), ease: str | None = None, context: dict | None = None, spec: dict | None = None) -> dict
```

A move from `from_box` to `to_box` (x, y, w, h in frame pixels) over the whole clip.

```python runnable
from mcp_kdenlive.edit.recipes import ken_burns
clip = ken_burns({"id": "p", "source": "photo.jpg", "track": "V1", "start": 0, "duration": "4s"},
                 (0, 0, 1920, 1080), (600, 300, 960, 540), 25)
print(clip["animate"])
```

```text output
[{'property': 'scale', 'keyframes': [{'at': 0, 'value': 1.0}, {'at': 99, 'value': 2.0, 'ease': 'power1.inOut'}]}, {'property': 'x', 'keyframes': [{'at': 0, 'value': 0.0}, {'at': 99, 'value': -240.0, 'ease': 'power1.inOut'}]}, {'property': 'y', 'keyframes': [{'at': 0, 'value': 0.0}, {'at': 99, 'value': -60.0, 'ease': 'power1.inOut'}]}]
```

### `merge_tracks`

```text
merge_tracks(clip: dict, tracks: list[dict], fps: float) -> dict
```

A copy of `clip` with `tracks` (keyframe form, frames) joined into its `animate`.

### `merge_effect`

```text
merge_effect(clip: dict, effect: str, param: str, track: dict, params: dict | None, fps: float) -> dict
```

A copy of `clip` whose effect `effect` (id = the effect name) animates `param` along `track`.

### `load_recipes`

```text
load_recipes(folder: str | Path | None = None) -> dict[str, dict]
```

Recipes by id from `folder` (default the built-in `library/recipes`).

### `exit_duration`

```text
exit_duration(entrance_duration: Any, fps: float) -> int
```

Frames of an exit for an entrance: 55 % of it, at least one frame.

### `RecipeError`

```text
RecipeError(problem: Problem)
```

Inappropriate argument value (of correct type).

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `ass_linear_move` | kinetic.py | Pass exact=True for the eased slide (about one event a frame), or mode='titles'. |
| `ass_unsupported` | kinetic_ass.py | Use kinetic_text(..., mode='titles') for this recipe. |
| `bad_length` | kinetic.py | Pass a longer entrance_length, such as '0.3s'. |
| `bad_position` | kinetic.py | Set start to a time, a frame number or an edit-spec position. |
| `bad_value` | kinetic.py | Give a colour such as '#b0001a'. |
| `bad_value` | kinetic.py | Key colours by the index of the piece, 0 for the first word, letter or line. |
| `bad_value` | kinetic_ass.py | Set direction to one of {', '.join(DIRECTIONS)}. |
| `bad_value` | recipes.py | Set direction to one of {', '.join(DIRECTIONS)}. |
| `clip_too_short` | recipes.py | Make clip '{clip['id']}' longer or the exit shorter. |
| `clip_too_short` | recipes.py | Make clip '{clip['id']}' longer than {frames + 1} frames. |
| `end_before_start` | recipes.py | Move the end of {where} after its start, or give it a duration. |
| `exit_at_unresolved` | kinetic.py | Pass context= (bpm, markers) and spec= (clip ids) so both positions resolve, or give both as times. |
| `exit_at_without_exit` | kinetic.py | Remove exit_at, or name an exit recipe such as 'blur_out'. |
| `exit_before_landing` | kinetic.py | Move exit_at later, or use a shorter entrance_length or stagger. |
| `hold_and_exit_at` | kinetic.py | Pass exit_at (where the exit starts) or hold (how long after the last landing), not both. |
| `land_at_unresolved` | kinetic.py | Pass context= (bpm, markers) and spec= (clip ids), or give land_at as a time. |
| `land_at_unresolved` | recipes.py | Pass context= (bpm, markers) and spec= (the edit spec, for clip ids), or give land_at and the clip start as times. |
| `land_before_clip` | recipes.py | Move land_at later, start the clip earlier, or use a shorter duration. |
| `land_before_entrance` | kinetic.py | Move land_at later or use a shorter entrance_length. |
| `length_unresolved` | recipes.py | Pass context= (bpm, markers) and spec= (the edit spec, for clip ids) so the start and end resolve, or give {where} a duration. |
| `no_length` | recipes.py | Give {where} a duration or an end. |
| `param_clash` | recipes.py | Remove {key} from the params and pass {arg}=... instead. |
| `recipes_overlap` | recipes.py | Leave a frame between the two recipes, or make them meet at the same value. |
| `recipes_overlap` | recipes.py | Shorten one recipe or move it so they do not overlap. |
| `recipes_overlap` | recipes.py | Use recipes that agree on it, or one of them. |
| `short_hold` | kinetic.py | Hold '{c['id']}' {short} frame(s) longer: lengthen the clip or start its exit later. |
| `start_and_land_at` | kinetic.py | Pass land_at (where the first entrance ends) or start (where it begins), not both. |
| `unknown_param` | recipes.py | Remove {key}; {name} takes {takes}. |
| `unknown_recipe` | recipes.py | Use one of {names}. |
