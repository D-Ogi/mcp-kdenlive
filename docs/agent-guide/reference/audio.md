# Reference: audio analysis (`mcp_kdenlive.audio_analysis`)

Tempo, beat grid, onsets and levels of a sound file, as numbers.
Decoding uses `ffmpeg` and `ffprobe` from PATH; the input file is only read.
`spec_context` gives the `context` that makes `beat:<n>` positions resolve on that file.

The examples use a click track that the first block writes with the standard library:
120 bpm, first click at 0.3 s, 8 seconds.

```python runnable
import math, struct, wave

def click_track(path, bpm=120, offset=0.3, seconds=8, rate=44100):
    data = [0.0] * int(seconds * rate)
    t = offset
    while t < seconds:
        i = int(t * rate)
        for k in range(int(0.01 * rate)):
            if i + k < len(data):
                data[i + k] = 0.8 * math.sin(2 * math.pi * 1000 * k / rate) * (1 - k / (0.01 * rate))
        t += 60 / bpm
    with wave.open(path, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(s * 32767)) for s in data))

click_track("click.wav")
print("written")
```

```text output
written
```

## Functions and types in `mcp_kdenlive.audio_analysis`

### `spec_context`

```text
spec_context(path: str | Path, fps: float, bpm: float | None = None, tempo_map=None) -> dict
```

Context for `mcp_kdenlive.edit.apply_edit` so `beat:<n>` resolves on this file.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import spec_context
print(spec_context("click.wav", 25))
```

```text output
{'bpm': 120.185, 'beat_offset': '0.3077s'}
```

### `estimate_tempo`

```text
estimate_tempo(path: str | Path, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None, rate: int = 11025, hop: int = 128) -> TempoEstimate
```

Tempo, confidence, beat 0 offset and half/double candidates of a sound file.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import estimate_tempo
est = estimate_tempo("click.wav")
print(round(est.bpm, 2), round(est.beat_offset, 3), round(est.confidence, 2))
print([(round(c["bpm"], 1), c["relation"]) for c in est.candidates])
```

```text output
120.19 0.308 0.91
[(60.1, 'half'), (240.4, 'double')]
```

### `beat_grid`

```text
beat_grid(bpm: float, beat_offset: float | str, duration: float, fps: float, tempo_map=None) -> list[int]
```

Timeline frames of every beat that starts before `duration` seconds.

```python runnable
from mcp_kdenlive.audio_analysis import beat_grid
print(beat_grid(120, "0.3s", 4, 25))
print(beat_grid(120, "0.3s", 4, 25, [[0, 0], [2, 0.1]]))  # step correction: +0.1 s from 2 s on
```

```text output
[8, 20, 33, 45, 58, 70, 83, 95]
[8, 20, 33, 45, 60, 73, 85, 98]
```

### `beat_markers`

```text
beat_markers(path: str | Path, fps: float, every: int | None = 4, label: str = bar, color: str = Purple, bpm: float | None = None, tempo_map=None, unreliable: str = skip) -> list[dict]
```

Edit spec markers, one per `every` beats: `{"at", "label": "<label> <k>", "color"}`.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import beat_markers
print(beat_markers("click.wav", 25, every=4)[:3])
```

```text output
[{'at': 8, 'label': 'bar 1', 'color': 'Purple'}, {'at': 58, 'label': 'bar 2', 'color': 'Purple'}, {'at': 108, 'label': 'bar 3', 'color': 'Purple'}]
```

### `detect_onsets`

```text
detect_onsets(path: str | Path, rate: int = 11025, hop: int = 128, min_gap: float = 0.05, sensitivity: float = 1.5) -> list[Onset]
```

Onsets of a sound file with time in seconds and strength 0..1.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import detect_onsets
print([round(o.time, 2) for o in detect_onsets("click.wav")][:5])
```

```text output
[0.3, 0.8, 1.29, 1.81, 2.3]
```

### `onset_envelope`

```text
onset_envelope(samples: Sequence[float], rate: int, hop: int = 128, compress: bool = True) -> list[float]
```

Positive rise of frame energy, one value per `hop` samples.

```python runnable
from mcp_kdenlive.audio_analysis import onset_envelope
samples = [0.0] * 1024 + [0.5] * 1024
env = onset_envelope(samples, 11025, hop=256, compress=False)
print(len(env), [round(v, 3) for v in env])
```

```text output
8 [0.0, 0.0, 0.0, 0.0, 2.0, 0.0, 0.0, 0.0]
```

### `decode_mono`

```text
decode_mono(path: str | Path, rate: int | None = 11025) -> tuple[array, int]
```

Return `(samples, rate)`: mono float samples in -1..1 at `rate` Hz (file rate if None).

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import decode_mono
samples, rate = decode_mono("click.wav")
print(len(samples), rate)
```

```text output
88200 11025
```

### `probe`

```text
probe(path: str | Path) -> dict
```

`{"duration": seconds, "sample_rate": int, "channels": int}` of the first audio stream.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import probe
print(probe("click.wav"))
```

```text output
{'duration': 8.0, 'sample_rate': 44100, 'channels': 1}
```

### `loudness`

```text
loudness(path: str | Path) -> Loudness
```

Integrated loudness, loudness range and true peak of a sound file.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import loudness
print(loudness("click.wav"))
```

```text output
Loudness(integrated=-25.7, lra=0.0, true_peak=-2.2)
```

### `check_levels`

```text
check_levels(path: str | Path, target_lufs: float = -14.0, tolerance: float = 1.0, max_true_peak: float = -1.0) -> list[Problem]
```

Level problems of a sound file, each with a fix line that states the gain in dB.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import check_levels
for p in check_levels("click.wav", target_lufs=-14):
    print(p.code, "|", p.fix)
```

```text output
too_quiet | Change the gain of audio 'click.wav' by +11.7 dB (volume effect) to reach -14.0 LUFS; that raises the true peak to 9.5 dBTP, so also add a limiter at -1.0 dBTP.
```

### `peak_time`

```text
peak_time(path: str | Path) -> float
```

Time in seconds of the largest absolute sample over all channels, at the native rate.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import peak_time
print(round(peak_time("click.wav"), 3))
```

```text output
0.3
```

### `hit_start_frame`

```text
hit_start_frame(path: str | Path, event_frame: int, fps: float, lead_frames: int = 0, in_frame: int = 0) -> int
```

Timeline frame where the clip must start so its peak lands on `event_frame + lead_frames`.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import hit_start_frame
# Start frame for the click file so its loudest sample lands on timeline frame 100.
print(hit_start_frame("click.wav", 100, 25))
```

```text output
92
```

### `TempoEstimate`

```text
TempoEstimate(bpm: float, confidence: float, beat_offset: float, candidates: list[dict] = <factory>, duration: float = 0.0) -> None
```

Result of `estimate_tempo`.

### `Onset`

```text
Onset(time: float, strength: float) -> None
```

One onset: time in seconds and strength 0..1 (1 = strongest in the file).

### `Loudness`

```text
Loudness(integrated: float, lra: float, true_peak: float) -> None
```

EBU R128 measurement: integrated LUFS, loudness range LU, true peak dBTP.

### `ToolMissingError`

```text
ToolMissingError(...)
```

Raised when `ffmpeg` or `ffprobe` is not on PATH. The message names the program.

## Functions and types in `mcp_kdenlive.audio_analysis.meter`

### `analyse_meter`

```text
analyse_meter(path: str | Path, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None, rate: int = 11025, hop: int = 128) -> Meter
```

Tempo with the octave rule, beats per bar, bar period and first downbeat of a sound file.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import analyse_meter
m = analyse_meter("click.wav")
print(m.bpm, m.beats_per_bar, m.bar_period, m.downbeat_offset, m.pulse_bpm, m.low_band_evidence)
print([(c["relation"], c["bpm"], c["beats_per_low_band_cycle"]) for c in m.candidates])
```

```text output
120.185 4 1.9969 0.3077 120.185 False
[('half', 60.093, 2.0), ('chosen', 120.185, 4.0), ('double', 240.37, 8.0)]
```

### `tempo_map`

```text
tempo_map(path: str | Path, window: float = 15.0, hop_s: float = 7.5, min_clarity: float = 0.35, max_offset: float = 0.05, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None, rate: int = 11025, hop: int = 128) -> TempoMap
```

Constant grid plus, per window, the pulse's offset from it and a clarity score 0..1.

```python runnable needs=ffmpeg
from mcp_kdenlive.audio_analysis import tempo_map
tm = tempo_map("click.wav", window=4, hop_s=2)
for w in tm.windows:
    print(w.start, w.end, w.offset, w.clarity, w.reliable, w.note)
print(spec_context("click.wav", 25, tempo_map=tm))
```

```text output
0.0 4.0 0.0003 0.945 True 
2.0 6.0 0.0003 0.953 True 
4.0 8.0 0.0003 0.953 True 
6.0 8.0 0.0003 0.953 True 
{'bpm': 120.185, 'beat_offset': '0.3077s', 'beats_per_bar': 4, 'downbeat_offset': '0.3077s', 'beat_corrections': [[0.0, 0.0003], [3.0, 0.0003], [5.0, 0.0003], [6.5, 0.0003]]}
```

### `Meter`

```text
Meter(bpm: float, beats_per_bar: int, bar_period: float, beat_offset: float, downbeat_offset: float, pulse_bpm: float, confidence: float, candidates: list[dict] = <factory>, low_band_repeat: dict = <factory>, low_band_evidence: bool = True, duration: float = 0.0, bar_confidence: float = 0.0, bar_scores: dict = <factory>, note: str = ) -> None
```

Result of `analyse_meter`. Times in seconds.

### `TempoMap`

```text
TempoMap(meter: Meter, windows: list[TempoWindow], min_clarity: float, max_offset: float) -> None
```

Constant grid (`meter`) plus local corrections per window.

### `TempoWindow`

```text
TempoWindow(start: float, end: float, offset: float, clarity: float, reliable: bool, note: str = ) -> None
```

One window of `tempo_map`: offset of the pulse from the constant grid, and clarity.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `silent` | levels.py | Replace the source of {where} with a file that has sound. |
| `too_loud` | levels.py | Change the gain of {where} by {gain:+.1f} dB (volume effect) to reach {target_lufs:.1f} LUFS. |
| `too_quiet` | levels.py | Change the gain of {where} by {gain:+.1f} dB (volume effect) to reach {target_lufs:.1f} LUFS[; that raises the true peak to {new_peak:.1f} dBTP, so also add a limiter at {max_true_peak:.1f} dBTP]. |
| `true_peak_over` | levels.py | After the {gain:+.1f} dB loudness change above, add a limiter at {max_true_peak:.1f} dBTP on {where} (or a further {cut:+.1f} dB). |
| `true_peak_over` | levels.py | Apply only the {gain:+.1f} dB loudness change above; it brings the true peak of {where} to {peak:.1f} dBTP, under the limit. |
| `true_peak_over` | levels.py | Change the gain of {where} by {cut:+.1f} dB, or add a limiter at {max_true_peak:.1f} dBTP. |
| `true_peak_over` | levels.py | {fix} |
