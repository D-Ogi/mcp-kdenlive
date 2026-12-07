# Reference: the source index (`mcp_kdenlive.sources`)

Before an edit is written from footage, `index(paths, fps)` (MCP `index_sources`) says what each file
holds: the streams (video size, rate, codec, pixel format; sound rate, channels, codec), the length in
frames at the project rate, the shots, and one contact sheet with the first frame of each shot, each
tile labelled `shot n  frame  timecode`. A folder in `paths` stands for its media files.

In an edit spec, `"in": "shot:3"` starts a clip on the first frame of shot 3 of its source. Shots count
from 0, as beats do. A shot that does not exist, a source that is not a video file, and a file that
cannot be read are problems with a fix line (`unknown_shot`, `shot_needs_video`, `shot_unreadable`,
`bad_shot`).

| Rule | Value |
|---|---|
| Length | The container duration times the rate, rounded down. `validate`, the offline apply and `preflight` take every length from here. |
| A cut | A frame whose mean RGB change from the frame before (both at 64 x 36) is at least 12 of 255 (`CUT_LEVEL`) and 4 times (`CUT_RATIO`) the median change of the 10 frames around it. A steady pan is not a cut; a change of a few levels (grey to a slightly lighter grey) is not either. |
| Shot frames | A cut time in frames at the project rate, rounded up: the first frame of a shot never shows the shot before (a 30 fps file in a 25 fps project). |
| Cache | Per file, while its path, modification time and size stay the same: in memory and as JSON in `MCP_KDENLIVE_SOURCE_CACHE`, else `sources` in the work folder. The sheets go there too, never beside the media. |
| Cost | The length needs one ffprobe run; the shots decode the file once, when `shot:n` or `index` first asks; only `index` draws the sheet. |

Stills, titles, colours and generators have no length and no shots. ffmpeg's own scene score is not
used: it scores a cut from green to grey 0.04, under its usual threshold of 0.3.

The examples use a 3-shot test video that the first block writes with `ffmpeg` (red, green, then a
test picture, 1 s each at 25 fps).

```python runnable needs=ffmpeg
import subprocess
from mcp_kdenlive.audio_analysis.decode import tool
parts = ["color=c=#c03030:s=320x180:r=25:d=1", "color=c=#30c030:s=320x180:r=25:d=1", "testsrc2=s=320x180:r=25:d=1"]
args = [tool("ffmpeg"), "-v", "error", "-y"]
for p in parts:
    args += ["-f", "lavfi", "-i", p]
subprocess.run(args + ["-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p",
                       "shots.mp4"], check=True)
print("written")
```

```text output
written
```

## Functions and types in `mcp_kdenlive.sources`

### `index`

```text
index(paths: Any, fps: float | None = None, sheet: bool = True) -> SourceIndex
```

Index `paths` (files, or folders whose media files are taken): see the module docstring. `fps` is the project's rate; lengths and shot frames are counted at it (the file's own rate when None). Never raises: a file that is missing or cannot be read has a problem with a fix line.

```python runnable needs=ffmpeg
from mcp_kdenlive.sources import index, index_text
ix = index(["shots.mp4"], 25, sheet=False)
print(index_text(ix))
```

```text output
shots.mp4
  video 320x180 at 25/1 fps, h264, yuv420p
  length 3.000 s, 75 frames at 25 fps
  3 shot(s): shot:0 at 0 (00:00:00:00), shot:1 at 25 (00:00:01:00), shot:2 at 50 (00:00:02:00)
```

### `index_text`

```text
index_text(ix: SourceIndex) -> str
```

The index as text: one block per file (streams, length, shots with their first frames), then problems.

### `shots`

```text
shots(source: str, fps: float | None = None) -> list[dict] | None
```

The shots of a video file: `{"shot", "start", "end", "seconds"}` each, `start` and `end` (the frame after its last) in frames at `fps` (the file's own rate when None), `seconds` its start time. None for a source without a video stream, or a file that cannot be read.

### `shot_start`

```text
shot_start(source: str, text: Any, fps: float, where: str) -> tuple[int | None, Problem | None]
```

The frame at `fps` where `"shot:n"` (`text`) starts in `source`, or a problem.

```python runnable needs=ffmpeg
from mcp_kdenlive.edit import validate
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "b", "source": "shots.mp4", "track": "V1", "start": 0, "duration": 10, "in": "shot:2"},
                  {"id": "c", "source": "shots.mp4", "track": "V1", "start": 10, "duration": 10, "in": "shot:5"}]}
for p in validate(spec, 25):
    print(p.code, p.where, "|", p.fix)
```

```text output
unknown_shot clips[1] (id 'c').in | Set clips[1] (id 'c').in to one of shot:0 to shot:2 (the contact sheet of index_sources shows each shot).
```

### `source_length`

```text
source_length(source: str, fps: float) -> int | None
```

Frames of a video or sound file at `fps` (the container duration, rounded down); None when unknown.

### `probe`

```text
probe(source: str) -> dict | None
```

Streams and seconds of a file (layer 1, cached); None when it does not exist or cannot be read.

### `find_cuts`

```text
find_cuts(changes: list[float]) -> list[int]
```

Frame numbers that start a new shot, from `changes[i]` (the change from frame i-1 to frame i; `changes[0]` is 0). See the module docstring for the rule.

```python runnable
from mcp_kdenlive.sources import find_cuts
print(find_cuts([0.0] * 10 + [40.0] + [0.0] * 10), find_cuts([0.0] + [30.0] * 20))
```

```text output
[10] []
```

### `cache_dir`

```text
cache_dir() -> Path
```

The folder of the index's JSON files and sheets (see the module docstring).

### `SourceIndex`

```text
SourceIndex(fps: float | None, files: dict[str, SourceInfo]) -> None
```

### `SourceInfo`

```text
SourceInfo(path: str, kind: str | None, seconds: float | None = None, frames: int | None = None, video: dict | None = None, audio: list[dict] = <factory>, shots: list[dict] = <factory>, sheet: str | None = None, problems: list[Problem] = <factory>) -> None
```

What the index knows of one file.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_shot` | sources.py | Set {where}.in to shot:0 for the first shot, shot:1 for the second, and so on. |
| `no_file` | sources.py | Pass the path of a media file that exists. |
| `shot_needs_video` | sources.py | Set {where}.in to frames or a time; only a video file has shots. |
| `shot_unreadable` | sources.py | Check {where}.source; index_sources shows what it can read. |
| `unknown_shot` | sources.py | Set {where}.in to one of shot:0 to shot:{len(found) - 1} (the contact sheet of index_sources shows each shot). |
| `unreadable` | sources.py | Pass another file, or convert this one with ffmpeg. |
