# Reference: watch an edit spec before Kdenlive (`mcp_kdenlive.preview`)

The preview turns an edit spec into one MLT XML file and lets melt draw it, without Kdenlive and
without touching the timeline: frames in about half a second, the whole edit as a half-size
video and sheets in seconds. **It is an estimate. Kdenlive's own render is the film.** Use
`compare_with_render` to measure how close the two are.

The file is built the way Kdenlive builds a project (`KdenliveDoc::createEmptyDocument` in the
fork):

- track 0 is black; every spec track is a tractor of two playlists. A same-track mix puts the
  later clip on the other playlist, with a `luma` transition (the wipe's `.pgm` as `resource`)
  and a `mix` transition for the sound inside that track, as Kdenlive's mixes do;
- each video track is composited onto track 0 with `qtblend` (`always_active`), and each
  track's sound is added with `mix` (`sum=1`), as Kdenlive's internal track transitions;
- each clip is an entry with its filters: the compiled motion (`qtblend` filter, `rect`,
  `rotation`), the compiled effects, the sound (`volume` `level` in dB) and the sound fades
  (`volume` with `gain` and `end`, as Kdenlive's `fadein` and `fadeout`);
- the time base of keys, as in Kdenlive (fork source: `EffectStackModel::registerItem` sets no
  in point on a clip's filters; `KeyframeModel` keeps keys at source frames; measured with melt):
  a filter covers the whole entry, also the head and tail a mix adds, and MLT reads its keys as
  source frames. Spec keys count from the clip's start at its cut, so the preview and
  `KdenliveBackend` write each key at `cut in + frame` (`animate.shift_keyframes`). In the head
  of a mix the clip shows its first key's value held, after its last key the last value held, and
  a constant effect (saturation, a mask) applies on every frame of the mix. Sound fades sit at
  the entry's edges, so with a mix a fade-in starts at the head (Kdenlive's `adjustFadeLength`
  puts it at the clip's in point);
- a speed other than 1 uses the `timewarp` producer;
- melt never sees a user's path on its command line, and nothing is written beside the user's
  files (`mcp_kdenlive.melt_paths`). Measured with a folder `Zażółć gęślą`: on melt's command
  line a non-ASCII picture, video, `.mlt`, subtitle or output path fails while melt still exits
  0; inside an MLT XML file pictures, video, titles, vector files and subtitles work, but
  `placebo.shader`'s `shader_path` draws black. So sources are referenced only inside the XML,
  shaders go as `shader_text=base64:...`, and the XML, cards and temporary output live in a run
  folder of the work folder (`work_dir`: the caller's `out_dir` when ASCII, else
  `MCP_KDENLIVE_WORK_DIR`, else `mcp_kdenlive_work` in the system temp folder), removed after
  the run; `melt_output(p)` renders there and moves the file to `p`. A shader effect sent to
  Kdenlive keeps its real `shader_path` (LIVE_TEST row 55). ffmpeg and ffprobe
  take non-ASCII paths as they are;
- a missing source becomes a colour card with the clip id and file name on it, so a spec can be
  watched before the footage exists (`preview.cards` lists them);
- `subtitles=[...]` draws `.ass` or `.srt` files over the edit (`avfilter.subtitles`), as
  Kdenlive's subtitle layer; `kinetic_text(mode="ass")` writes one.

Measured on 2026-12-07 (`tests/test_preview.py`): one 1920x1080 frame 0.48 s including the melt
start; the whole 10 s three-track spec at half size 4 s. Frames are drawn at the profile size and
scaled with PIL, because a melt consumer `width`/`height` goes through YUV (pure red 255 comes
out 233); the video is H.264 at sides that are a multiple of 4.

A loaded machine gives the same pictures, only slower, with one known exception: a picture the
transform shrinks to a few pixels (`thin_picture`) can draw a few rows more or less from one run to
the next (a 300 x 12 picture at scale 0.3: 1 bright row in 59 of 80 renders, 8 at once; 0 to 6 in the
others). Every render names its image format
(`mlt_image_format=yuv422`): without it, MLT on Windows let two threads race for the format (the
read-ahead thread starts before the avformat consumer sets `rgb`), and beside a full test run 44
of 720 renders of a fade drew luma 24 in place of 14; with it, 0 of 480. `render_video` uses two
render threads, but one for a spec with a shader: with two, melt crashed in 7 of 160 such renders
on a loaded machine (libplacebo's Vulkan device), with one in 0 of 160.

`compare_with_render` gives the mean difference per frame, the worst frame and, per frame, the
cell of a 16 x 9 grid that differs most (`boxes`, `worst_box` in render pixels: a grid cell, so
H.264 noise does not spread it), and writes `heatmap`: the worst frame as preview, render and
difference side by side, with the cell drawn on each.

Vector clips (`.json`/`.rawr`): melt's loader picks the glaxnimate producer, as for a clip Kdenlive
imports. Measured on 2026-12-07 (`tests/test_vector.py`, an underline and an arrow over a colour):
inside and outside the shapes the preview frame equals the producer's own frame within 2 levels; only
anti-aliased edge pixels differ, so the drawn box is the same within 1 px.

Not measured yet: the audio of the sound fades against Kdenlive, and Kdenlive's track-compositing
order for tracks hidden or muted in the UI (the spec has no hidden tracks).

## Functions and types in `mcp_kdenlive.preview`

### `spec_to_mlt`

```text
spec_to_mlt(spec: dict, fps: float, frame_size: tuple[int, int] | None = None, context: dict | None = None, sources: dict[str, str] | None = None, path: str | Path | None = None, subtitles: list[str] | None = None, library: Any = None) -> Preview
```

Write `spec` as an MLT XML file (default: `preview.mlt` in the working folder).

```python runnable
from mcp_kdenlive.preview import spec_to_mlt
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "C:/not/yet/shot1.mp4", "track": "V1", "start": 0, "duration": "2s"},
                  {"id": "b", "source": "C:/not/yet/shot2.mp4", "track": "V1", "start": "after:a", "duration": "2s",
                   "in": 20, "mix": {"duration": 10}}]}
pv = spec_to_mlt(spec, 25, (1920, 1080), path="out/preview.mlt")
print(pv.frames, pv.cards)
```

```text output
100 ['a', 'b']
```

### `render_frames`

```text
render_frames(spec: dict, frames: list[int], out_dir: str | Path | None, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, scale: float = 1.0, sources: dict[str, str] | None = None, subtitles: list[str] | None = None, melt: str | Path | None = None, workers: int = 4, timeout: float = 120) -> Frames
```

PNG files of the given frames of `spec` (`frame_00042.png`), one melt run per frame.

### `render_video`

```text
render_video(spec: dict, path: str | Path, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, scale: float = 0.5, sources: dict[str, str] | None = None, subtitles: list[str] | None = None, melt: str | Path | None = None, timeout: float = 900) -> Preview
```

An H.264 file of the whole spec at `scale` of the frame size, every frame rendered.

### `spec_sheet`

```text
spec_sheet(spec: dict, out_dir: str | Path, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None, scale: float = 0.5, count: int = 12, beats: list[int] | None = None, sources: dict[str, str] | None = None, subtitles: list[str] | None = None, melt: str | Path | None = None, frames: list[int] | None = None, at: list | None = None) -> SpecSheet
```

Render the preview video, then a contact sheet, a cut sheet and (with `beats` and a `bpm` in `context`) a beat sheet from it (`checks.sheets`).

### `compare_with_render`

```text
compare_with_render(spec: dict, kdenlive_render_path: str | Path, fps: float, frames: list[int] | None = None, context: dict | None = None, frame_size: tuple[int, int] | None = None, count: int = 12, sources: dict[str, str] | None = None, out_dir: str | Path | None = None, melt: str | Path | None = None) -> Comparison
```

How close the preview is to a file Kdenlive rendered: per-frame mean absolute difference at the render's size (`frames` default: `count` evenly spaced).

### `card`

```text
card(clip_id: str, source: str, frame_size: tuple[int, int], folder: Path) -> Path
```

A PNG of one colour (from the clip id) with the id and the file name written on it.

### `Preview`

```text
Preview(path: str, frames: int, fps: float, frame_size: tuple[int, int], cards: list[str] = <factory>, notes: list[Problem] = <factory>) -> None
```

The MLT file, its length in frames, the clips shown as cards, and notes.

### `PreviewError`

```text
PreviewError(problems: list[Problem])
```

Inappropriate argument value (of correct type).

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `no_frames` | render.py | Pass frames inside both the spec and the render. |
