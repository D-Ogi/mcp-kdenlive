# Reference: other frame sizes (`mcp_kdenlive.variants`, `mcp_kdenlive.checks.phone`)

`reframe(spec, target=(1080, 1920))` makes the spec for another frame size from the same edit; it returns
`Reframed`: the new `spec`, `notes` (each with a fix line) for what could not be kept, and the `files` it
wrote to `out_dir`. The input spec and its files do not change. Positions and timing stay as written.
The input spec is validated first: with problems (an unknown field, a bad value) nothing is reframed,
`Reframed.ok` is false and `problems` lists them, each with a fix line.
`phone_sheet({name: spec, ...}, fps, out_dir)` shows how the text reads on a phone, every variant in one call.

## Rules of reframe

| Clip | What happens | Note when |
|---|---|---|
| Footage (video, picture) | Scaled to cover the frame. The point `focus` (`[x, y]` fractions of the source: the clip's `"focus"` field or `focus={id: [x, y]}`, default the centre) stays as near the frame centre as the cover allows. `x`, `y`, `scale` tracks are kept: `scale' = cover * scale`, `x' = k * x` (eases stay). | an edge shows on some frame (`edge_shows`), the focus is off centre while `scale` moves (`focus_with_zoom`), rotation (`rotation_kept`), the source size is unknown |
| Picture in picture (`scale` below 1 throughout) | Keeps its width and its centre as fractions of the frame. | it leaves the frame (`pip_does_not_fit`) or title-safe |
| Title (`.kdenlivetitle`) | A new title file: each text item keeps its size relative to the shorter side, is wrapped into the title-safe width, fitted with `fit_size` (never larger), and keeps its centre as a fraction, inside title-safe. `x`/`y` motion is scaled by the shorter-side ratio; `content` is measured again. | the size falls under `min_text_px` (`text_too_small`) |
| Kinetic text (written by `kinetic_text`, which records its arguments in the title files) | Written again by `kinetic_text` for the new size, with a box of the same centre (title-safe width at most) and the size kept, or fitted so the longest word fits. When the new layout needs more tracks (more lines move at once), they are added above the group's tracks. | as for titles; tracks were added (`tracks_added`, naming them); it cannot be laid out (`kinetic_not_reframed`: the clips stay) |
| Kinetic subtitles (`kinetic_text(mode="ass")`, which records its arguments in a `; kinetic-args:` line) | Not in a spec: pass the `.ass` files as `subtitles=[...]`, or call `reframe_ass(path, target, out_dir)`. A new `.ass` for the new size goes to `files`, at the same start frame. | as for kinetic text; a file without the line (`not_kinetic_ass`) |
| Vector clip (`.json`) | The producer fits the scene into the frame; `content` is measured again. | it draws at under 75 % of its old size (`vector_smaller`) |
| Generator (`shaders.generator_clip`) | Its `color:#000000` source fills any frame: unchanged. A base PNG of a spec written before gets the new size. | - |
| Effects with pixel values (crop, mask, blur) | Kept as they are. | always (`pixel_effect_kept`) |

`min_text_px` defaults to 14 px at a 360 px wide phone preview, scaled to the new width (42 px at 1080).
Component mounts are not reframed: expand them first.

## Phone sheet

For each spec, the preview renders the middle of each title's fully visible stretch at 360 px wide and
labels each tile with the title and its text height there: font pixel size times the preview scale times
the clip's scale on that frame. Text under 14 px (`variants.MIN_PHONE_PX`) is red and listed as
`text_too_small_on_phone`. `PhoneSheet` has `paths` (one PNG per name), `problems`, `text_px`
(name, clip id: pixels) and `summary`.

## Functions and types in `mcp_kdenlive.variants`

### `reframe`

```text
reframe(spec: dict, target: tuple[int, int] = (1080, 1920), focus: dict[str, list[float]] | None = None, fps: float | None = None, out_dir: str | Path | None = None, context: dict | None = None, min_text_px: float | None = None, subtitles: list[str] | None = None) -> Reframed
```

The spec for `target` (width, height); see the module docstring for the rules. `subtitles`: kinetic `.ass` files (not part of a spec) to lay out again too (`reframe_ass`).

### `reframe_ass`

```text
reframe_ass(path: str | Path, target: tuple[int, int] = (1080, 1920), out_dir: str | Path | None = None, min_text_px: float | None = None) -> Reframed
```

A kinetic `.ass` file (`kinetic_text(mode="ass")`, which records its arguments in it) laid out again for `target`: the new file is in `files`; `spec` is empty (an ASS file is not in a spec).

### `Reframed`

```text
Reframed(spec: dict, notes: list[Problem] = <factory>, files: list[str] = <factory>, problems: list[Problem] = <factory>) -> None
```

The new spec, notes (each with a fix line) for what could not be kept, and the files written. `problems` are the input spec's validation problems: then nothing was reframed (`ok` False).

### `source_size`

```text
source_size(source: str) -> tuple[int, int] | None
```

Width and height of a picture or video file (PIL, else ffprobe); None when unknown.

### `MIN_PHONE_PX`

Constant: `int`.

### `PHONE_WIDTH`

Constant: `int`.

## Functions and types in `mcp_kdenlive.checks.phone`

### `phone_sheet`

```text
phone_sheet(specs: dict | dict[str, dict], fps: float, out_dir: str | Path, context: dict | None = None, width: int = 360, min_px: float | None = None, columns: int = 4, melt: Any = None) -> PhoneSheet
```

### `PhoneSheet`

```text
PhoneSheet(paths: dict[str, str], problems: list[Problem] = <factory>, text_px: dict[str, dict[str, float]] = <factory>, summary: str = ) -> None
```

One PNG per variant, the problems (`where` names the variant) and a one-line summary.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `components_not_reframed` | variants.py | Expand the components (edit.components.expand) and reframe the result. |
| `edge_shows` | variants.py | Raise the scale of {where} on those frames or bring its x/y motion closer to the centre. |
| `focus_with_zoom` | variants.py | Check {where} in the preview; add x/y keys that follow the focus, or set focus to the point the zoom ends on. |
| `kinetic_not_reframed` | variants.py | Write {where} again with text.kinetic_text for the new frame size (a smaller size_px or a longer stagger), then reframe again. |
| `kinetic_not_reframed` | variants.py | Write {where} again with text.kinetic_text for the new frame size, then reframe again. |
| `not_kinetic_ass` | variants.py | Write it again with text.kinetic_text(..., mode='ass') and reframe the new file. |
| `pip_does_not_fit` | variants.py | Lower the scale of {where} or move it inside the frame. |
| `pip_outside_title_safe` | variants.py | Lower the scale of {where} or move it towards the centre if its edge matters. |
| `pixel_effect_kept` | variants.py | Check {', '.join(pixel)} on clip '{clip['id']}' in the preview and set new values. |
| `rotation_kept` | variants.py | Raise the scale of {where} until no corner shows in the preview. |
| `source_size_unknown` | variants.py | Make {clip['source']} readable and reframe again. |
| `source_size_unknown` | variants.py | Make {src} readable and reframe again. |
| `text_too_small` | variants.py | Shorten the text of {where} or split it over two titles. |
| `text_too_small` | variants.py | Shorten the text of {where} or split it. |
| `text_too_small_on_phone` | phone.py | Make the text of '{c['id']}' at least {min_px / scale / clip_scale} px in the {size[0]} x {size[1]} frame, or shorten it so it can be larger. |
| `tracks_added` | variants.py | Nothing to do; rename the added tracks in the spec if you want other ids. |
| `vector_not_rebuilt` | variants.py | Build it again with the builder for the new frame size and put the clip in by hand. |
| `vector_rebuilt` | variants.py | Check clip '{clip['id']}' against the text near it in the preview. |
| `vector_smaller` | variants.py | Write the scene again for the new frame size (vector_clip with frame_size) if its details get too small. |
