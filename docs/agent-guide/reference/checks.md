# Reference: checks (`mcp_kdenlive.checks`)

Checks that replace watching the film.
`check_motion` tests motion assertions on the edit spec without rendering.
`check_render` and `check_against_spec` measure a rendered file with `ffprobe` and `ffmpeg`.
Every failure is a problem with a fix line.

## Motion assertions

Times in assertions are timeline times, counted from the start of the sequence.
(Times inside `animate` count from the clip start.)

| Kind | Fields | Holds when |
|---|---|---|
| `appearsBy` | `clip`, `by`, `min_opacity` = 0.9 | the opacity reaches `min_opacity` at or before `by` |
| `before` | `a`, `b`, `gap` (optional) | `a` starts before `b`, at least `gap` earlier when given |
| `staysInFrame` | `clip`, `margin` = 0.0 | the clip's `content` box (else its rect), rotated about the clip centre, stays inside the frame less `margin` (a fraction of the frame size) on every frame with opacity above 0 |
| `stillAfter` | `clip`, `after` | nothing on the clip changes at or after `after` |
| `onBeat` | `clip`, `tolerance` = 1 | the start is within `tolerance` frames of a beat from `context` |
| `holdsFor` | `clip`, `min`, `min_opacity` = 0.9 | the longest run of frames at or above `min_opacity` lasts at least `min` |
| `noOverlap` | `track` | no two clips on the track overlap |
| `endsBy` | `clip`, `by` | `start + duration` is at or before `by` |

`staysInFrame` checks what is drawn. A title clip fills the frame, so give it
`"content": {"w": px, "h": px, "anchor": [x, y]}`: the size of the drawn text and its centre as fractions of
the frame. `text.content_box(text, family, size_px, frame_size)` returns this dict. The box moves, scales
and rotates with the clip, and `sample_clip` returns it. Without `content` the whole clip rect is checked,
and a full-frame clip with any offset fails with a fix line that says to add `content`.

A mount id from a component can stand for a clip: `before`, `endsBy` and `onBeat` use the whole mount
(earliest start, latest end); the other kinds use the mount's clip when it has exactly one, and otherwise
give `mount_has_clips` with the `mount.clip` ids in the fix line.

## Render checks

`check_render(path, expect)` accepts these keys in `expect`: `width`, `height`, `fps`, `frames` (counted by
decoding), `alpha`, `audio`, `max_black_run` (frames), `max_frozen_run` (frames), `max_silence` (seconds).
Black is a frame with at least 98% of its pixels below 10% luma. Frozen is a frame within -60 dB of the frame
before it. Silent is audio below -50 dBFS for at least 0.1 s. Frames in a black run are reported only as
black, not also as frozen.

## Preflight

`preflight(spec, fps, context, render_path=None, backend=None, captions=None)` (MCP `preflight`) runs every
check and sorts the problems. `Problem` has no severity; preflight sets it by the check:

| Check | Errors | Warnings |
|---|---|---|
| Dry run (`apply_edit(..., dry_run=True)`, validate included) | its problems; preflight stops here when there are any | its notes (`mix_clipping` and others) |
| Title text (`.kdenlivetitle` clips) | `font_missing`, `glyph_missing`, `text_outside_frame` | `text_outside_title_safe` (10 % margin), `text_over_content` (the text box meets the `content` box of a clip on a track below while both show; names both clips), `short_hold`, `low_contrast` |
| Captions (`captions=` an .srt/.vtt path or a list) | - | every `check_captions` problem |
| The spec's `"assertions"` (motion assertions, kept in the spec; apply ignores them) | every failed assertion | - |
| Render (`render_path`) | `wrong_frames`, `wrong_fps`, `unexpected_black`, `gap_not_black`, `no_file` | `frozen_run` (over `max_frozen` = 2 s, outside clips that are not video files), loudness against `target_lufs` = -14, `silent_render` |

The text box of a title is measured from its file (font, size, position, `box-width`, alignment) and
moved with the clip's `animate`. Contrast: melt renders the frame in the middle of the title's fully
visible stretch without the title and the tracks above it; the text colour is compared (WCAG ratio) with
the 95th percentile of the luminance under the text for light text, the 5th for dark text. It needs 4.5,
or 3 for text at least 4.5 % of the frame height. An outline of 2 px or more whose colour has a ratio
of 4.5 with the text passes on any picture. `skipped` lists what did not run and why; the summary
ends with it, so "ready" does not hide an unchecked part.

## Render in Kdenlive

`checks.kdenlive_render.start_render(client, path, preset="", in_point=None, out_point=None,
overwrite=False, params=None, wait=True, timeout=900)` (MCP `render`) puts a job in Kdenlive's own render
queue, with no window, and waits until it ends. The project is not changed. It refuses, each with a fix line
and before Kdenlive is asked: a relative path, a missing folder, an existing file without `overwrite`, an
unknown or unusable preset, and `out_point` not after `in_point` (`out_point` is the first frame NOT
rendered). An empty `preset` is the first usable MP4 H.264 preset. Kdenlive's own refusal is
`render_refused` with its reason; a job that fails, is aborted or is not done in `timeout` is
`render_failed`, `render_aborted` or `render_timeout`. MCP `get_render_presets` lists name, group,
extension and why a preset cannot be used here; `get_render_jobs` lists state, progress, seconds and the
reason of a failure.

`preflight(..., render_path=...)` with a connected Kdenlive first waits for a render job that writes
`render_path` (`render_wait` seconds, default 900). A failed, aborted or unfinished job is an error, and
the file is then not checked. A file with no job is checked as it is.

## Review in one call

`review(spec, fps, out_dir, context=None, variants=None, backend=None, subtitles=None, beats=None)` (MCP
`review_edit`) runs, for the spec and for each variant: `validate`, the dry run of `apply_edit`, the
preview with its contact and cut sheets at the key moments (`key_frames`: each video clip's first and
last frame, both sides of each cut, the frame where each entrance lands (`lands title`), each clip's
fastest move, and its fastest turn and the middle of its fastest fade when they are fast; at most 16,
the moves, turns, fades and landings kept first), `preflight`, and one phone sheet for all versions.
"Fast" means: a turn of at least 45 degrees a second (`FAST_TURN_DEG_S`), a fade whose opacity changes
by at least 1.0 a second (`FAST_FADE_S`, a whole fade in 1 s or less; the opacity of `animate`, not
`fade_in` or `fade_out`). The default ease starts at twice its mean rate, so a 90 degree turn over 3 s
or a fade over 1.5 s still counts. A variant is a target size (`{"tall": (1080, 1920)}`: `reframe` makes
it and its notes become warnings) or a spec of its own; a variant named `main` (the name of the spec
itself) is refused. A wrong argument (`variants`, `scale`, `max_frames`, `beats`, `subtitles`, or a spec
that is not an object) is an error with a fix line, and nothing else runs. A version that does not validate gets only its validation problems; the
others are still reviewed. The spec is planned against `backend` when given, a variant against an empty
`MemoryBackend` of its own size; nothing is applied. The result has `errors`, `warnings` (each problem
once, its `where` starting with the version's name when there are variants), `ready`, `versions` (per
version `plan`, `operations`, `frames` as frame: reasons, `sheets` with `video`, `contact`, `cuts`,
`beats`, `phone`, and `skipped`) and `summary`; `review_text(r)` is what the MCP tool returns.

## Capabilities

`capabilities(backend=None)` (MCP `capabilities`) works without Kdenlive. It reports the melt path and
MLT version, which friendly effects exist (the MLT filter, and with a connected backend also the Kdenlive
effect id), `placebo.shader` (shaders and shader generators), the number of font faces, the wipe luma
files, and with a client the methods it lacks from `CLIENT_METHODS`, each with what the gap disables.
It also names the work folder (`work_dir`), where melt's temporary files go: the caller's ASCII
`out_dir`, else `MCP_KDENLIVE_WORK_DIR`, else `mcp_kdenlive_work` in the system temp folder.
Kdenlive's version is not reported: the client has no call for it.

## Functions and types in `mcp_kdenlive.checks`

### `check_motion`

```text
check_motion(spec: dict, assertions: list[dict], fps: float, frame_size: tuple[int, int] | None = None, context: dict | None = None, library: Any = None) -> list[Problem]
```

Evaluate motion assertions against the spec. Empty list means all hold.

```python runnable
from mcp_kdenlive.checks import check_motion
spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
        "clips": [{"id": "bg", "source": "C:/media/bg.mp4", "track": "V1", "start": 0, "duration": "6s"},
                  {"id": "title", "source": "C:/media/title.kdenlivetitle", "track": "V2", "start": "1s",
                   "duration": "3s", "animate": [
                       {"property": "opacity", "from": 0, "to": 1, "duration": "1s", "ease": "none"}]}]}
assertions = [{"kind": "appearsBy", "clip": "title", "by": "1.5s"},
              {"kind": "holdsFor", "clip": "title", "min": "2s"},
              {"kind": "appearBy", "clip": "title", "by": 10}]
for p in check_motion(spec, assertions, 25):
    print(p.code, "|", p.where, "|", p.message, "|", p.fix)
```

```text output
appears_late | assertions[0] | clip 'title' reaches opacity 0.9 at frame 48 (1.92s), 10 frames after the wanted frame 38 (1.52s) | Shorten or move the opacity tween of 'title' so it reaches 0.9 10 frames earlier, or move the clip earlier.
unknown_kind | assertions[2].kind | assertion kind 'appearBy' is unknown | Set assertions[2].kind to one of: appearsBy, before, staysInFrame, stillAfter, onBeat, holdsFor, noOverlap, endsBy.
```

### `sample_clip`

```text
sample_clip(spec: dict, clip_id: str, fps: float, frame_size: tuple[int, int] | None = None, context: dict | None = None, library: Any = None) -> list[Sample]
```

Per-frame `Sample` values of one clip. Raise `SpecError` for a bad spec or unknown id.

```python runnable
from mcp_kdenlive.checks import sample_clip
samples = sample_clip(spec, "title", 25)
print(len(samples), samples[0], samples[12].opacity)
```

```text output
75 Sample(frame=25, x=0.0, y=0.0, w=1920.0, h=1080.0, opacity=0.0, rotation=0.0) 0.48
```

### `find_gaps`

```text
find_gaps(spec: dict, fps: float, context: dict | None = None) -> dict
```

`{"end": frames, "tracks": {track_id: [(first, last)]}, "no_video": [(first, last)]}`.

```python runnable
from mcp_kdenlive.checks import find_gaps
gappy = {"tracks": [{"id": "V1", "kind": "video"}],
         "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 25},
                   {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 50, "duration": 25}]}
print(find_gaps(gappy, 25))
```

```text output
{'end': 75, 'tracks': {'V1': [(25, 49)]}, 'no_video': [(25, 49)]}
```

### `check_render`

```text
check_render(path: str | Path, expect: dict) -> list[Problem]
```

Compare a rendered file with `expect` (keys in `EXPECT_KEYS`). Empty list means it matches.

```python runnable needs=ffmpeg
import subprocess
subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex",
                "testsrc2=s=160x90:r=25:d=1[a];color=black:s=160x90:r=25:d=1[b];testsrc2=s=160x90:r=25:d=1[c];"
                "[a][b][c]concat=n=3:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "gap.mp4"], check=True)
from mcp_kdenlive.checks import check_render
for p in check_render("gap.mp4", {"width": 160, "fps": 25, "frames": 75, "audio": True, "max_black_run": 5}):
    print(p.code, "|", p.message, "|", p.fix)
```

```text output
wrong_audio | audio is 0 stream(s), expected an audio stream | Enable audio in the render settings.
black_run | black for 25 frames (frames 25-49), limit 5 | Check the edit at frames 25-49: fill the gap or fix the clip there.
```

### `check_against_spec`

```text
check_against_spec(path: str | Path, spec: dict, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, found: dict | None = None) -> list[Problem]
```

Check frame count and black stretches of a render against the edit spec.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import check_against_spec
print(check_against_spec("gap.mp4", gappy, 25))
filled = {**gappy, "clips": gappy["clips"] + [
    {"id": "mid", "source": "C:/media/mid.mp4", "track": "V1", "start": 25, "duration": 25}]}
for p in check_against_spec("gap.mp4", filled, 25):
    print(p.code, "|", p.message)
```

```text output
[]
unexpected_black | the render is black on frames 25-49, where the spec has clip(s) mid
```

### `probe`

```text
probe(path: str | Path) -> dict
```

Measured facts of a media file (see module docstring). Raise on an unreadable file.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import probe
info = probe("gap.mp4")
print({k: info[k] for k in ("width", "height", "fps", "frames", "pix_fmt", "alpha", "audio")})
```

```text output
{'width': 160, 'height': 90, 'fps': Fraction(25, 1), 'frames': 75, 'pix_fmt': 'yuv420p', 'alpha': False, 'audio': []}
```

### `detect`

```text
detect(path: str | Path, info: dict | None = None) -> dict
```

Black, frozen and silent stretches: `{"black": [(first, last)], "frozen": [...], "silence": [(first, last)], "silence_s": [(start_s, end_s)]}`.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import detect
print(detect("gap.mp4"))
```

```text output
{'black': [(25, 49)], 'frozen': [], 'silence': [], 'silence_s': []}
```

### `Sample`

```text
Sample(frame: int, x: float, y: float, w: float, h: float, opacity: float, rotation: float) -> None
```

State of a clip on one timeline frame. `x, y` are the rect's top-left corner.

### `KINDS`

Constant: `dict`.

```python runnable
from mcp_kdenlive.checks import KINDS
print(list(KINDS))
```

```text output
['appearsBy', 'before', 'staysInFrame', 'stillAfter', 'onBeat', 'holdsFor', 'noOverlap', 'endsBy']
```

### `EXPECT_KEYS`

Constant: `tuple`.

Built-in immutable sequence.

```python runnable
from mcp_kdenlive.checks import EXPECT_KEYS
print(EXPECT_KEYS)
```

```text output
('width', 'height', 'fps', 'frames', 'alpha', 'audio', 'max_black_run', 'max_frozen_run', 'max_silence')
```

### `preflight`

```text
preflight(spec: dict, fps: float, context: dict | None = None, render_path: str | Path | None = None, backend: Any = None, captions: Any = None, caption_family: str = Arial, caption_size: float = 64, target_lufs: float = -14.0, max_frozen: float = 2.0, contrast: bool = True, out_dir: str | Path | None = None, melt: Any = None, library: Any = None, render_wait: float = 900.0) -> PreflightResult
```

Every check before a film is handed over; see the module docstring for the list and severity.

### `preflight_text`

```text
preflight_text(r: PreflightResult) -> str
```

The result as lines: errors, warnings, each with its fix, then the summary line.

### `PreflightResult`

```text
PreflightResult(errors: list[Problem], warnings: list[Problem], skipped: list[str], summary: str, preview_frames: dict[str, str] = <factory>) -> None
```

`errors` and `warnings` (each a `Problem` with a fix line), the checks that did not run and why (`skipped`), and `summary`: "ready" or "not ready: N errors" plus what was skipped.

### `capabilities`

```text
capabilities(backend: Any = None, melt: str | Path | None = None) -> Capabilities
```

See the module docstring. `backend`: a `KdenliveBackend` (connected) or None.

### `Capabilities`

```text
Capabilities(melt: str, mlt_version: str | None, kdenlive: str | None, effects: dict[str, bool], shaders: bool, fonts: int, font_families: list[str], lumas_dir: str | None, lumas: dict[str, bool], missing_methods: dict[str, str] = <factory>, notes: list[str] = <factory>, work_dir: str | None = None, versions: dict = <factory>) -> None
```

### `review`

```text
review(spec: dict, fps: float, out_dir: str | Path, context: dict | None = None, variants: dict[str, Any] | None = None, backend: Any = None, subtitles: list[str] | None = None, beats: list[int] | None = None, scale: float = 0.5, max_frames: int = 16, phone: bool = True, melt: Any = None) -> Review
```

Review `spec` and its `variants` (name: target frame size, or name: spec); see the module docstring. Writes the sheets under `out_dir/<version>/`; never changes `backend`'s timeline.

### `review_text`

```text
review_text(r: Review) -> str
```

The review as text: the summary, the sheets per version, the key frames, then every problem with its fix line (errors first). The last line is the summary again.

### `key_frames`

```text
key_frames(spec: dict, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, max_frames: int = 16) -> dict[int, list[str]]
```

Frame: reasons. Starts and last frames of video clips, both sides of each cut, landings and the fastest move, the fastest turn and the middle of the fastest fade of each clip (a turn and a fade only when fast: `FAST_TURN_DEG_S`, `FAST_FADE_S`); at most `max_frames`, the most telling kept first.

### `Review`

```text
Review(errors: list[Problem], warnings: list[Problem], versions: dict[str, Version], phone: str | None = None, summary: str = ) -> None
```

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `appears_late` | motion.py | Move '{cid}' to start {clip['start'] - by} frames earlier, or set {where}.by to {first} or later. |
| `appears_late` | motion.py | Shorten or move the opacity tween of '{cid}' so it reaches {level} {first - by} frames earlier, or move the clip earlier. |
| `bad_beat_grid` | motion.py | Set context.beat_offset to a time such as '0.25s'. |
| `bad_range` | kdenlive_render.py | Set out_point to the first frame NOT rendered, after in_point. |
| `bad_time` | motion.py | Set {where}.{name} to a time such as 50 or '2s'. |
| `bad_type` | motion.py | Pass a list of objects such as {'kind': 'appearsBy', 'clip': 'title', 'by': '2s'}. |
| `bad_type` | review.py | Name each variant with a word such as 'tall'. |
| `bad_type` | review.py | Pass variants as an object: a name to [width, height] or to a spec, such as {'tall': [1080, 1920]}. |
| `bad_type` | review.py | Set beats to a list of frame numbers, such as [0, 12, 24], or leave it out. |
| `bad_type` | review.py | Set max_frames to the most key frames to render, such as 16. |
| `bad_type` | review.py | Set scale to a part of the frame size, such as 0.5. |
| `bad_type` | review.py | Set subtitles to a list of subtitle file paths, such as ['captions.srt'], or leave it out. |
| `bad_type` | review.py | Set {where} to [width, height] in pixels, such as [1080, 1920], or to a spec. |
| `bad_value` | motion.py | Set {where}.{name} to a number from {bound}. |
| `ends_late` | motion.py | Shorten '{clip['id']}' by {end - by} frames or move it {end - by} frames earlier. |
| `file_exists` | kdenlive_render.py | Pass overwrite=true to replace it, or choose a new file name. |
| `frozen_run` | preflight.py | Check the clip at frames {a}-{b}: a held frame, a speed of 0 or an offline source; ignore this if the shot is meant to be still. |
| `gap_not_black` | technical.py | Check what fills {_span(r)} in the render: a clip outside the spec, or a render of a different project version. |
| `leaves_frame` | motion.py | {fix} |
| `low_contrast` | preflight.py | Give '{c['id']}' a {'dark' if light else 'light'} outline of 2 px or more, a shadow or a box behind the text, or move it where the picture is {'darker' if light else 'lighter'}. |
| `missing_field` | motion.py | Add {', '.join((f'{where}.{m}' for m in missing))}. |
| `mount_has_clips` | motion.py | Set {where}.{name} to one of {', '.join(ids)}. |
| `no_beat_grid` | motion.py | Pass context={'bpm': ..., 'beat_offset': ...}, for example from audio_analysis.spec_context. |
| `no_file` | technical.py | Render the file first, or fix the path. |
| `no_folder` | kdenlive_render.py | Make the folder first, or render into an existing one. |
| `no_preset` | kdenlive_render.py | Check Kdenlive's Render dialog: its presets need ffmpeg's codecs. |
| `no_render_job` | kdenlive_render.py | Start the render with the render tool first. |
| `not_visible` | motion.py | Animate the opacity of '{cid}' up to at least {level}, or lower {where}.min_opacity. |
| `off_beat` | motion.py | Set the start of '{clip['id']}' to 'beat:{n}' (frame {nearest}). |
| `order` | motion.py | Move '{cb['id']}' {need - have} frames later or '{ca['id']}' {need - have} frames earlier. |
| `overlap` | motion.py | Move '{c2['id']}' {end - c2['start']} frames later or shorten '{c1['id']}' by {end - c2['start']} frames. |
| `preset_unusable` | kdenlive_render.py | Pick another preset from get_render_presets. |
| `relative_path` | kdenlive_render.py | Give the full path, such as 'F:/renders/film.mp4'. |
| `render_aborted` | kdenlive_render.py | Render again (overwrite=true if a part of the file was written). |
| `render_failed` | kdenlive_render.py | Read Kdenlive's reason, fix it (often a codec or a missing file), and render again. |
| `render_not_done` | kdenlive_render.py | Wait for it (preflight with render_path waits) and check again. |
| `render_refused` | kdenlive_render.py | Fix what Kdenlive names (path, preset, range, an empty timeline), then render again. |
| `render_timeout` | kdenlive_render.py | Wait longer (preflight with render_path waits again), or abort it with abort_render_job. |
| `render_unavailable` | kdenlive_render.py | Update kdenlive-api and Kdenlive to the fork build with scripting contract 5. |
| `reserved_name` | review.py | Rename the variant 'main', for example to 'wide' or 'tall'. |
| `silence` | technical.py | Check the audio tracks at {a}-{b}s: a muted track, a gap or a clip without sound. |
| `silent_render` | preflight.py | If the film should have sound, check muted tracks and clips without sound; otherwise render without audio. |
| `still_moving` | motion.py | End the animation of '{clip['id']}' by timeline frame {after} (it moves until frame {last}), or set {where}.after to {last} or later. |
| `text_over_content` | preflight.py | Move the text of '{t['id']}' or the content of '{o['id']}' so the two boxes do not meet, or end one before the other starts. |
| `too_short` | motion.py | Make '{clip['id']}' {need - best} frames longer, or shorten its fade in or fade out by {need - best} frames. |
| `unexpected_black` | technical.py | Check {', '.join(ids)} at {_span(r)}: a missing or offline source, a wrong 'in' point, or footage that is dark there (then ignore this). |
| `unknown_field` | motion.py | Remove {', '.join(extra)}; {kind} takes {', '.join((*required, *optional))}. |
| `unknown_field` | technical.py | Use only these fields in expect: {', '.join(EXPECT_KEYS)}. |
| `unknown_kind` | motion.py | Set {where}.kind to one of: {', '.join(KINDS)}. |
| `unknown_preset` | kdenlive_render.py | Use a name from get_render_presets{', such as ' + repr(close[0]) if close else ''}. |
| `unreadable` | technical.py | Render the file again; it is damaged or not a media file. |
