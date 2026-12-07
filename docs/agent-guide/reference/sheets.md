# Reference: contact sheets (`mcp_kdenlive.checks.sheets`)

One PNG per question instead of a video (plan item Q4): the numbers of `check_render` catch timing
faults, a sheet lets an agent that reads images look at the picture cheaply. Frames come from `ffmpeg`
(numbers count decoded frames from 0), the layout from Pillow. Every tile has a label under it; alpha is
drawn over a grey checkerboard; a sheet stays under 2000 px on the long side.

Each function returns a `Sheet`: `path` of the PNG, `frames` shown, a one-line `summary`, `cells` (the
box of each tile in the sheet, its frame and label), `values` (measured numbers) and `skipped` (frames
past the end of the file, left out). Pass `out_dir`; the default is `sheets` next to the video.

| Question | Function |
|---|---|
| What does the film look like overall? | `contact_sheet(path)` |
| Are the cuts where the spec says, any flash frame? | `cut_sheet(path, spec, fps)` |
| Does the title enter well? | `motion_strip(path, start, end, crop=content_box)` |
| Does the picture change on the beat? | `beat_sheet(path, context, fps, beats)` |
| What changed between two renders? | `compare_sheet(path_a, path_b, frames)` |

The MCP tool `contact_sheet` returns the PNG path and the summary.

The examples use a 2-second test video that the first block writes with `ffmpeg` (`testsrc2`, 25 fps).

```python runnable needs=ffmpeg
import subprocess
from mcp_kdenlive.audio_analysis.decode import tool
subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2",
                "-pix_fmt", "yuv420p", "demo.mp4"], check=True)
print("written")
```

```text output
written
```

## Functions and types in `mcp_kdenlive.checks.sheets`

### `contact_sheet`

```text
contact_sheet(path: str | Path, frames: list[int] | None = None, count: int = 12, columns: int = 4, width: int = 1920, out_dir: str | Path | None = None, labels: list[str] | None = None) -> Sheet
```

Evenly spaced frames (first to last), or the given frame numbers, labelled `frame  timecode` (or by `labels`, one per given frame).

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import contact_sheet
sheet = contact_sheet("demo.mp4", count=6, columns=3, out_dir="sheets")
print(sheet.path, sheet.frames)
print(sheet.summary)
```

```text output
sheets/demo.contact.png [0, 10, 20, 29, 39, 49]
6 frame(s) of 50 in 2x3 tiles of 634x356
```

### `cut_sheet`

```text
cut_sheet(path: str | Path, spec: dict, fps: float, context: dict | None = None, width: int = 1920, out_dir: str | Path | None = None) -> Sheet
```

Every cut: the last frame before it and the first after it, side by side, two cuts per row.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import cut_sheet
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 20},
                  {"id": "b", "source": "b.mp4", "track": "V1", "start": 20, "duration": 30}]}
sheet = cut_sheet("demo.mp4", spec, 25, out_dir="sheets")
print(sheet.summary, [c["label"] for c in sheet.cells])
```

```text output
1 cut(s) at frames [20] ['19 before: a', '20 after: b']
```

### `motion_strip`

```text
motion_strip(path: str | Path, start: Any, end: Any, count: int = 8, crop: Any = None, width: int = 1920, out_dir: str | Path | None = None) -> Sheet
```

`count` evenly spaced frames from `start` to `end` (both shown) in one row.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import motion_strip
sheet = motion_strip("demo.mp4", 0, "1s", count=5, crop=(80, 40, 160, 100), out_dir="sheets")
print(sheet.summary)
```

```text output
5 frame(s) from 0 to 25, crop (80, 40, 160, 100)
```

### `beat_sheet`

```text
beat_sheet(path: str | Path, context: dict, fps: float, beats: list[int], width: int = 1920, out_dir: str | Path | None = None) -> Sheet
```

For each beat index: the frame before the beat and the beat frame, two beats per row.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import beat_sheet
sheet = beat_sheet("demo.mp4", {"bpm": 120, "beat_offset": 0}, 25, [1, 2, 3], out_dir="sheets")
print(sheet.frames, sheet.values)
```

```text output
[12, 13, 24, 25, 37, 38] [4.99, 5.01, 5.55]
```

### `compare_sheet`

```text
compare_sheet(path_a: str | Path, path_b: str | Path, frames: list[int], amplify: float = 4.0, width: int = 1920, out_dir: str | Path | None = None) -> Sheet
```

One row per frame: render A, render B, and `|A - B|` times `amplify`.

```python runnable needs=ffmpeg
from mcp_kdenlive.checks import compare_sheet
sheet = compare_sheet("demo.mp4", "demo.mp4", [0, 25], out_dir="sheets")
print(sheet.values, sheet.summary)
```

```text output
[0.0, 0.0] 2 frame(s); mean difference (0..255) [0.0, 0.0]; largest 0.0 at frame 25
```

### `Sheet`

```text
Sheet(path: str, frames: list[int], summary: str, cells: list[dict] = <factory>, values: list[float] = <factory>, skipped: list[int] = <factory>) -> None
```

A written sheet.

### `SheetError`

```text
SheetError(problem: Problem)
```

A sheet could not be made; `.problem` holds the code, message and fix line.

### `timecode`

```text
timecode(frame: int, fps: Any) -> str
```

`HH:MM:SS:FF` of a frame number (frames counted at the rounded rate).

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_crop` | sheets.py | Pass a box (x, y, w, h) in pixels inside the frame. |
| `ffmpeg_failed` | sheets.py | Check that ffmpeg reads the file (render it again if it is cut short). |
| `no_bpm` | sheets.py | Pass the context from spec_context(song, fps) or {"bpm": ..., "beat_offset": ...}. |
| `no_cuts` | sheets.py | Pass the edit spec of this render, with at least two shots. |
| `no_file` | sheets.py | Pass the path of a rendered file that exists. |
| `no_frames` | sheets.py | Pass a stretch inside 0..{total - 1}. |
| `no_frames` | sheets.py | Pass beat indexes whose frames are inside the render. |
| `no_frames` | sheets.py | Pass frame numbers from 0 to {total - 1}. |
| `no_video` | sheets.py | Pass a file with a video stream. |
| `unreadable` | sheets.py | Render the file again or pass another file. |
