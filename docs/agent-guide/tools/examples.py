"""Page content for build_reference.py: intros, examples and notes per reference page.

Examples print short, stable values. Blocks of one page share a namespace in order.
"""

from __future__ import annotations


def _ease_table() -> str:
    from mcp_kdenlive.edit import EASE_MAP, parse_ease

    rows = ["| Ease name | Same as | MLT type char | Kind |", "|---|---|---|---|"]
    for name, char in EASE_MAP.items():
        e = parse_ease(name)
        same = e.name if e.name != name else ""
        if e.family == "steps":
            kind = "native (discrete hold)"
        elif e.family == "linear":
            kind = "native (linear)"
        elif e.family in ("back", "elastic"):
            kind = "native type, curve differs from GSAP; `exact: true` bakes GSAP's curve"
        else:
            kind = "native"
        shown = "`\\|`" if char == "|" else f"`{char}`" if char else "(none)"
        rows.append(f"| `{name}` | {f'`{same}`' if same else ''} | {shown} | {kind} |")
    native = sorted({c for c in EASE_MAP.values() if c not in ("", "|")})
    forms = [
        ("`steps(n)`, n > 1", "n discrete keys (`|`)", "native keys, one per step"),
        ("`back.<dir>(overshoot)`", "one key per frame", "baked"),
        ("`elastic.<dir>(amplitude, period)`", "one key per frame", "baked"),
        ("`spring(damping_ratio, frequency_hz)`", "one key per frame", "baked"),
        ("`cubic-bezier(x1, y1, x2, y2)`", "one key per frame", "baked"),
    ]
    text = [
        "# Ease table",
        "",
        "Every ease name the `animate` compiler accepts, generated from `EASE_MAP` and `parse_ease`.",
        f"There are {len(native)} eased MLT types (10 families, 3 directions each), plus linear and discrete.",
        "A bare family name means `.out`. `quad`, `cubic`, `quart` and `quint` are `power1` to `power4`.",
        "The default ease is `power1.out`, as in GSAP.",
        "",
        "Kinds:",
        "",
        "- native: the keyframe gets the MLT type char, and the motion stays editable as two keyframes in Kdenlive.",
        "- curve differs: MLT's `back` and `elastic` types have a different shape from GSAP's. "
        "The compiler keeps the native type and adds a `curve_differs` note. "
        "Set `exact: true` on the track to bake GSAP's curve instead.",
        "- baked: one linear key per frame over that segment. It is exact, because MLT samples whole frames, "
        "but it is hard to edit by hand. Each baked segment adds a `baked` note.",
        "",
        "\n".join(rows),
        "",
        "## Forms with parameters",
        "",
        "| Form | Compiles to | Kind |",
        "|---|---|---|",
        *[f"| {a} | {b} | {c} |" for a, b, c in forms],
        "",
        "`steps(1)` is the native discrete type. `none`, `linear` and `power0` are linear (no type char).",
        "Overshooting eases (`back`, `elastic`, `spring` with damping below 1) on `opacity` add an "
        "`overshoot_clipped` note, because MLT limits opacity to 0..1.",
        "",
    ]
    return "\n".join(text)


EDIT_SPEC = {
    "title": "Reference: edit spec (`mcp_kdenlive.edit`)",
    "intro": """
An edit spec is a dict that describes one whole sequence: tracks, clips and markers.
`apply_edit` makes the timeline match it as one unit that `undo_last_apply` undoes.
In Kdenlive the summary says how many undo steps the apply made. `undo_last_apply` undoes only those steps, and refuses (`undo_refused`) when nothing was recorded or the person edited after the apply. An apply with no changes opens no undo group, because opening one deletes the redo steps.
Times are frames (`12`, `"12f"`, `"12"`), seconds (`"4s"`) or timecode (`"00:00:04:00"`).
Seconds become frames with half-up rounding: `floor(seconds * fps + 0.5)`.
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.edit", [
        "apply_edit", "validate", "format_problems", "normalize", "parse_time", "resolve_positions", "beat_frame",
        "describe", "plan", "check_against_current", "MemoryBackend", "TimelineBackend", "ApplyResult", "Operation",
        "Problem", "SpecError", "BackendError", "frame_of", "position_frames", "length_frames", "beat_steps",
        "beats_of", "PositionError"]),
                ("mcp_kdenlive.edit.remap", ["ramp", "compile_remap", "remap_state"])],
    "sources": ["mcp_kdenlive/edit/spec.py", "mcp_kdenlive/edit/positions.py", "mcp_kdenlive/edit/validate.py",
                "mcp_kdenlive/edit/plan.py", "mcp_kdenlive/edit/remap.py"],
    "extra_codes": [
        ("unknown_field", "validate.py", "Rename {where}.{key} to '{nearest valid name}'."),
        ("unknown_field", "validate.py", "Remove {where}.{key}; valid fields are {allowed}."),
    ],
    "notes": {
        "TimelineBackend": "Protocol with `snapshot`, `begin`, `commit`, `rollback`, `add_track`, `insert_clip`, "
                           "`move_clip`, `trim_clip`, `set_speed`, `delete_clip`, `set_animation`, `set_note`, `add_marker` "
                           "and `delete_marker`. `MemoryBackend` implements it.",
        "BackendError": "Raised by a backend when it refuses an operation (overlap, unknown id, no open "
                        "transaction). `apply_edit` rolls back and returns it as an `operation_failed` problem.",
    },
    "examples": {
        "ramp": '''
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
''',
        "compile_remap": '''
from mcp_kdenlive.edit.remap import compile_remap
keys = [{"at": 0, "source": 0.0, "ease": "none"}, {"at": 25, "source": 100.0, "ease": "power2.out"},
        {"at": 50, "source": 110.0, "ease": "none"}]
got = compile_remap({"keys": keys}, 50, 25)
print(got.time_map, got.keys, [round(f, 1) for f in got.source[::10]])
''',
        "remap_state": '''
from mcp_kdenlive.edit.remap import remap_state
print(remap_state({"remap": [{"at": 0, "source": 0}, {"at": 50, "source": 100}], "pitch": True}))
print(remap_state({"in": 12, "animate": [{"property": "speed", "from": 1, "to": 2, "duration": 25}]}))
print(remap_state({}))
''',
        "apply_edit": '''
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
''',
        "validate": '''
from mcp_kdenlive.edit import validate

bad = {"tracks": [{"id": "V1", "kind": "video"}],
       "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V2", "start": 0, "durration": 50}]}
for p in validate(bad, 25):
    print(p.code, "|", p.where, "|", p.fix)
''',
        "format_problems": '''
from mcp_kdenlive.edit import format_problems
print(format_problems(validate(bad, 25)[:1]))
''',
        "normalize": '''
from mcp_kdenlive.edit import normalize
doc = normalize(spec, 25)
print(doc["clips"])
''',
        "parse_time": '''
from mcp_kdenlive.edit import parse_time
print([parse_time(v, 25) for v in (12, "12f", "12", "0.5s", "0.02s", "00:00:01:05")])
''',
        "resolve_positions": '''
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
''',
        "beat_frame": '''
from mcp_kdenlive.edit import beat_frame
print([beat_frame(n, 25, 128, "0.213s") for n in range(6)])
''',
        "describe": '''
from mcp_kdenlive.edit import describe
print(describe(backend)["clips"])
''',
        "plan": '''
from mcp_kdenlive.edit import plan
current = describe(backend)
wanted = normalize({"tracks": [{"id": "V1", "kind": "video"}],
                    "clips": [{"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 0,
                               "duration": "3s"}]}, 25)
for op in plan(current, wanted):
    print(op.kind, op.target, op.args)
''',
        "check_against_current": '''
from mcp_kdenlive.edit import check_against_current
backend.add_manual_clip("hand", "C:/media/hand.mp4", "V1", 200, 50)
wanted = normalize({"tracks": [{"id": "V1", "kind": "video"}],
                    "clips": [{"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 190,
                               "duration": "3s"}]}, 25)
for p in check_against_current(describe(backend), wanted):
    print(p.code, "|", p.fix)
''',
        "MemoryBackend": '''
b2 = MemoryBackend(fps=25)
apply_edit(b2, spec, 25)
print(b2.operation_calls())
''',
        "ApplyResult": '''
r = apply_edit(MemoryBackend(fps=25), bad, 25)
print(r.ok, r.operations, [p.code for p in r.problems])
''',
    },
}

ANIMATE = {
    "title": "Reference: `animate` (motion on a clip)",
    "intro": """
`animate` is a list of tracks on a clip. Each track moves one property.
Properties: `x` and `y` (pixel offsets from the centred position, or `"10%"` of the frame),
`scale` (1 is the full frame, about the frame centre), `rotation` (degrees) and `opacity` (0 to 1).
Times inside `animate` count from the clip start, not from the timeline start.
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.edit", ["compile_transform", "compile_track", "ease_value", "parse_ease", "EASE_MAP",
                                       "CompiledTransform", "CompiledTrack", "AnimateError"])],
    "sources": ["mcp_kdenlive/edit/animate.py"],
    "examples": {
        "compile_transform": '''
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
''',
        "compile_track": '''
from mcp_kdenlive.edit import compile_track
print(compile_track({"property": "level", "keyframes": [
    {"at": 0, "value": 0}, {"at": 10, "value": 1, "ease": "expo.out"},
    {"at": 20, "value": 0.5, "ease": "steps(1)"}]}, 25).animation)
t = compile_track({"property": "opacity", "from": 0, "to": 1, "duration": 4, "ease": "back.out"}, 25, clamped=True)
print(t.animation)
for n in t.notes:
    print(n.code, "|", n.fix)
''',
        "ease_value": '''
from mcp_kdenlive.edit import ease_value
print([round(ease_value("power2.out", t / 4), 4) for t in range(5)])
print(round(ease_value("spring(0.5,2)", 0.5, duration_s=1.0), 4))
''',
        "parse_ease": '''
from mcp_kdenlive.edit import parse_ease
print(parse_ease("cubic"), parse_ease("cubic").native)
try:
    parse_ease("power5.out")
except ValueError as exc:
    print(exc)
''',
        "EASE_MAP": '''
from mcp_kdenlive.edit import EASE_MAP
print(len(EASE_MAP), EASE_MAP["power2.out"], EASE_MAP["bounce.inOut"], repr(EASE_MAP["none"]))
''',
        "AnimateError": '''
from mcp_kdenlive.edit import AnimateError
try:
    compile_track({"property": "x", "keyframes": [{"at": 10, "value": 0}, {"at": 5, "value": 1}]}, 25)
except AnimateError as exc:
    print([(p.code, p.fix) for p in exc.problems])
''',
    },
}

AUDIO = {
    "title": "Reference: audio analysis (`mcp_kdenlive.audio_analysis`)",
    "intro": """
Tempo, beat grid, onsets and levels of a sound file, as numbers.
Decoding uses `ffmpeg` and `ffprobe` from PATH; the input file is only read.
`spec_context` gives the `context` that makes `beat:<n>` positions resolve on that file.
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.audio_analysis", [
        "spec_context", "estimate_tempo", "beat_grid", "beat_markers", "detect_onsets", "onset_envelope",
        "decode_mono", "probe", "loudness", "check_levels", "peak_time", "hit_start_frame", "TempoEstimate",
        "Onset", "Loudness", "ToolMissingError"]),
                ("mcp_kdenlive.audio_analysis.meter", ["analyse_meter", "tempo_map", "Meter", "TempoMap",
                                                       "TempoWindow"])],
    "sources": ["mcp_kdenlive/audio_analysis/rhythm.py", "mcp_kdenlive/audio_analysis/levels.py"],
    "extra_codes": [
        ("too_quiet", "levels.py", "Change the gain of {where} by {gain:+.1f} dB (volume effect) to reach "
         "{target_lufs:.1f} LUFS[; that raises the true peak to {new_peak:.1f} dBTP, so also add a limiter at "
         "{max_true_peak:.1f} dBTP]."),
        ("too_loud", "levels.py", "Change the gain of {where} by {gain:+.1f} dB (volume effect) to reach "
         "{target_lufs:.1f} LUFS."),
        ("true_peak_over", "levels.py", "Apply only the {gain:+.1f} dB loudness change above; it brings the true "
         "peak of {where} to {peak:.1f} dBTP, under the limit."),
        ("true_peak_over", "levels.py", "After the {gain:+.1f} dB loudness change above, add a limiter at "
         "{max_true_peak:.1f} dBTP on {where} (or a further {cut:+.1f} dB)."),
        ("true_peak_over", "levels.py", "Change the gain of {where} by {cut:+.1f} dB, or add a limiter at "
         "{max_true_peak:.1f} dBTP."),
    ],
    "notes": {"ToolMissingError": "Raised when `ffmpeg` or `ffprobe` is not on PATH. The message names the program."},
    "examples": {
        "spec_context": ('''
from mcp_kdenlive.audio_analysis import spec_context
print(spec_context("click.wav", 25))
''', "ffmpeg"),
        "estimate_tempo": ('''
from mcp_kdenlive.audio_analysis import estimate_tempo
est = estimate_tempo("click.wav")
print(round(est.bpm, 2), round(est.beat_offset, 3), round(est.confidence, 2))
print([(round(c["bpm"], 1), c["relation"]) for c in est.candidates])
''', "ffmpeg"),
        "beat_grid": '''
from mcp_kdenlive.audio_analysis import beat_grid
print(beat_grid(120, "0.3s", 4, 25))
print(beat_grid(120, "0.3s", 4, 25, [[0, 0], [2, 0.1]]))  # step correction: +0.1 s from 2 s on
''',
        "analyse_meter": ('''
from mcp_kdenlive.audio_analysis import analyse_meter
m = analyse_meter("click.wav")
print(m.bpm, m.beats_per_bar, m.bar_period, m.downbeat_offset, m.pulse_bpm, m.low_band_evidence)
print([(c["relation"], c["bpm"], c["beats_per_low_band_cycle"]) for c in m.candidates])
''', "ffmpeg"),
        "tempo_map": ('''
from mcp_kdenlive.audio_analysis import tempo_map
tm = tempo_map("click.wav", window=4, hop_s=2)
for w in tm.windows:
    print(w.start, w.end, w.offset, w.clarity, w.reliable, w.note)
print(spec_context("click.wav", 25, tempo_map=tm))
''', "ffmpeg"),
        "beat_markers": ('''
from mcp_kdenlive.audio_analysis import beat_markers
print(beat_markers("click.wav", 25, every=4)[:3])
''', "ffmpeg"),
        "detect_onsets": ('''
from mcp_kdenlive.audio_analysis import detect_onsets
print([round(o.time, 2) for o in detect_onsets("click.wav")][:5])
''', "ffmpeg"),
        "onset_envelope": '''
from mcp_kdenlive.audio_analysis import onset_envelope
samples = [0.0] * 1024 + [0.5] * 1024
env = onset_envelope(samples, 11025, hop=256, compress=False)
print(len(env), [round(v, 3) for v in env])
''',
        "decode_mono": ('''
from mcp_kdenlive.audio_analysis import decode_mono
samples, rate = decode_mono("click.wav")
print(len(samples), rate)
''', "ffmpeg"),
        "probe": ('''
from mcp_kdenlive.audio_analysis import probe
print(probe("click.wav"))
''', "ffmpeg"),
        "loudness": ('''
from mcp_kdenlive.audio_analysis import loudness
print(loudness("click.wav"))
''', "ffmpeg"),
        "check_levels": ('''
from mcp_kdenlive.audio_analysis import check_levels
for p in check_levels("click.wav", target_lufs=-14):
    print(p.code, "|", p.fix)
''', "ffmpeg"),
        "peak_time": ('''
from mcp_kdenlive.audio_analysis import peak_time
print(round(peak_time("click.wav"), 3))
''', "ffmpeg"),
        "hit_start_frame": ('''
from mcp_kdenlive.audio_analysis import hit_start_frame
# Start frame for the click file so its loudest sample lands on timeline frame 100.
print(hit_start_frame("click.wav", 100, 25))
''', "ffmpeg"),
    },
}

SHADERS = {
    "title": "Reference: Shadertoy shaders (`mcp_kdenlive.shaders`)",
    "intro": """
`convert_shadertoy` turns Shadertoy code (`void mainImage(out vec4 fragColor, in vec2 fragCoord)`) into a
libplacebo hook for MLT's `placebo.shader` filter and a Kdenlive effect descriptor.
Mapped: `iResolution`, `iTime`, `iFrame`, `iChannel0` (the clip's own picture, only through
`texture(iChannel0, uv)`), `iChannelResolution[0]`.
Not mapped: `iMouse`, `iChannel1` to `iChannel3`, `iDate`, `iSampleRate`, `iTimeDelta`, `iFrameRate`,
`iChannelTime`; each gives a problem with a fix line.
""",
    "before": ["""
## Rules

- The adapter flips y. Shadertoy's `fragCoord` has y = 0 at the bottom, libplacebo's at the top.
- Inside the filter, colour is premultiplied by alpha. The adapter un-premultiplies `texture(iChannel0, ...)`
  and premultiplies the result, so your shader code sees straight colour, as on Shadertoy.
- `alpha="keep"` keeps the clip's alpha, `"opaque"` writes alpha 1, `"shader"` uses `fragColor.a`.
- `iTime` and `iFrame` need no keyframes: the filter sets them from the frame position, so a render is
  the same every time. They are not controls in the descriptor, because a control with default 0 would
  freeze time. Pass `time=` (and `frame=`) to `melt_args` only to remap time: slow motion, reverse, freeze.
- Colour values: `"#00ff80"` or `[0, 255, 128]` for a constant; `[{"at": 0, "value": "#ff0000"},
  {"at": 50, "value": "#0000ff"}]` (frames from the filter start) for an animated colour.
- A GLSL error does not stop a render. Run `compile_check(effect)`: it renders one frame with melt and
  returns each glslang error on your own source line, with a fix line.
- User params: `{"name", "type": "float" | "color" | "bool", "min", "max", "default", "label"}`.
  Use them in the code as plain names. A `color` param is a `vec3` in 0..1 in your code and three
  `<name>_r/_g/_b` params (0-255) in the filter. Its `default` is `"#RRGGBB"` or `[R, G, B]`.

## Generators

`generator_clip(name_or_effect, id, track, start, duration, params=None, out_dir=None, frame_size=...)`
(or `end=` in place of `duration`: any position, such as `end="beat:22"`) returns an edit-spec clip whose picture a shader draws: the colour clip `"color:#000000"` as the source
and a `placebo.shader` effect that ignores it. Kdenlive makes a colour clip in the bin (`create_color_clip`),
or, for a client without that call, imports a black PNG at the frame size; the preview uses MLT's colour
producer. A colour fills any frame, so `reframe` leaves it. Files go to `out_dir` (default `MCP_KDENLIVE_GENERATORS` or `~/.mcp_kdenlive/generators`);
keep them as long as the project.
When the Kdenlive client has `install_effect`, an apply puts a library generator on the clip as the
Kdenlive effect `gen.<name>` (installed once, not an undo step). It is in Kdenlive's effect list with its
controls, and the project holds the shader text, so it opens after a restart. A colour with keys keeps the
`placebo.shader` form. `describe` and the spec still say `placebo.shader`. `install_library(client)`
installs all of them at once, so they are in the effect list before any apply.

| Name | Kind | Params (default) |
|---|---|---|
| `gradient_drift` | background | `color_a`, `color_b`, `color_c`, `angle` (0.6 rad), `scale` (1.2), `period` (12 s) |
| `soft_noise` | background | `color_a`, `color_b`, `scale` (3), `period` (10 s) |
| `dots_grid` | background | `background`, `dots`, `cells` (18 across the height), `size` (0.3 of a cell), `period` (6 s) |
| `film_grain` | overlay, alpha | `amount` (0.12), `size` (1.5 px), `period` (4 s) |
| `vignette` | overlay, alpha | `color` (black), `amount` (0.6), `radius` (0.85), `softness` (0.45), `roundness` (0) |
| `light_sweep` | overlay, alpha | `color`, `angle` (0.35 rad), `width` (0.08), `intensity` (0.5), `period` (3 s) |

`period` is in seconds: the picture at `period` equals the picture at 0, so a clip of that length (or a
whole multiple) loops. Put an overlay on a track above the picture. Your own shader works too: pass a
written `ShaderEffect` with `alpha="opaque"` (or `"shader"` for an overlay) or a `.hook` path.
"""],
    "modules": [("mcp_kdenlive.shaders", ["convert_shadertoy", "check_source", "melt_args", "param_properties",
                                          "color_properties", "compile_check", "time_animation", "frame_animation", "ShaderEffect", "ALPHA_MODES",
                                          "Properties", "MeltArgs", "generator_clip", "library_effect", "LIBRARY",
                                          "Generator", "base_picture"])],
    "sources": ["mcp_kdenlive/shaders/shadertoy.py", "mcp_kdenlive/shaders/library.py"],
    "examples": {
        "convert_shadertoy": '''
from mcp_kdenlive.shaders import convert_shadertoy
source = """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 uv = fragCoord / iResolution.xy;
    vec3 c = texture(iChannel0, uv).rgb;
    fragColor = vec4(mix(c, tint, amount * (0.5 + 0.5 * sin(iTime))), 1.0);
}
"""
params = [{"name": "amount", "type": "float", "min": 0, "max": 1, "default": 0.5, "label": "Amount"},
          {"name": "tint", "type": "color", "default": [255, 80, 0]}]
effect = convert_shadertoy(source, "pulse_tint", params)
print(effect.ok, effect.uses_time, effect.descriptor["effectId"])
print([p["name"] for p in effect.descriptor["params"]])
print([line for line in effect.hook_text.splitlines() if line.startswith("//!PARAM")])
hook_path, json_path = effect.write("shaders")
print(hook_path.name, json_path.name)
''',
        "check_source": '''
from mcp_kdenlive.shaders import check_source
for p in check_source("void main() { gl_FragColor = vec4(iMouse.x); }"):
    print(p.code, "|", p.fix)
''',
        "melt_args": '''
from mcp_kdenlive.shaders import melt_args
args = melt_args(effect, values={"amount": "0=0;49=1"})
print([a if not a.startswith("shader_path=") else "shader_path=<...>/pulse_tint.hook" for a in args])
''',
        "param_properties": '''
from mcp_kdenlive.shaders import param_properties, time_animation
print(param_properties(effect, values={"tint": "#0080ff"}))
print(param_properties(effect, values={"amount": 0.2}, time=time_animation(50, 50)))  # half speed at 25 fps
''',
        "color_properties": '''
from mcp_kdenlive.shaders import color_properties
print(color_properties("tint", [{"at": 0, "value": "#ff0000"}, {"at": 50, "value": [0, 0, 255]}]))
''',
        "compile_check": '''
from mcp_kdenlive.shaders import compile_check
broken = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) {\\n"
                           "    fragColor = vec4(vec3(glow), 1.0);\\n}", "broken")
for p in compile_check(broken):
    print(p.code, "|", p.where, "|", p.message, "|", p.fix)
print(compile_check(effect))
''',
        "time_animation": '''
from mcp_kdenlive.shaders import time_animation
print(time_animation(50, 25), time_animation(100, 29.97))
''',
        "frame_animation": '''
from mcp_kdenlive.shaders import frame_animation
print(frame_animation(50))
''',
        "ALPHA_MODES": '''
from mcp_kdenlive.shaders import ALPHA_MODES
print(ALPHA_MODES)
''',
    },
    "after": ["""
## Rendering a converted shader with melt

```python runnable needs=melt
import os, subprocess
from pathlib import Path
from PIL import Image
melt = Path(os.environ.get("MELT_BIN", r"F:\\CraftRoot\\bin\\melt.exe"))
Path("p320.txt").write_text("width=320\\nheight=180\\nframe_rate_num=25\\nframe_rate_den=1\\nprogressive=1\\n"
                            "sample_aspect_num=1\\nsample_aspect_den=1\\ndisplay_aspect_num=16\\n"
                            "display_aspect_den=9\\ncolorspace=709\\n")
grey = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) {\\n"
                         "    fragColor = vec4(vec3(0.5), 1.0);\\n}", "grey", alpha="opaque")
grey.write("shaders")
env = dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"])
subprocess.run([str(melt), "-profile", "p320.txt", "color:0xffffffff", "out=0", *melt_args(grey),
                "-consumer", "avformat:grey%03d.png", "vcodec=png", "pix_fmt=rgba",
                "mlt_image_format=rgba"],
               env=env, capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
print(Image.open("grey001.png").convert("RGBA").getpixel((160, 90)))
```

## Known limits

- Kdenlive loads only `ae_*.json` descriptors today, so a `gen.<name>` descriptor is not listed in Kdenlive yet.
- A GLSL error does not stop the render: the filter passes the picture through unchanged and melt exits 0.
  `compile_check` reads the glslang message from melt's log.
- The filter has one input texture: no `iChannel1` to `iChannel3`, no multipass, no previous frame, no audio.
- Two-input transitions need a new MLT transition (see `mcp_kdenlive/shaders/TRANSITIONS.md`).
"""],
}

CHECKS = {
    "title": "Reference: checks (`mcp_kdenlive.checks`)",
    "intro": """
Checks that replace watching the film.
`check_motion` tests motion assertions on the edit spec without rendering.
`check_render` and `check_against_spec` measure a rendered file with `ffprobe` and `ffmpeg`.
Every failure is a problem with a fix line.
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.checks", ["check_motion", "sample_clip", "find_gaps", "check_render",
                                         "check_against_spec", "probe", "detect", "Sample", "KINDS",
                                         "EXPECT_KEYS", "preflight", "preflight_text", "PreflightResult", "capabilities",
                                         "Capabilities", "review", "review_text", "key_frames", "Review"])],
    "sources": ["mcp_kdenlive/checks/motion.py", "mcp_kdenlive/checks/technical.py",
                "mcp_kdenlive/checks/preflight.py", "mcp_kdenlive/checks/capabilities.py",
                "mcp_kdenlive/checks/review.py",
                "mcp_kdenlive/checks/kdenlive_render.py"],
    "examples": {
        "check_motion": '''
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
''',
        "sample_clip": '''
from mcp_kdenlive.checks import sample_clip
samples = sample_clip(spec, "title", 25)
print(len(samples), samples[0], samples[12].opacity)
''',
        "find_gaps": '''
from mcp_kdenlive.checks import find_gaps
gappy = {"tracks": [{"id": "V1", "kind": "video"}],
         "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 25},
                   {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 50, "duration": 25}]}
print(find_gaps(gappy, 25))
''',
        "check_render": ('''
import subprocess
subprocess.run(["ffmpeg", "-v", "error", "-y", "-filter_complex",
                "testsrc2=s=160x90:r=25:d=1[a];color=black:s=160x90:r=25:d=1[b];testsrc2=s=160x90:r=25:d=1[c];"
                "[a][b][c]concat=n=3:v=1:a=0", "-c:v", "libx264", "-pix_fmt", "yuv420p", "gap.mp4"], check=True)
from mcp_kdenlive.checks import check_render
for p in check_render("gap.mp4", {"width": 160, "fps": 25, "frames": 75, "audio": True, "max_black_run": 5}):
    print(p.code, "|", p.message, "|", p.fix)
''', "ffmpeg"),
        "check_against_spec": ('''
from mcp_kdenlive.checks import check_against_spec
print(check_against_spec("gap.mp4", gappy, 25))
filled = {**gappy, "clips": gappy["clips"] + [
    {"id": "mid", "source": "C:/media/mid.mp4", "track": "V1", "start": 25, "duration": 25}]}
for p in check_against_spec("gap.mp4", filled, 25):
    print(p.code, "|", p.message)
''', "ffmpeg"),
        "probe": ('''
from mcp_kdenlive.checks import probe
info = probe("gap.mp4")
print({k: info[k] for k in ("width", "height", "fps", "frames", "pix_fmt", "alpha", "audio")})
''', "ffmpeg"),
        "detect": ('''
from mcp_kdenlive.checks import detect
print(detect("gap.mp4"))
''', "ffmpeg"),
        "KINDS": '''
from mcp_kdenlive.checks import KINDS
print(list(KINDS))
''',
        "EXPECT_KEYS": '''
from mcp_kdenlive.checks import EXPECT_KEYS
print(EXPECT_KEYS)
''',
    },
}

TEXT = {
    "title": "Reference: text fitting (`mcp_kdenlive.text`)",
    "intro": """
Measure title text before it goes into Kdenlive: find an installed font, measure, fit a size, wrap,
and check against title-safe and the font's glyphs. Sizes are pixels per em (Qt `setPixelSize`).
A missing font is a `font_missing` problem with three close families in the fix line. Only `find_font`
and `content_box` raise `FontNotFoundError` (its `.problem` is that problem); `measure` (result
`.problems`), `fit_size`, `wrap` (result `.problems`) and `check_text` return it and never raise.
The numbers come from FreeType through Pillow. Kdenlive's titler draws with Qt, so they are estimates;
the difference to Qt is not measured yet.
""",
    "modules": [("mcp_kdenlive.text", ["find_font", "measure", "fit_size", "wrap", "check_text", "missing_glyphs",
                                       "installed_faces", "content_box", "FontFace", "Measurement",
                                       "FitResult", "Wrapped", "FontNotFoundError"])],
    "sources": ["mcp_kdenlive/text/fit.py"],
    "examples": {
        "find_font": '''
from mcp_kdenlive.text import find_font, FontNotFoundError
face = find_font("Arial", weight=700)
print(face.family, face.style, face.weight)
try:
    find_font("Ariel")
except FontNotFoundError as exc:
    print(exc.problem.fix)
''',
        "measure": '''
from mcp_kdenlive.text import measure
m = measure("NIGHT DRIVE\\nZażółć Nova", "Arial", 120)
print(round(m.width, 1), m.height, [round(line.advance, 1) for line in m.lines])
''',
        "fit_size": '''
from mcp_kdenlive.text import fit_size
fit = fit_size("NIGHT DRIVE", "Arial", 1536)
print(round(fit.size_px, 2), round(fit.width, 2))
''',
        "wrap": '''
from mcp_kdenlive.text import wrap
print(wrap("The city lights were burning bright along the empty road", "Arial", 96, 1536))
''',
        "content_box": '''
from mcp_kdenlive.text import content_box
print(content_box("Sample Name", "Arial", 72, (1920, 1080)))
print(content_box("Sample Name", "Arial", 72, (1920, 1080), align="left", anchor_y=0.85))
''',
        "check_text": '''
from mcp_kdenlive.text import check_text
for p in check_text("Zażółć gęślą jaźń, night drive ✈", "Arial", 140, (1920, 1080)):
    print(p.code, "|", p.message, "|", p.fix)
''',
        "missing_glyphs": '''
from mcp_kdenlive.text import missing_glyphs
print(missing_glyphs("ąęłńóśźż ✈", find_font("Arial")))
''',
        "installed_faces": '''
from mcp_kdenlive.text import installed_faces
print(any(f.family == "Segoe UI" for f in installed_faces()))
''',
    },
}

COMPONENTS = {
    "title": "Reference: components (`mcp_kdenlive.edit.components`)",
    "intro": """
A component is a reusable piece of an edit spec with declared variables, for example a lower third.
You mount it in `clips` with values; `expand` turns each mount into ordinary clips before anything else runs.
`validate`, `normalize`, `apply_edit`, `plan` and `check_motion` expand mounts for you and take a `library` keyword.
There is no expression language: a value is a whole variable, `${name}` inside a string, or a sum of times.
""",
    "before": ["""
## Component fields

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Name used by mounts. |
| `variables` | no | List of `{id, type, default, ...}`. A variable without `default` is required. |
| `duration` | no | Time value (may use variables). The built-in `${duration}` is the mount's duration. |
| `tracks` | yes | Track roles, such as `["bar", "text"]`. Clips name a role in `track`. |
| `clips` | yes | Clips, `each` clips and nested mounts. Ids, `after:`/`with:` anchors and `prev` are local. |
| `markers` | no | Markers; `at` is local like a clip start. |
| `assertions` | no | Motion assertions in local terms; `check_motion` checks them for every mount. |
| `description` | no | One line for `list_components`. |

## Variable types

| Type | Limits | Value |
|---|---|---|
| `string` | `maxLength` | Text. |
| `number` | `min`, `max`, `step` | A number; `step` counts from `min` (or 0). |
| `color` | | `"#RRGGBB"` or `"#RRGGBBAA"`. |
| `boolean` | | `true` or `false`. |
| `enum` | `options` (required) | One of the options. |
| `time` | `min`, `max` (times) | A time value, such as `"2s"`. |
| `path` | | A file path. |
| `list` | `item` (a type, required), `minItems`, `maxItems` | Used by `each` clips. |

## References and time sums

| Write | Gives |
|---|---|
| `{"var": "side"}` | The value as it is, in place of any JSON value. |
| `{"var": "side", "map": {"left": -600, "right": 600}}` | The map entry for the value (`"true"`/`"false"` for booleans, `"null"` for an optional variable the mount does not give); `"*"` is the entry for any value without its own. |
| `{"var": "frame_width", "times": 0.0625, "plus": 10}` | A number variable times `times` plus `plus` (both optional), rounded to 3 decimals. `frame_width` and `frame_height` are built in: the spec's `frame_size`, else 1920 x 1080. |
| `"default": null` in a variable | The variable is optional: its value is null when the mount does not give it. |
| `"${name}"` | The value as it is (same as `{"var"}`). |
| `"Hello ${name}"` | The value as text inside the string. |
| `"0.5s+${hold}-2f"` | In `duration`, `in`, a local `start` and `animate` times: exact seconds summed, then rounded to frames once. |

## Mounts and positions

A mount is a `clips` entry: `{"component", "id", "start", "tracks": {role: track id}, "values", "duration"}`.

| Inside the component | Becomes |
|---|---|
| clip id `bar` | `<mount>.bar` (nested: `<mount>.<inner>.bar`) |
| `"start": "0.4s"` | `with:<mount>+10f` (counts from the mount start) |
| `"start": "after:bar+2f"` | `after:<mount>.bar+2f` |
| `"start": "beat:4"` | `beat:<k+4>` when the mount starts at `beat:<k>`; otherwise a problem |
| `each` over a list, no `beats` | `<id>0`, `<id>1`, ...: the first at the clip's start, each next one `after:` the one before |
| `each` with `"beats": n` | clip `i` starts on local beat `start + i*n` and lasts until the next one; needs `context` |

Outside the mount, `with:<mount>` is its start, `after:<mount>` its end, and `after:prev` after a mount means the mount.
In motion assertions a mount id works as a clip id (see `checks.md`).
Each produced clip keeps a `from` note (`component`, `mount`, `values`, `start`, `tracks`, `clip`).
`apply_edit` stores it with `set_note`, and `describe` returns it, so `fold` can put the mount back.
For a component defined in the spec's own `components`, the first clip's note also keeps the definition
(`definitions`), so `describe` output folds without passing the components again. `fold` handles each mount
on its own: a mount whose component is not available stays expanded with `cannot_fold`, and its fix line
says to pass `fold(spec, components=[...])` or `library=...`.
Problems inside a mount name it as `mount 'lt' (component 'lower_third', clip 'text')`.

## Library

Lookup order: the spec's own `components`, then `library` (a folder of `*.json`, a list of folders,
or a list of component dicts), then the built-in folder `mcp_kdenlive/edit/library`:
`title_card` (entrance, hold, exit), `lower_third` (bar and text, staggered) and
`beat_montage` (shots cut on consecutive beats).

### The bar of `lower_third`

As it comes, the bar needs no file: it is a colour clip (`color:` and `bar_color`, default
`#1d3557`) with a rect `mask` that leaves a box in the lower left, sized for the spec's frame size:
x 6.25 % and width 52 % of the frame width, y 76.85 % and height 12 % of the frame height (120, 830,
998, 130 at 1920x1080). The mask's `x` slides in from `side` (by 31.25 % of the frame width), so the
bar slides although the colour clip itself stays; in Kdenlive it is the clip's Rect mask effect, editable
in the effect panel. The motion checks, `key_frames` and `landing_frames` read the clip's transform
only: for them this bar does not move (no fastest move; its landing is the start of the fade-out).
The size comes from the project's frame size, else the spec's `frame_size`, else 1920 x 1080.

`bar_source` gives a picture in its place (then there is no mask, and the clip itself slides 600 px). A
picture clip is scaled to fit the frame and centred, like every picture in a spec. So `bar_source` must
be a picture of the frame size (1920x1080 for a 1080p spec), transparent except the bar, with the bar
drawn where it must show: for example lower left, x 120 to 1120 and y 830 to 960. A bar picture of the
bar's own size (1000x130) is stretched to the full width in the middle of the frame.

`text_source` is a title made with `title_clip(..., box=(x, y, w, h))` with the box inside the bar, for
example `box=(160, 850, 920, 90)` at 1920x1080. The bar and the text slide in from `side` by different
amounts (the bar 480 or 600 px, the text 40 px), so they line up only when both have settled, 0.45 s
after the mount starts.
"""],
    "modules": [("mcp_kdenlive.edit", ["expand", "fold", "check_component", "list_components"])],
    "sources": ["mcp_kdenlive/edit/components.py"],
    "examples": {
        "expand": '''
from mcp_kdenlive.edit import expand, normalize

FPS = 25
context = {"bpm": 120, "beat_offset": 0}
spec = {
    "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "V3", "kind": "video"}],
    "clips": [
        {"component": "beat_montage", "id": "cuts", "start": "beat:0", "tracks": {"main": "V1"},
         "values": {"sources": ["C:/media/a.mp4", "C:/media/b.mp4"], "beats_per_shot": 4}},
        {"component": "lower_third", "id": "lt", "start": "with:cuts+1s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": "C:/media/name.kdenlivetitle", "side": "right"}, "duration": "3s"},
        {"id": "end", "source": "C:/media/end.png", "track": "V1", "start": "after:cuts", "duration": "1s"},
    ],
}
expanded, problems = expand(spec, fps=FPS, context=context)
print(problems)
for c in expanded["clips"]:
    print(c["id"], c["track"], c["start"], c["duration"])
print({c["id"]: c["start"] for c in normalize(spec, FPS, context)["clips"]})
''',
        "fold": '''
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, fold

backend = MemoryBackend(fps=FPS)
print(apply_edit(backend, spec, FPS, context).summary)
folded, problems = fold(describe(backend), context=context)
print([c.get("component", c["id"]) for c in folded["clips"]], problems)
backend.begin("by hand")
backend.move_clip("lt.text", "V3", 40)
backend.commit()
folded, problems = fold(describe(backend), context=context)
print(problems[0].message)
''',
        "check_component": '''
from mcp_kdenlive.edit import check_component

card = {"id": "card", "variables": [{"id": "src", "type": "path"},
                                    {"id": "hold", "type": "time", "default": "30s", "max": "10s"}],
        "duration": "1s", "tracks": ["v"],
        "clips": [{"id": "c", "source": "${src}", "track": "v", "start": 0, "duration": "${hold}"},
                  {"id": "d", "source": "${dst}", "track": "v", "start": "after:x", "duration": 5}]}
for p in check_component(card):
    print(p.code, "|", p.fix)
''',
        "list_components": '''
from mcp_kdenlive.edit import list_components
for c in list_components():
    print(c["id"], c["tracks"], c["duration"], [(v["id"], v["type"], v["default"]) for v in c["variables"]])
''',
    },
}

CAPTIONS = {
    "title": "Reference: captions (`mcp_kdenlive.captions`)",
    "intro": """
Captions as data (plan item M5). Start from word timings (`[{"word", "start", "end"}]` in seconds, for
example from a speech recogniser), an SRT or WebVTT file, or plain lines with a start and an end. Group
the words into captions, check them, then write a file or place them on the timeline.

What works today, with no running Kdenlive: grouping, SRT and ASS files (ASS with a karaoke highlight),
the checks, the per-word highlight frames, title files with edit-spec clips. What needs the live program
and has not run yet: `import_subtitle` of the SRT text and `add_subtitle` of the events
(`docs/agent-guide/LIVE_TEST.md`). Speech recognition itself is not here: Kdenlive's own dialog
(`speech_recognition` in the client) or any tool that writes word timings.

Reading speed counts the characters of the caption, spaces included and line breaks not, per second of
caption. A word longer than `max_chars` is never split; `check_captions` reports it with `too_wide`
when it does not fit title-safe.
""",
    "modules": [("mcp_kdenlive.captions", ["group_words", "check_captions", "captions_to_srt", "captions_to_ass",
                                           "word_highlights", "caption_spec", "parse_srt", "parse_vtt",
                                           "load_captions", "lines_to_captions", "spread_words", "wrap_words",
                                           "frame_range", "seconds", "Caption"])],
    "sources": ["mcp_kdenlive/captions/core.py"],
    "examples": {
        "group_words": '''
from mcp_kdenlive.captions import group_words
words, t = [], 0.5
for w in "Wszędzie wokół mnie znajome twarze, zniszczone miejsca. Jasne i wcześnie.".split():
    words.append({"word": w, "start": round(t, 2), "end": round(t + 0.07 * len(w), 2)})
    t += 0.07 * len(w) + 0.05
for c in group_words(words):
    print(c.start, c.end, c.lines)
''',
        "check_captions": '''
from mcp_kdenlive.captions import check_captions, lines_to_captions
caps = lines_to_captions([{"text": "Zażółć gęślą jaźń, szybko i bez przerwy", "start": 0, "end": "1.5s"}])
for p in check_captions(caps, 25, (1920, 1080), "Arial", 64):
    print(p.code, "|", p.message, "|", p.fix)
''',
        "captions_to_srt": '''
from mcp_kdenlive.captions import captions_to_srt, lines_to_captions
print(captions_to_srt(lines_to_captions([(1, 2.5, "Cześć,\\nświecie")])))
''',
        "word_highlights": '''
from mcp_kdenlive.captions import lines_to_captions, word_highlights
[cap] = lines_to_captions([(1, 3, "night drive everywhere")])
for w in word_highlights(cap, 25):
    print(w)
''',
        "caption_spec": '''
from mcp_kdenlive.captions import caption_spec, lines_to_captions
caps = lines_to_captions([(1, 2.5, "Cześć"), (3, 4, "świecie")])
print(caption_spec(caps, 25)["events"])
''',
    },
}

SHEETS = {
    "title": "Reference: contact sheets (`mcp_kdenlive.checks.sheets`)",
    "intro": """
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
""",
    "before": ["""
The examples use a 2-second test video that the first block writes with `ffmpeg` (`testsrc2`, 25 fps).

```python runnable needs=ffmpeg
import subprocess
from mcp_kdenlive.audio_analysis.decode import tool
subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=s=320x180:r=25:d=2",
                "-pix_fmt", "yuv420p", "demo.mp4"], check=True)
print("written")
```
"""],
    "modules": [("mcp_kdenlive.checks.sheets", ["contact_sheet", "cut_sheet", "motion_strip", "beat_sheet",
                                                "compare_sheet", "Sheet", "SheetError", "timecode"])],
    "sources": ["mcp_kdenlive/checks/sheets.py"],
    "examples": {
        "contact_sheet": ("""
from mcp_kdenlive.checks import contact_sheet
sheet = contact_sheet("demo.mp4", count=6, columns=3, out_dir="sheets")
print(sheet.path, sheet.frames)
print(sheet.summary)
""", "ffmpeg"),
        "cut_sheet": ("""
from mcp_kdenlive.checks import cut_sheet
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 20},
                  {"id": "b", "source": "b.mp4", "track": "V1", "start": 20, "duration": 30}]}
sheet = cut_sheet("demo.mp4", spec, 25, out_dir="sheets")
print(sheet.summary, [c["label"] for c in sheet.cells])
""", "ffmpeg"),
        "motion_strip": ("""
from mcp_kdenlive.checks import motion_strip
sheet = motion_strip("demo.mp4", 0, "1s", count=5, crop=(80, 40, 160, 100), out_dir="sheets")
print(sheet.summary)
""", "ffmpeg"),
        "beat_sheet": ("""
from mcp_kdenlive.checks import beat_sheet
sheet = beat_sheet("demo.mp4", {"bpm": 120, "beat_offset": 0}, 25, [1, 2, 3], out_dir="sheets")
print(sheet.frames, sheet.values)
""", "ffmpeg"),
        "compare_sheet": ("""
from mcp_kdenlive.checks import compare_sheet
sheet = compare_sheet("demo.mp4", "demo.mp4", [0, 25], out_dir="sheets")
print(sheet.values, sheet.summary)
""", "ffmpeg"),
    },
}

VECTOR = {
    "title": "Reference: vector clips (`mcp_kdenlive.vector`)",
    "intro": """
Shapes, line drawings, charts and animated icons written as data (plan item L8). A scene compiles to a
Lottie `.json` file; MLT's `glaxnimate` producer renders it with alpha, and a person can open it in
Glaxnimate from Kdenlive to edit it. In the edit spec such a file is a normal clip on a video track:
`vector_clip` writes the file and returns the clip with its duration and its `content` box.

What the producer does (measured with melt on 2026-12-07, 320x180, pixels read back): bezier ease
handles, hold keys, trim paths, rounded rectangles, group transforms and straight alpha render as
Lottie defines them. A Lottie at another frame rate maps by time; a scene larger than the project
frame is scaled to fit, so make the scene the project size. Text layers render but ignore their
alignment, so text is not drawn in vector files: use Kdenlive titles (`bar_chart` gives
`label_boxes` for them).

Scene format:

```text
{"size": [w, h], "fps": 25, "duration": "2s", "layers": [layer, ...]}      layers bottom first
layer: {"type": "rect" | "ellipse" | "path" | "line" | "polygon" | "group", "id",
        "x", "y", "w", "h", "radius"          rect and ellipse: box with its top-left corner
        "d" or "points" (+ "closed")          path; "points" for line and polygon
        "layers"                              group
        "fill", "stroke", "stroke_width", "cap", "join", "opacity", "rotation", "scale",
        "origin": [0.5, 0.5]                  pivot of scale and rotation, fractions of the box
        "trim": [start, end]                  part of the outline drawn, 0..1
        "animate": [track, ...]}              as in edit.animate; times from the scene start
```

Animated properties: `x`, `y` (pixels added to the layer's place), `scale`, `scale_x`, `scale_y`,
`rotation` (degrees), `opacity`, `trim_start`, `trim_end` (0..1). Eases: `cubic-bezier` is exact,
`steps(n)` becomes hold keys, other eases use the closest bezier when it is within 1 unit (pixel,
degree, percent) or 1 % of the change; otherwise the segment is baked to one key per frame and
`write` returns a `baked` note. `power1` and `power2` in and out, `back.out` and `circ.out` fit
exactly or almost; `elastic`, `bounce` and springs are baked.
""",
    "modules": [("mcp_kdenlive.vector", ["line_draw", "bar_chart", "progress_ring", "underline", "box_reveal",
                                         "arrow", "write", "to_lottie", "check_vector", "from_svg", "vector_clip",
                                         "render_check", "fit_bezier", "content_box", "is_vector_source",
                                         "VectorFile", "RenderCheck", "VectorError"])],
    "sources": ["mcp_kdenlive/vector/lottie.py", "mcp_kdenlive/vector/render.py"],
    "examples": {
        "line_draw": """
from mcp_kdenlive.vector import line_draw, write
scene = line_draw("M 200 800 C 600 200 1300 200 1720 800", duration="1.2s", ease="power2.inOut")
vf = write(scene, "out/swoosh.json")
print(vf.path, vf.duration, vf.content, vf.notes)
""",
        "bar_chart": """
from mcp_kdenlive.vector import bar_chart
scene = bar_chart([12, 30, 21, 44], labels=["Q1", "Q2", "Q3", "Q4"])
print(scene["duration"], [l["id"] for l in scene["layers"]])
print(scene["label_boxes"][0])
""",
        "to_lottie": """
from mcp_kdenlive.vector import to_lottie
scene = {"size": [1920, 1080], "fps": 25, "duration": "1s", "layers": [
    {"type": "ellipse", "id": "dot", "x": 910, "y": 490, "w": 100, "h": 100, "fill": "#e15759",
     "animate": [{"property": "scale", "from": 0, "to": 1, "duration": "0.5s", "ease": "back.out"}]}]}
notes = []
doc = to_lottie(scene, notes)
print(doc["op"], doc["layers"][0]["ks"]["s"]["k"][0], notes)
""",
        "check_vector": """
from mcp_kdenlive.vector import check_vector
scene = {"size": [1920, 1080], "fps": 25, "duration": "1s",
         "layers": [{"type": "rect", "w": 100, "h": 50, "animate": [{"property": "y", "from": 0, "to": 9,
                                                                    "duration": "2s"}]}]}
for p in check_vector(scene):
    print(p.code, "|", p.message, "|", p.fix)
""",
        "from_svg": """
from mcp_kdenlive.vector import from_svg
scene = from_svg('<svg viewBox="0 0 100 50"><rect width="40" height="20" fill="teal"/>'
                 '<text>hi</text><path d="M50 40 L90 10" stroke="white" stroke-width="3"/></svg>')
print(scene["layers"], scene["notes"])
""",
        "vector_clip": """
from mcp_kdenlive.vector import underline, vector_clip
clip = vector_clip(underline(600, y=700), "ul", "V3", "beat:8", "out", fps=25)
print(clip)
""",
        "fit_bezier": """
from mcp_kdenlive.vector import fit_bezier
for ease in ("power2.out", "power3.inOut", "expo.out", "elastic.out"):
    print(ease, fit_bezier(ease))
""",
        "render_check": ("""
from mcp_kdenlive.vector import progress_ring, render_check, write
vf = write(progress_ring(0.5, size=(320, 180), radius=60, stroke_width=10, track_color=None), "out/ring.json")
rc = render_check(vf.path, [0, vf.duration - 1], work_dir="out/check")
print(rc.problems, rc.box(0), rc.box(vf.duration - 1), rc.sample(vf.duration - 1, 220, 90))
""", "ffmpeg,melt"),
    },
}


def _effects_table() -> str:
    from mcp_kdenlive.edit.effects import EFFECTS
    rows = ["| Name | MLT filter (Kdenlive id) | Parameters: unit, range, default; * animates | What for |", "|---|---|---|---|"]
    for name, spec in EFFECTS.items():
        params = []
        for k, prm in spec.params.items():
            if prm.kind == "number":
                lo = "" if prm.lo is None else f"{prm.lo:g}"
                hi = "" if prm.hi is None else f"{prm.hi:g}"
                rng = f" {lo}..{hi}" if (lo or hi) else ""
                params.append(f"`{k}`{'*' if prm.animatable else ''} ({prm.unit}{rng}"
                              f"{'' if prm.default is None else f', {prm.default:g}'})")
            elif prm.kind == "choice":
                params.append(f"`{k}` ({' or '.join(prm.choices)}, {prm.default})")
            else:
                params.append(f"`{k}` ({prm.kind}, {prm.default})")
        rows.append(f"| `{name}` | `{spec.service}` (`{spec.kdenlive}`) | {'; '.join(params)} | {spec.summary} |")
    return "\n".join(rows)


EFFECTS_PAGE = {
    "title": "Reference: clip effects, sound and mixes (`edit.effects`, `edit.sound`, `edit.mixes`)",
    "intro": """
Effects on a clip, written in the edit spec (plan items M1 and M14). A clip's `effects` is a list,
applied in order: the first is applied first. `apply_edit` adds, removes, changes and reorders them
as operations, and `describe` returns the same list, so a round trip gives no changes.

```text
"effects": [{"id": "soft", "effect": "blur", "params": {"radius": 6},
             "animate": [{"property": "radius", "from": 0, "to": 6, "duration": "0.5s"}],
             "enabled": true}]
```

- `id` names the effect on this clip; it keeps the effect across applies.
- `effect` is a name from the table, `"placebo.shader"` with `"shader": "<file>.hook"` (from
  `shaders.convert_shadertoy(...).write`; params by the shader's own names, colours split into
  `_r`, `_g`, `_b`), or any MLT or Kdenlive effect id with `"raw": true` (MLT property names,
  not checked).
- `animate` tracks work as on the clip: a parameter name as `property`, times from the clip start,
  every ease. A track compiles to an MLT animation string with native ease types; an ease MLT does
  not have is baked to one key per frame with a `baked` note.
- `enabled: false` keeps the effect and switches it off.
- `describe` also lists effects that a person added by hand, as `"managed": false` entries with
  `"raw": true`; the planner never touches them. Keep them when you edit `describe` output.
- `mlt` in `describe` output shows what the effect compiled to. It is read only.

Kdenlive addresses an effect on a clip by its effect id, so one clip cannot have two effects with
the same Kdenlive id (`duplicate_effect_id`): `crop` and a rect `mask` both use `qtcrop`. The Kdenlive
client has no call to move an effect, so a reorder takes the later effects off and adds them again.

Each table row was measured with melt on 2026-12-07 on a red and grey test picture, and
`tests/test_effects.py` renders them again and reads the pixels.

""" + _effects_table() + """

CSS equivalents: `filter: blur(6px)` is `blur` with `radius` 6; `brightness(0.5)` is `brightness`
`level` 0.5; `saturate(2)` is `saturation` `amount` 2 and `grayscale(1)` is `amount` 0;
`sepia(1)` is `tint` with `black` `#000000`, `white` `#ffe4b0`, `amount` 1. `clip-path: inset(...)`
is `crop`, `clip-path: inset(... round r)` is a `mask` rect with `radius`, `clip-path: circle(r at
cx cy)` is a circle `mask` and `clip-path: ellipse(rx ry at cx cy)` an ellipse `mask`.

Circle and ellipse masks use `frei0r.alpha0ps_alphaspot` (Kdenlive's "Alpha Shapes"; qtcrop's
own circle ignores the rect and always sits at the frame centre). Measured with melt:

- `cx`, `cy` are the centre in pixels, `r` (or `rx`, `ry`) the radius in pixels; a mask may reach
  past the frame. `rotation` turns an ellipse clockwise on screen, -180 to 180 degrees.
- `feather` is a soft edge inside the shape: alpha is 0 at the edge and full `feather` pixels in
  (on an ellipse, exactly so on its shorter axis).
- The mask keeps the smaller of its own alpha and the clip's, so a title or a cut-out stays cut
  out inside the circle.
- A radius of 0 still shows the one centre pixel (the filter reads size 0 as its default size,
  so it gets a tiny size instead). Start an iris on the cut, where that pixel does not show.
- Every number can be animated. `r`, `rx`, `ry` and `feather` together give one MLT value; keep
  their keyframe times and eases the same, or that value is baked.

Iris from a clicked point (CSS `clip-path: circle()` opening from the click in 0.15 s): put the
mask on the incoming clip, centred on the click, and grow `r` to the distance from the click to
the farthest frame corner, so the last frame covers everything:

```python
import math
click = (1420, 300)
far = max(math.hypot(click[0] - x, click[1] - y) for x in (0, 1920) for y in (0, 1080))
iris = {"id": "iris", "effect": "mask",
        "params": {"shape": "circle", "cx": click[0], "cy": click[1], "r": math.ceil(far)},
        "animate": [{"property": "r", "from": 0, "to": math.ceil(far), "duration": "0.15s",
                     "ease": "power2.in"}]}
```

## Sound on a clip (`mcp_kdenlive.edit.sound`)

```text
"volume": -6                  gain in dB, 0 = unchanged, -100 to 50
"fade_in": "0.5s"             sound fade in (Kdenlive's fadein effect)
"fade_out": 12                sound fade out (Kdenlive's fadeout effect)
"animate": [{"property": "volume", "keyframes": [{"at": 0, "value": 0}, ...]}]   envelope in dB
```

- The envelope's values are added to `volume` (clip gain plus automation), so `duck` output stays
  right when you change the clip's volume. It compiles to one animation string for the MLT
  `volume` filter's `level`, with native eases.
- Measured with melt: `level` -6 is exactly -6 dB, and between keys the level moves in a straight
  line in dB (`"ease": "none"`). Kdenlive's `fadein` and `fadeout` ramp the amplitude in a straight
  line from 0 to 1.
- The clip fields `fade_in` and `fade_out` fade the sound; the effects `fade_in` and `fade_out`
  fade the picture. On a video clip with sound the sound fields act on its sound part.
- `duck(voice_ranges, fps, music_start, music_duration, depth, attack, release)` gives the music's
  volume track; put it in the music clip's `animate`.
- The dry run and the apply predict the mix peak when they know each source's peak: pass
  `context["source_peaks"] = {source: dBFS}`, or let `KdenliveBackend` measure the files (ffmpeg
  true peak, cached). Above -1 dBFS the result has a `mix_clipping` note with the clip to lower.
  The prediction adds the clips' peaks as power (`estimate`) and as amplitude (`worst`), ignores
  fades, and reads the envelope straight between keys.

## Mixes on one track (`mcp_kdenlive.edit.mixes`)

```text
{"id": "b", "track": "V1", "start": "after:a", "in": 20, ..., "mix": {"duration": "0.5s", "type": "dissolve"}}
```

- `mix` on a clip blends it with the previous clip on its track. The two clips meet at the cut in
  the spec (`a` ends where `b` starts), and `describe` gives the cut back.
- As in Kdenlive, `duration - duration // 2` frames lie before the cut and `duration // 2` after.
  So `b` needs that many source frames before its `in` (head handle) and `a` needs
  `duration // 2` source frames after its out (tail handle). `apply_edit` reports
  `mix_handle` with the largest mix that fits; it knows the source lengths from
  `context["source_lengths"]` (frames) or, with `KdenliveBackend`, from ffprobe.
- `type`: `dissolve` or a luma wipe: """ + ", ".join(f"`{n}`" for n in __import__("mcp_kdenlive.edit.mixes", fromlist=["LUMA_WIPES"]).LUMA_WIPES) + """.
  A wipe is the MLT `luma` transition with Kdenlive's `lumas/HD/<name>.pgm`; a sound clip only
  crossfades.
- A wipe takes `softness` (0 to 1, the edge blur; Kdenlive's mix panel shows it times 100) and
  `invert` (true: the wipe runs the other way), sent with `set_mix_param`. Kdenlive's `reverse`
  is not offered: Kdenlive sets it itself to say which playlist holds the later clip and reads it
  back to rebuild the mix. On a dissolve these options are a problem (`wipe_option_on_dissolve`).
- With `KdenliveBackend` a dissolve is the client's `add_mix`; a wipe is `add_mix_of_type(a, b,
  d, "luma")` and then `set_mix_param(b, "resource", <lumas>/HD/<name>.pgm)` (the folder: the
  backend's `lumas_dir=`, `KDENLIVE_LUMAS_DIR`, or beside melt). A type change sets `resource`
  again, `remove_mix` takes only the mix away and both clips get their lengths back (Kdenlive
  26.12 fork; an older program deletes the clip, so the apply is rolled back with a message).
  A mix whose clip is deleted goes with it.
- Clips with sound parts: Kdenlive's `add_mix` mixes the grouped sound parts too, but
  `set_mix_duration` and `remove_mix` on the clip change only the clip's mix (as Kdenlive's
  own mix panel). So `KdenliveBackend` also resizes or removes the mix of the sound part, and
  reads `get_mix_params` back for both: a size that does not fit changes nothing, and
  `set_mix_duration` answers False for it (builds before the fork's fix answered True). `describe` shows one mix, on the later clip; the sound parts
  start and end with their clips.
- Effects and motion during a mix: a clip's effects cover the whole clip, so they also apply in
  the head and tail the mix adds. Keys count from the clip's start at the cut: in the head the
  first key's value holds. Kdenlive itself moves the key at a clip's old in or out point when a
  mix or a trim resizes a clip that already has keys (`KeyframeModelList::resizeKeyframes`),
  which stretches the ramp; `KdenliveBackend` therefore writes the keys of both clips again
  after every mix change, trim and speed change.
""",
    "modules": [("mcp_kdenlive.edit.effects", ["check_effects", "compile_effect", "canonical_effects",
                                               "friendly_names", "EFFECTS", "ALPHASPOT", "LIVE"]),
                ("mcp_kdenlive.edit.sound", ["duck", "mix_peak", "level", "check_sound", "source_peak",
                                             "MixPeak"]),
                ("mcp_kdenlive.edit.mixes", ["mix_problems", "check_mix", "split", "luma_file", "MIX_TYPES"])],
    "sources": ["mcp_kdenlive/edit/effects.py", "mcp_kdenlive/edit/sound.py", "mcp_kdenlive/edit/mixes.py"],
    "examples": {
        "check_effects": """
from mcp_kdenlive.edit.effects import check_effects
for p in check_effects([{"id": "g", "effect": "glow"},
                        {"id": "b", "effect": "blur", "params": {"radius": -2, "size": 1}}], 25, "clip 'a'"):
    print(p.code, "|", p.fix)
""",
        "compile_effect": """
from mcp_kdenlive.edit.effects import compile_effect
fx = [{"id": "in", "effect": "blur", "params": {"radius": 0},
       "animate": [{"property": "radius", "from": 8, "to": 0, "duration": "0.2s", "ease": "power2.out"}]},
      {"id": "iris", "effect": "mask", "params": {"shape": "circle", "cx": 1420, "cy": 300, "r": 1620},
       "animate": [{"property": "r", "from": 0, "to": 1620, "duration": "0.15s", "ease": "power2.in"}]},
      {"id": "lens", "effect": "mask", "params": {"shape": "ellipse", "cx": 480, "cy": 540, "rx": 400,
                                                   "ry": 220, "rotation": -15, "feather": 40}}]
for e in fx:
    c = compile_effect(e, 25, 50, (1920, 1080))
    print(e["id"], c.service, c.properties, c.notes)
""",
        "canonical_effects": """
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": "2s",
                   "effects": [{"id": "grey", "effect": "saturation", "params": {"amount": 0}},
                               {"id": "out", "effect": "fade_out", "params": {"duration": "0.5s"}}]}]}
backend = MemoryBackend(fps=25)
print(apply_edit(backend, spec, 25).summary)
spec["clips"][0]["effects"].reverse()
print([str(op) for op in apply_edit(backend, spec, 25, dry_run=True).operations])
print(apply_edit(backend, describe(backend), 25, dry_run=True).operations)
""",
        "duck": """
from mcp_kdenlive.edit.sound import duck
voice = [{"start": "2s", "duration": "3s"}, {"start": "5.4s", "duration": "2s"}]
print(duck(voice, 25, music_start=0, depth=-12, attack="0.15s", release="0.4s"))
""",
        "mix_peak": """
from mcp_kdenlive.edit import MemoryBackend, apply_edit
from mcp_kdenlive.edit.sound import duck
spec = {"tracks": [{"id": "A1", "kind": "audio"}, {"id": "A2", "kind": "audio"}],
        "clips": [{"id": "music", "source": "song.wav", "track": "A1", "start": 0, "duration": "10s", "volume": -3},
                  {"id": "talk", "source": "voice.wav", "track": "A2", "start": "2s", "duration": "4s"}]}
context = {"source_peaks": {"song.wav": -1.0, "voice.wav": -3.0}}
for n in apply_edit(MemoryBackend(fps=25), spec, 25, context, dry_run=True).notes:
    print(n.code, "|", n.message, "|", n.fix)
spec["clips"][0]["animate"] = [duck([spec["clips"][1]], 25, depth=-12)]
print(apply_edit(MemoryBackend(fps=25), spec, 25, context, dry_run=True).notes)
""",
        "mix_problems": """
from mcp_kdenlive.edit import MemoryBackend, apply_edit
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": "2s"},
                  {"id": "b", "source": "b.mp4", "track": "V1", "start": "after:a", "duration": "2s", "in": 4,
                   "mix": {"duration": "0.5s", "type": "linear_x"}}]}
result = apply_edit(MemoryBackend(fps=25), spec, 25, {"source_lengths": {"a.mp4": 54}}, dry_run=True)
for p in result.problems:
    print(p.code, "|", p.message, "|", p.fix)
spec["clips"][1]["in"] = 8
print(apply_edit(MemoryBackend(fps=25), spec, 25, {"source_lengths": {"a.mp4": 60}}, dry_run=True).operations[-1])
""",
    },
}


def _recipe_table() -> str:
    from mcp_kdenlive.edit.recipes import load_recipes
    rows = ["| Recipe | Kind | Duration | Stagger word / letter / line | What it does |", "|---|---|---|---|---|"]
    for r in load_recipes().values():
        st = r.get("stagger")
        stagger = " / ".join(str(st[k]) for k in ("word", "letter", "line")) if st else ""
        rows.append(f"| `{r['id']}` | {r['kind']} | {r.get('duration', '')} | {stagger} | {r['description']} |")
    return "\n".join(rows)


KINETIC = {
    "title": "Reference: kinetic text and motion recipes (`text.kinetic`, `edit.recipes`)",
    "intro": """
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

- Each piece is `Dialogue` events with `\\an5\\pos` at the centre of its `split_layout` box; the
  style's `Fontsize` is the em size times the font's OS/2 `(winAscent + winDescent) / unitsPerEm`
  (Arial: 1.117), which is how libass sizes fonts. The landed line then sits within 2 px of the
  title layout (`tests/test_kinetic.py` compares the two renders by pixel).
- Tags: opacity `\\alpha`, blur `\\blur` (`\\blur k` matches a gaussian of sigma k), scale
  `\\fscx\\fscy` (about the piece centre), `tint` `\\c`, `x`/`y`/`offset` `\\move`.
- Eases: `\\t(t1, t2, accel, ...)` moves with progress `u ** accel`. `power1.in` is accel 2,
  `power2.in` 3, `power3.in` 4, `power4.in` 5, exactly. Other eases are cut into chained `\\t`,
  each with its best accel, until each is within 2 % of the change: `power2.out` takes 3,
  `power4.out` 4, `back.out` 4 (the overshoot is its own `\\t`).
- `\\move` has no ease. By default each slide of a piece is ONE event with one straight `\\move`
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
  command line, where a non-ASCII path draws nothing. Never escape the path (`F\\:/...` draws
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

""" + _recipe_table() + """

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
""",
    "modules": [("mcp_kdenlive.text", ["split_layout", "kinetic_text", "title_clip", "hold_time", "check_holds",
                                       "pieces_title", "title_text", "Piece", "Layout", "KineticText"]),
                ("mcp_kdenlive.text.kinetic_ass", ["tween_pieces", "line_pieces", "ass_font_size", "AssError"]),
                ("mcp_kdenlive.edit.recipes", ["add_entrance", "add_exit", "dip_cut", "blur_swap", "whip",
                                               "colour_flood", "punch_in", "ken_burns", "merge_tracks",
                                               "merge_effect", "load_recipes", "exit_duration", "RecipeError"])],
    "sources": ["mcp_kdenlive/text/kinetic.py", "mcp_kdenlive/text/kinetic_ass.py", "mcp_kdenlive/edit/recipes.py"],
    "examples": {
        "title_clip": """
from mcp_kdenlive.edit.recipes import add_entrance
from mcp_kdenlive.text import title_clip
clip = title_clip("NIGHT DRIVE", "Arial", 120, "out/titles", 25, clip_id="title", track="V2", start="2s",
                  duration="4s", letter_spacing=6)
clip = add_entrance(clip, "fade_up", 25)
print(clip["source"].endswith("title.kdenlivetitle"), clip["content"], [t["property"] for t in clip["animate"]])
""",
        "split_layout": """
from mcp_kdenlive.text import split_layout
layout = split_layout("Zażółć gęślą jaźń", "Arial", 96, (160, 700, 1600, 300), by="word")
for p in layout.pieces:
    print(p.text, p.x, p.y, p.w)
""",
        "kinetic_text": """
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
""",
        "check_holds": """
from mcp_kdenlive.edit import normalize
from mcp_kdenlive.text import check_holds, kinetic_text
kt = kinetic_text("Arrive slow, leave clean", "Arial", 96, (160, 700, 1600, 300), "out/kt2", 25, hold="0.5s")
spec = normalize({"tracks": [{"id": t, "kind": "video"} for t in kt.tracks], "clips": kt.clips}, 25)
for p in check_holds(spec, 25):
    print(p.code, "|", p.message, "|", p.fix)
""",
        "add_entrance": """
from mcp_kdenlive.edit.recipes import add_entrance, add_exit
clip = {"id": "title", "source": "title.kdenlivetitle", "track": "V2", "start": 0, "duration": "3s"}
clip = add_exit(add_entrance(clip, "slide_in", 25, direction="left"), "drop", 25)
print(clip["animate"])
""",
        "dip_cut": """
from mcp_kdenlive.edit.recipes import dip_cut
print(dip_cut({"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 50}, 25)["effects"])
""",
        "whip": """
from mcp_kdenlive.edit.recipes import whip
a, b = whip({"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 50},
            {"id": "b", "source": "b.mp4", "track": "V1", "start": 50, "duration": 50}, 25, direction="left")
print(a["animate"], a["effects"][0]["params"])
print(b["animate"])
""",
        "ken_burns": """
from mcp_kdenlive.edit.recipes import ken_burns
clip = ken_burns({"id": "p", "source": "photo.jpg", "track": "V1", "start": 0, "duration": "4s"},
                 (0, 0, 1920, 1080), (600, 300, 960, 540), 25)
print(clip["animate"])
""",
    },
}

EASES = {"raw": _ease_table}

PREVIEW = {
    "title": "Reference: watch an edit spec before Kdenlive (`mcp_kdenlive.preview`)",
    "intro": """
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
""",
    "modules": [("mcp_kdenlive.preview", ["spec_to_mlt", "render_frames", "render_video", "spec_sheet",
                                          "compare_with_render", "card", "Preview", "PreviewError"])],
    "sources": ["mcp_kdenlive/preview/mlt.py", "mcp_kdenlive/preview/render.py"],
    "examples": {
        "spec_to_mlt": """
from mcp_kdenlive.preview import spec_to_mlt
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "a", "source": "C:/not/yet/shot1.mp4", "track": "V1", "start": 0, "duration": "2s"},
                  {"id": "b", "source": "C:/not/yet/shot2.mp4", "track": "V1", "start": "after:a", "duration": "2s",
                   "in": 20, "mix": {"duration": 10}}]}
pv = spec_to_mlt(spec, 25, (1920, 1080), path="out/preview.mlt")
print(pv.frames, pv.cards)
""",
    },
}


VARIANTS = {
    "title": "Reference: other frame sizes (`mcp_kdenlive.variants`, `mcp_kdenlive.checks.phone`)",
    "intro": """
`reframe(spec, target=(1080, 1920))` makes the spec for another frame size from the same edit; it returns
`Reframed`: the new `spec`, `notes` (each with a fix line) for what could not be kept, and the `files` it
wrote to `out_dir`. The input spec and its files do not change. Positions and timing stay as written.
The input spec is validated first: with problems (an unknown field, a bad value) nothing is reframed,
`Reframed.ok` is false and `problems` lists them, each with a fix line.
`phone_sheet({name: spec, ...}, fps, out_dir)` shows how the text reads on a phone, every variant in one call.
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.variants", ["reframe", "reframe_ass", "Reframed", "source_size", "MIN_PHONE_PX",
                                           "PHONE_WIDTH"]),
                ("mcp_kdenlive.checks.phone", ["phone_sheet", "PhoneSheet"])],
    "sources": ["mcp_kdenlive/variants.py", "mcp_kdenlive/checks/phone.py"],
}

SOURCES = {
    "title": "Reference: the source index (`mcp_kdenlive.sources`)",
    "intro": """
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
""",
    "before": ["""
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
"""],
    "modules": [("mcp_kdenlive.sources", ["index", "index_text", "shots", "shot_start", "source_length", "probe",
                                          "find_cuts", "cache_dir", "SourceIndex", "SourceInfo"])],
    "sources": ["mcp_kdenlive/sources.py"],
    "examples": {
        "index": ("""
from mcp_kdenlive.sources import index, index_text
ix = index(["shots.mp4"], 25, sheet=False)
print(index_text(ix))
""", "ffmpeg"),
        "shot_start": ("""
from mcp_kdenlive.edit import validate
spec = {"tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "b", "source": "shots.mp4", "track": "V1", "start": 0, "duration": 10, "in": "shot:2"},
                  {"id": "c", "source": "shots.mp4", "track": "V1", "start": 10, "duration": 10, "in": "shot:5"}]}
for p in validate(spec, 25):
    print(p.code, p.where, "|", p.fix)
""", "ffmpeg"),
        "find_cuts": """
from mcp_kdenlive.sources import find_cuts
print(find_cuts([0.0] * 10 + [40.0] + [0.0] * 10), find_cuts([0.0] + [30.0] * 20))
""",
    },
}

PAGES = {
    "edit-spec.md": EDIT_SPEC,
    "animate.md": ANIMATE,
    "audio.md": AUDIO,
    "shaders.md": SHADERS,
    "checks.md": CHECKS,
    "text.md": TEXT,
    "components.md": COMPONENTS,
    "captions.md": CAPTIONS,
    "sheets.md": SHEETS,
    "vector.md": VECTOR,
    "effects.md": EFFECTS_PAGE,
    "kinetic.md": KINETIC,
    "preview.md": PREVIEW,
    "variants.md": VARIANTS,
    "sources.md": SOURCES,
    "ease-table.md": EASES,
}
