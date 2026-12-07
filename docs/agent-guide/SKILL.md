---
name: kdenlive-toolset
description: Load this before you plan, write or check a video edit for Kdenlive with the mcp_kdenlive Python toolset (edit spec, animate, beat grid, Shadertoy shaders, render checks, text fitting).
---

# Kdenlive toolset: guide for agents

## 1. What this is

Kdenlive is the source of truth for time: the timeline in Kdenlive is the film, and nothing renders HTML or 3D.
You describe the whole edit as data, an edit spec, and `apply_edit` makes the timeline match it as one unit that `undo_last_apply` undoes.
Motion, beats, shaders and titles are numbers that compile to Kdenlive's own keyframes, markers and effects.
You cannot watch the result, so checks measure it for you, and every failure comes with a fix line.

## 2. You know X, here you do Y

| You know | Here you write |
|---|---|
| Timed clip (`data-start`, `data-duration`) | A clip in `clips`: `{"id", "source", "track", "start", "duration"}`. Times are frames, `"4s"` or timecode. Instead of `duration`, `"end"` takes any position (`"end": "beat:22"`, end exclusive). Example: [01_timed_clip.py](examples/01_timed_clip.py). |
| Track and lane, `z-index` | `tracks` in order, bottom layer first: index 0 is drawn below index 1. Example: [02_track_order.py](examples/02_track_order.py). |
| Relative start (`intro + 0.5`) | `"start": "after:intro+0.5s"`, `"with:intro"`, `"after:prev"` or `"marker:drop"`. Example: [05_relative_start.py](examples/05_relative_start.py). |
| `<video>`, `<img>`, `<audio>`, `data-media-start`, `playbackRate` | A clip whose `source` is the file. `"in"` is the first source frame it plays, `"speed": 2` plays it twice as fast. A video with sound on a video track gets its sound part on the mirror audio track (`<id>.audio` in `describe`). Examples: [07_media_files.py](examples/07_media_files.py), [06_source_trim.py](examples/06_source_trim.py), [08_constant_speed.py](examples/08_constant_speed.py), [12_picture_and_sound.py](examples/12_picture_and_sound.py). |
| GSAP tween and ease | `animate` on the clip: `{"property": "y", "from": 80, "to": 0, "duration": "0.4s", "ease": "power2.out"}`. 30 eases are native MLT types. Example: [15_tween_with_ease.py](examples/15_tween_with_ease.py). |
| Stagger | A group: `{"group": [clip, ...], "start": "with:bg+1s", "stagger": "0.4s"}`. Example: [18_stagger.py](examples/18_stagger.py). |
| Spring | `"ease": "spring(0.5,2)"` (damping ratio, frequency in Hz). It is baked to one key per frame. Example: [19_spring.py](examples/19_spring.py). |
| Variables, components | A mount in `clips`: `{"component": "lower_third", "id": "lt1", "start": "beat:8", "tracks": {"bar": "V2", "text": "V3"}, "values": {"text_source": "name.kdenlivetitle"}}`. Inside a component, `{"var": "x"}` or `"${x}"`. Examples: [03_component_mount.py](examples/03_component_mount.py), [04_typed_variables.py](examples/04_typed_variables.py), [28_lower_third_card.py](examples/28_lower_third_card.py). |
| Beat grid | `tm = audio_analysis.tempo_map("song.wav")`, then `spec_context("song.wav", fps, tempo_map=tm)` gives the context (octave rule, bars, local corrections); then `"start": "beat:16"`. Check `tm.windows` for "grid not reliable here". `edit.frame_of("beat:19+0.3s", fps, context)` gives the frame of any position; lengths in recipes and kinetic text take beats (`"1beat"`). Examples: [21_beat_grid.py](examples/21_beat_grid.py), [46_beat_detection.py](examples/46_beat_detection.py). |
| Fragment shader with `iTime` | `shaders.convert_shadertoy(code, "name")` gives a hook file and an effect descriptor for the `placebo.shader` filter. The filter drives `iTime` itself. |
| CSS gradient or canvas background | `shaders.generator_clip("gradient_drift", "bg", "V1", 0, "12s", {"color_a": "#102040"})`: a clip a shader draws; also `soft_noise` and `dots_grid`. Each loops after `period` seconds. Example: [37_shader_background.py](examples/37_shader_background.py). |
| Grain and vignette | `shaders.generator_clip("film_grain", ...)` or `"vignette"` (or `"light_sweep"`) on a track above the picture: overlays with their own alpha. Example: [38_grain_and_sheen.py](examples/38_grain_and_sheen.py). |
| Shader transition | Not available (plan L3): cut, or use Kdenlive's built-in transitions in the UI. |
| SVG shapes, `<rect>`, `<path>`, icons | A vector scene: `{"size", "fps", "duration", "layers": [{"type": "rect", "x", "y", "w", "h", "fill", "animate": [...]}]}`; `vector.vector_clip(scene, "id", "V3", start, out_dir)` writes the Lottie file and returns the clip. `vector.from_svg(svg)` reads static SVG. Example: [42_vector_shapes.py](examples/42_vector_shapes.py). |
| Line drawing (`stroke-dashoffset`) | `vector.line_draw(d, duration, ease)`: a trim-path reveal along SVG path data; `arrow(start, end)`, `underline(width)`, `box_reveal(w, h)` for the usual pieces. Example: [42_vector_shapes.py](examples/42_vector_shapes.py). |
| Chart, progress ring | `vector.bar_chart(values, labels)` (bars grow in a stagger; `label_boxes` for title clips), `vector.progress_ring(value)`. Text inside vector files is not drawn: use titles. Example: [39_chart.py](examples/39_chart.py). |
| CSS `filter` (`blur()`, `brightness()`, `saturate()`, `grayscale()`, `sepia()`) | `effects` on the clip, in order: `[{"id": "soft", "effect": "blur", "params": {"radius": 6}, "animate": [{"property": "radius", "from": 12, "to": 6, "duration": "0.3s"}]}]`. Names: `blur`, `brightness`, `saturation`, `tint`; `"raw": true` passes any MLT or Kdenlive id. Example: [13_effects_on_footage.py](examples/13_effects_on_footage.py). |
| `clip-path` (`inset()`, `circle()`, `ellipse()`), mask reveal, iris | `effects`: `crop` (sides in px) or `mask` (`rect` with corner `radius`, `circle` with `cx`, `cy`, `r`, or `ellipse` with `cx`, `cy`, `rx`, `ry`, `rotation`; both take `feather`); animate any of them. Iris from a click: a circle mask on the incoming clip, `r` from 0 to the farthest corner. Example: [17_mask_reveal.py](examples/17_mask_reveal.py). |
| Know the footage | `sources.index(paths, fps)` or MCP `index_sources`: per file the streams, the length in frames, the shots (cuts found by decoding) and one contact sheet with each shot's first frame and timecode, cached per file. `"in": "shot:3"` starts a clip on the first frame of shot 3 (shots count from 0). Reference: `reference/sources.md`. |
| Watch before Kdenlive | `preview.spec_sheet(spec, out_dir, fps, context)` or MCP `preview_edit`: the spec through melt as a half-size video plus contact and cut sheets, missing sources as labelled cards; the contact sheet also shows where each entrance lands, and `at=["beat:4", "beat:5"]` (`frames=[...]`) shows exactly those moments; `preview_frame` for one frame. An estimate: `compare_with_render(spec, kdenlive_render)` measures how close. Example: [48_contact_sheet.py](examples/48_contact_sheet.py). |
| Fade from or to black or transparent | `effects`: `fade_in` / `fade_out` with `duration` and `from` / `to` `"black"` or `"transparent"`. |
| Speed ramp, freeze, reverse (`timeScale`, time remapping) | On the clip: `"remap": [{"at": 0, "source": 0}, {"at": "2s", "source": "6s", "ease": "power2.out"}]` (timeline time to source time), or an `animate` track on `"speed"` (0 holds, below 0 plays backwards); `edit.remap.ramp([(1, "1s"), (0.25, "2s")], fps)` makes one from segments. `"pitch": true` keeps the sound's pitch. Example: [09_speed_change.py](examples/09_speed_change.py). |
| `volume`, audio fades, ducking | On the clip: `"volume": -6` (dB), `"fade_in": "0.5s"`, `"fade_out": "1s"`; an envelope is `animate` on `volume` in dB. `sound.duck(voice_clips, fps, music_start)` gives the music's volume track. The dry run warns `mix_clipping` when it knows the source peaks. Examples: [10_volume_and_fades.py](examples/10_volume_and_fades.py), [11_volume_envelope.py](examples/11_volume_envelope.py). |
| Loudness target | `audio_analysis.check_levels("song.wav", target_lufs=-14)` measures LUFS and true peak; its fix line gives the gain in dB for `volume`. Example: [45_levels.py](examples/45_levels.py). |
| Crossfade, wipe between two shots | Butt the shots on one track (`"start": "after:a"`) and give the later one `"mix": {"duration": "0.5s", "type": "dissolve"}` (or a luma wipe such as `linear_x`, `clock`). It needs source frames beyond the cut: the dry run reports `mix_handle` with the largest mix that fits. Example: [33_mix_and_whip.py](examples/33_mix_and_whip.py). |
| One line of text as a title | `text.title_clip("NIGHT DRIVE", "Arial", 120, out_dir, fps, clip_id="title", track="V2", start="beat:4", duration="3s", letter_spacing=6)`: writes the title file, centred in title-safe, and returns the clip with its `content` box. Add an entrance with `add_entrance`. |
| Kinetic typography (`SplitText`, per word or letter, stagger) | `text.kinetic_text(text, font, size, box, out_dir, fps, start, by="word", entrance="blur_in", exit="blur_out", tracks=[...])` by default writes one animated `.ass` subtitle file for letters or more than 4 pieces (`mode="ass"`: import `kt.ass_path` as subtitles, no tracks), else title clips (`mode="titles"`: add `kt.clips` and `kt.tracks_needed` video tracks; every ease exact). `entrance_length="0.6s"` and `exit_length` set the lengths, `exit_at="beat:18"` places the exit and `land_at="beat:5"` makes the first entrance END there (both with `context`); lengths and `stagger` also take beats (`stagger="1beat"` keeps every word on its beat), `colours={1: "#b0001a"}` colours one word, `letter_spacing` tracks the letters. `entrance_params` / `exit_params` are the recipe's own params: `slide_in` takes `direction` and `distance`, `grey_to_ink` takes `grey`, the others none. `text.split_layout` gives the piece boxes. Example: [22_kinetic_title.py](examples/22_kinetic_title.py). |
| Entrance and exit presets (blur in, fade up, slide in, pop) | `edit.recipes.add_entrance(clip, "slide_in", fps, direction="left")`, `add_exit(clip, "blur_out", fps)`: recipes in `edit/library/recipes`; they merge with the clip's own tracks and effects. `add_entrance(..., land_at="beat:8", context=ctx)` ends the entrance on a position; on a clip with `end` in place of `duration`, pass `context=` (and `spec=` for clip ids). |
| Transition with a cause (dip, whip, blur swap, colour flood, punch-in, Ken Burns) | `edit.recipes`: `dip_cut(clip, fps)`, `whip(a, b, fps)`, `blur_swap(a, b, fps)`, `colour_flood(...)`, `punch_in(clip, at, fps, focus=...)`, `ken_burns(clip, from_box, to_box, fps)`. Examples: [35_dip_blur_flood.py](examples/35_dip_blur_flood.py), [16_punch_in_ken_burns.py](examples/16_punch_in_ken_burns.py). |
| How long must a title stay | `text.hold_time(text)`: 0.5 s plus 0.3 s a word, the last title 2 s; `text.check_holds(normalize(spec, fps), fps)` reports `short_hold`. |
| Vertical or square version of the same film | `variants.reframe(spec, (1080, 1920), out_dir=...)`: footage covers the frame around each clip's `"focus"`, titles, kinetic text and vector clips from the `vector` builders are laid out again; read `notes`. Then `checks.phone_sheet({"wide": spec, "tall": r.spec}, fps, out_dir)`. It judges every version as seen on a phone. When a 9:16 version exists it is the phone version: fix `text_too_small_on_phone` there; on the 16:9 version it is advice, so keep a line small on purpose (hierarchy) and say so, or enlarge it if the 16:9 file will also be posted for phones. Example: [54_variants.py](examples/54_variants.py). |
| 3D scene (Three.js) | Not available: render it in Blender or elsewhere and place the video file as a clip. |
| HTML/CSS layout | Not available: place clips with `x`, `y`, `scale` in pixels, size text with `text.fit_size`, and give a title clip `"content": text.content_box(...)` so `staysInFrame` checks the text, not the full frame. Examples: [25_fit_width.py](examples/25_fit_width.py), [29_picture_in_picture.py](examples/29_picture_in_picture.py). |
| Captions | `captions.group_words(words)` from word timings (or `load_captions("x.srt")`), `check_captions(...)` (speed, length, width), then `captions_to_srt` / `captions_to_ass`; `word_highlights` gives per-word frames. Placing them in Kdenlive (`caption_spec`, then the client's `import_subtitle`) has not run live yet. Examples: [23_word_captions.py](examples/23_word_captions.py), [24_caption_style.py](examples/24_caption_style.py). |
| Sound effect on an event | `audio_analysis.hit_start_frame("hit.wav", event_frame, fps)` gives the start so the peak lands on the frame. Example: [44_sound_on_event.py](examples/44_sound_on_event.py). |
| Snapshot and check | `describe(backend)` returns the timeline as an edit spec; `checks.check_motion` and `checks.check_render` measure. Examples: [49_describe.py](examples/49_describe.py), [51_motion_assertions.py](examples/51_motion_assertions.py), [50_preflight.py](examples/50_preflight.py). |
| Watch the render (screenshot, scrub) | `checks.contact_sheet(path)` writes one PNG of labelled frames; `cut_sheet`, `motion_strip`, `beat_sheet` and `compare_sheet` answer one question each. Read the PNG. Examples: [52_motion_strip.py](examples/52_motion_strip.py), [48_contact_sheet.py](examples/48_contact_sheet.py). |
| Render to a file | MCP `render` (presets from `checks.kdenlive_render.presets`): Kdenlive renders the timeline with its own presets. Example: [53_render_formats.py](examples/53_render_formats.py). |

## 3. The work loop

0. Know the machine: `checks.capabilities(backend)` (MCP `capabilities`) lists the MLT version, which
   effects, shaders, fonts and wipe lumas exist, and the client methods that are missing with what each
   gap disables. Plan only with what it reports.
1. Analyse the audio: `spec_context("song.wav", fps)` and `check_levels("song.wav")`.
2. Write the edit spec: tracks, clips, positions, `animate`.
3. Validate: `validate(spec, fps, context)`; fix every problem with its fix line.
4. Dry run: `apply_edit(backend, spec, fps, context, dry_run=True)`; read the summary, above all the deleted clips.
4a. Watch before Kdenlive: `preview.spec_sheet(spec, out_dir, fps, context)` (MCP `preview_edit`) renders the whole spec through melt to a half-size video, a contact sheet and a cut sheet; `preview.render_frames` (MCP `preview_frame`) one moment. Look, fix the spec, repeat. It is an estimate; Kdenlive's render is the film.
4b. Or steps 3 to 4a and the checks in one call: `checks.review(spec, fps, out_dir, context, variants={"tall": (1080, 1920)})` (MCP `review_edit`) validates, plans (dry run), renders the contact and cut sheets at the key moments (starts, last frames, both sides of each cut, landings, each clip's fastest move, and its fastest turn and the middle of its fastest fade when they are fast), runs `preflight` and the phone sheet, for the spec and each variant. It returns `errors` and `warnings` (one list, each with a fix line, named by version when there are variants), `versions[name].sheets` and `.frames` (frame: why it was chosen), and `summary`. It changes nothing in Kdenlive.
5. Apply: `apply_edit(backend, spec, fps, context)`; read `result.notes` for baked or clipped motion.
6. Assert motion: `check_motion(spec, assertions, fps, context=context)`.
7. Render in Kdenlive.
8. Check the file: `check_render(path, expect)` and `check_against_spec(path, spec, fps)`.
9. Before handing over: `checks.preflight(spec, fps, context, render_path)` (MCP `preflight`) runs every
   check (spec, text frame and title-safe, holds, contrast, captions, the spec's `"assertions"`, sound,
   the render) and ends with "ready" or "not ready: N errors". It returns a `PreflightResult`: `ready`
   (True when there are no errors), `errors` and `warnings` (each a `Problem` with `code`, `where`,
   `message` and `fix`), `skipped` (the checks that did not run, and why), `summary` (the line above)
   and `preview_frames` (per title, the frame its contrast was measured on).

## 4. Worked example

A 10-second piece on a 120 bpm grid. Three shots start on beats, and a title enters and exits.
`MemoryBackend` stands in for the timeline. With Kdenlive running, use `KdenliveBackend(client)` from
`mcp_kdenlive.edit.kdenlive_backend`, or the MCP tools `apply_edit` and `describe_timeline` (spec as JSON text).

```python runnable
from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate, format_problems, describe
from mcp_kdenlive.checks import check_motion

FPS = 25
context = {"bpm": 120, "beat_offset": "0s"}  # in real use: spec_context("song.wav", FPS)
spec = {
    "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
    "clips": [
        {"id": "song", "source": "C:/media/song.wav", "track": "A1", "start": 0, "duration": "10s"},
        {"id": "shot1", "source": "C:/media/shot1.mp4", "track": "V1", "start": "beat:0", "duration": "4s"},
        {"id": "shot2", "source": "C:/media/shot2.mp4", "track": "V1", "start": "beat:8", "duration": "3s"},
        {"id": "shot3", "source": "C:/media/shot3.mp4", "track": "V1", "start": "beat:14", "duration": "3s"},
        {"id": "title", "source": "C:/media/title.kdenlivetitle", "track": "V2", "start": "beat:2",
         "duration": "3s", "animate": [
             {"property": "opacity", "keyframes": [
                 {"at": 0, "value": 0}, {"at": "0.4s", "value": 1, "ease": "power2.out"},
                 {"at": "2.6s", "value": 1}, {"at": "3s", "value": 0, "ease": "power2.in"}]},
             {"property": "y", "from": 80, "to": 0, "duration": "0.4s", "ease": "power2.out"}]},
    ],
}
print(format_problems(validate(spec, FPS, context)) or "valid")
backend = MemoryBackend(fps=FPS)
print(apply_edit(backend, spec, FPS, context, dry_run=True).summary)
result = apply_edit(backend, spec, FPS, context)
print(result.ok, result.notes)
title = next(c for c in describe(backend)["clips"] if c["id"] == "title")
print(title["start"], title["animation"]["rect"])
assertions = [
    {"kind": "appearsBy", "clip": "title", "by": "1.5s"},
    {"kind": "holdsFor", "clip": "title", "min": "2s"},
    {"kind": "onBeat", "clip": "shot2"},
    {"kind": "noOverlap", "track": "V1"},
    {"kind": "endsBy", "clip": "title", "by": "4.5s"},
]
print(check_motion(spec, assertions, FPS, context=context))
```

```text output
valid
Dry run, nothing changed: would apply 9 operation(s) as one undo step 'apply_edit': 3 add_track, 5 insert_clip, 1 set_animation.
True []
25 0h=0 80 1920 1080 0;10=0 0 1920 1080 1;65g=0 0 1920 1080 1;75=0 0 1920 1080 0
[]
```

Change one thing and apply again: only the difference runs. A clip left out of the edit spec is deleted.

```python runnable
spec["clips"] = [c for c in spec["clips"] if c["id"] != "shot3"]
next(c for c in spec["clips"] if c["id"] == "shot2")["duration"] = "6s"
print(apply_edit(backend, spec, FPS, context, dry_run=True).summary)
```

```text output
Dry run, nothing changed: would apply 2 operation(s) as one undo step 'apply_edit': 1 delete_clip, 1 trim_clip.
Would delete 1 clip(s): shot3 (left out; a spec describes the whole sequence).
```

## 5. Rules that prevent the usual mistakes

- Put the ease on the keyframe that the motion arrives at, because the ease shapes the motion into that keyframe, as in GSAP.
- Write `beat:<n>` instead of adding beat lengths yourself, because beats are computed from the index and never drift.
- Do not use `back`, `elastic` or an underdamped `spring` on `opacity`, because MLT limits opacity to 0..1 and cuts the overshoot.
- Count times inside `animate` from the clip start, because only clip `start` and assertion times are timeline times.
- Give every clip of the sequence in each edit spec, because a spec is the whole sequence and a clip left out is deleted.
- Read the dry-run summary before you apply, because it names every clip that the apply deletes or replaces.
- Change a clip's `source` only when you mean it, because a new source deletes and inserts the clip again.
- Keep the same ease and the same keyframe times for `x`, `y`, `scale` and `opacity` when you can, because mixed eases bake that segment to one key per frame.
- Write Shadertoy code with straight colour, because the adapter un-premultiplies the input and premultiplies the output for you.
- Run `shaders.compile_check(effect)` on a converted shader, because a GLSL error passes the picture through and melt still exits 0.
- Give `iTime` no keyframes, because the filter sets it from the frame and a set value overrides that; pass `time=` only to remap time.
- Hold a title for `hold_time` of its text before it leaves, because a line that goes sooner cannot be read; `check_holds` measures it.
- Keep `"managed": false` on hand-made clips when you edit `describe` output, because the planner never touches unmanaged items.
- Set `"streams": "video"` on a shot whose sound you do not want, because a video file with sound also puts its sound on the mirror audio track, and the dry run reports `partner_overlap` when that range is taken.
- Put clips that play at the same time on different tracks, because a track holds one clip per frame and an overlap is an error, not a stack.
- Re-anchor a clip before you delete the clip it starts `after:` or `with:`, because a missing anchor stops the whole apply with `unknown_id`.
- Read `result.problems` when `result.ok` is false, because the summary only counts the problems.
- Use each Kdenlive effect once per clip (`crop` and `mask` are both `qtcrop`), because Kdenlive finds an effect on a clip by its id.

## 6. Not there yet

Do not search for these; they do not exist in this toolset yet.

- Live runs of the sound, speed, subtitle and new-track paths of `KdenliveBackend`: `LIVE_TEST.md` rows marked "Not run yet"; `scripts/live_smoke_av.py` covers them.
- Shader transitions (L3).
- Speech recognition into word timings: use Kdenlive's own dialog or another tool, then `captions`.
- Expressions on parameters (M7).
- Speed ramps in Kdenlive itself: built and tested on the fake and in the preview; the live rows (`LIVE_TEST.md` 69-72) have not run.

## References

- `reference/edit-spec.md`: fields, positions, `apply_edit`, `validate`, problem codes.
- `reference/components.md`: components, variables, mounts, `expand` and `fold`, the built-in library.
- `reference/animate.md` and `reference/ease-table.md`: motion and every ease name.
- `reference/audio.md`: tempo, meter and tempo map, beat grid, onsets, levels.
- `reference/shaders.md`: Shadertoy adapter.
- `reference/checks.md`: motion assertions and render checks.
- `reference/text.md`: fonts, measuring, fitting, wrapping.
- `reference/captions.md`: caption groups, SRT/ASS, caption checks, word highlights.
- `reference/sheets.md`: contact sheets of a render: frames, cuts, motion, beats, two renders compared.
- `reference/variants.md`: other frame sizes from the same edit (`reframe`) and the phone sheet.
- `reference/sources.md`: the source index: streams, length, shots and a contact sheet per file; `"in": "shot:3"`.
- `reference/preview.md`: the spec through melt before Kdenlive: frames, video, sheets, comparison with Kdenlive's render.
- `reference/kinetic.md`: kinetic text, entrance and exit recipes, transitions, hold times.
- `reference/vector.md`: vector scenes, builders, Lottie output, SVG import, render checks.
- `reference/effects.md`: clip effects, friendly names and units, masks, fades, shaders on a clip; sound: volume, fades, envelopes, duck, mix peak; same-track mixes and wipes.
