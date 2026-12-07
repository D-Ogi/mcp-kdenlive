# Reference: clip effects, sound and mixes (`edit.effects`, `edit.sound`, `edit.mixes`)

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

| Name | MLT filter (Kdenlive id) | Parameters: unit, range, default; * animates | What for |
|---|---|---|---|
| `blur` | `avfilter.gblur` (`avfilter.gblur`) | `radius`* (px, gaussian sigma 0..600, 4); `direction` (both or horizontal or vertical, both) | Gaussian blur; CSS filter: blur(). direction horizontal or vertical smears one way. |
| `brightness` | `brightness` (`brightness`) | `level`* (factor, 1 = unchanged 0..15, 1) | Multiply the picture; CSS filter: brightness(). |
| `saturation` | `frei0r.saturat0r` (`frei0r.saturat0r`) | `amount`* (factor, 0 = grey, 1 = unchanged 0..8, 1) | Colour saturation; CSS filter: saturate() and grayscale() (amount 0). |
| `tint` | `frei0r.tint0r` (`frei0r.tint0r`) | `black` (color, #000000); `white` (color, #80ff80); `amount`* (0..1 0..1, 0.25) | Map dark to one colour and light to another; CSS filter: sepia() with black '#000000', white '#ffe4b0', amount 1. |
| `crop` | `qtcrop` (`qtcrop`) | `left`* (px 0.., 0); `right`* (px 0.., 0); `top`* (px 0.., 0); `bottom`* (px 0.., 0) | Cut the edges away (transparent); CSS clip-path: inset(). |
| `mask` | `qtcrop` (`qtcrop`) | `shape` (rect or circle or ellipse, rect); `x`* (px, rect left, 0); `y`* (px, rect top, 0); `w`* (px, rect width 0..); `h`* (px, rect height 0..); `radius`* (px, rect corner radius 0.., 0); `cx`* (px, circle or ellipse centre); `cy`* (px, circle or ellipse centre); `r`* (px, circle radius 0..); `rx`* (px, ellipse half width 0..); `ry`* (px, ellipse half height 0..); `rotation`* (degrees clockwise, ellipse -180..180, 0); `feather`* (px, soft edge inside the circle or ellipse 0.., 0) | Show only a rect (optionally rounded), a circle or an ellipse; CSS clip-path: inset(), circle(), ellipse(). |
| `fade_in` | `brightness` (`fade_from_black`) | `duration` (time, 0.5s); `from` (black or transparent, black) | Fade the picture in from black or from transparent. |
| `fade_out` | `brightness` (`fade_to_black`) | `duration` (time, 0.5s); `to` (black or transparent, black) | Fade the picture out to black or to transparent. |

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
- `type`: `dissolve` or a luma wipe: `bi-linear_x`, `bi-linear_y`, `burst`, `checkerboard_small`, `clock`, `cloud`, `curtain`, `horizontal_blinds`, `linear_x`, `linear_y`, `radial-bars`, `radial`, `spiral`, `spiral2`, `square`, `square2-bars`, `square2`, `symmetric_clock`.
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

## Functions and types in `mcp_kdenlive.edit.effects`

### `check_effects`

```text
check_effects(effects: Any, fps: float, where: str, clip_duration: int | None = None) -> list[Problem]
```

Problems in a clip's `effects` list, each with a fix line. Empty means valid.

```python runnable
from mcp_kdenlive.edit.effects import check_effects
for p in check_effects([{"id": "g", "effect": "glow"},
                        {"id": "b", "effect": "blur", "params": {"radius": -2, "size": 1}}], 25, "clip 'a'"):
    print(p.code, "|", p.fix)
```

```text output
unknown_effect | Set clip 'a'.effects[0].effect to one of blur, brightness, saturation, tint, crop, mask, fade_in, fade_out, placebo.shader, or add 'raw': true to pass an effect id unchecked.
out_of_range | Set clip 'a'.effects[1].params.radius to a value from 0 to 600 (px, gaussian sigma).
unknown_param | Use one of radius, direction for blur.
```

### `compile_effect`

```text
compile_effect(e: dict, fps: float, clip_duration: int, frame_size: tuple[int, int], where: str = ) -> Compiled
```

MLT properties of one valid effect (see `check_effects`).

```python runnable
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
```

```text output
in avfilter.gblur {'av.sigma': '0h=8;5=0', 'av.sigmaV': '0h=8;5=0', 'av.planes': '15'} []
iris frei0r.alpha0ps_alphaspot {'Shape': '0.38', 'Position X': '0.739583', 'Position Y': '0.277778', 'Size X': '0g=0.0001;4=0.84375', 'Size Y': '0g=0.0001;4=1.5', 'Tilt': '0.5', 'Transition width': '0g=0;4=0', 'Min': '0', 'Max': '1', 'Operation': '0.5'} []
lens frei0r.alpha0ps_alphaspot {'Shape': '0.38', 'Position X': '0.25', 'Position Y': '0.5', 'Size X': '0.208333', 'Size Y': '0.203704', 'Tilt': '0.458333', 'Transition width': '0.181818', 'Min': '0', 'Max': '1', 'Operation': '0.5'} []
```

### `canonical_effects`

```text
canonical_effects(effects: list[dict] | None, fps: float, clip_duration: int, frame_size: tuple[int, int]) -> tuple[list[dict], list[Problem]]
```

Canonical effect entries (frames, canonical tracks, compiled `mlt`) and the compile notes.

```python runnable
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
```

```text output
Applied 4 operation(s) as one undo step 'apply_edit': 1 add_track, 1 insert_clip, 2 add_effect.
["move_effect('a', effect_id='out', index=0)"]
[]
```

### `friendly_names`

```text
friendly_names() -> str
```

### `EFFECTS`

Constant: `dict`.

### `ALPHASPOT`

Constant: `str`.

### `LIVE`

Constant: `dict`.

## Functions and types in `mcp_kdenlive.edit.sound`

### `duck`

```text
duck(voice: Iterable, fps: float, music_start: Any = 0, music_duration: Any = None, depth: float = -12.0, attack: Any = 0.15s, release: Any = 0.4s, base: float = 0.0, ease: str = none) -> dict
```

The music's `volume` track that dips `depth` dB under each voice range.

```python runnable
from mcp_kdenlive.edit.sound import duck
voice = [{"start": "2s", "duration": "3s"}, {"start": "5.4s", "duration": "2s"}]
print(duck(voice, 25, music_start=0, depth=-12, attack="0.15s", release="0.4s"))
```

```text output
{'property': 'volume', 'keyframes': [{'at': 0, 'value': 0.0}, {'at': 46, 'value': 0.0, 'ease': 'none'}, {'at': 50, 'value': -12.0, 'ease': 'none'}, {'at': 185, 'value': -12.0, 'ease': 'none'}, {'at': 195, 'value': 0.0, 'ease': 'none'}]}
```

### `mix_peak`

```text
mix_peak(spec: dict, peaks: dict[str, float] | Callable[[str], float | None]) -> MixPeak | None
```

Predict the mix peak of a canonical spec from each source's peak (dBFS) and the clip gains.

```python runnable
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
```

```text output
mix_clipping | the mix of music, talk is predicted to peak at -0.5 dBFS (at most +2.5 dBFS), so the render may clip | Lower 'talk' by about 1 dB (its volume), or duck it under the others with sound.duck.
[]
```

### `level`

```text
level(state: dict, fps: float, where: str = ) -> tuple[str, list[Problem]]
```

The MLT `level` of the clip's volume filter: dB, or an animation string with the envelope.

### `check_sound`

```text
check_sound(clip: dict, fps: float, where: str, duration: int | None) -> list[Problem]
```

Problems in a clip's sound fields, each with a fix line.

### `source_peak`

```text
source_peak(path: str | Path) -> float | None
```

True peak of a file's sound in dBFS (ffmpeg ebur128), cached by path and time; None without sound.

### `MixPeak`

```text
MixPeak(estimate: float, worst: float, start: int, end: int, clips: list[str] = <factory>, levels: dict[str, float] = <factory>) -> None
```

Loudest stretch of the mix: `estimate` (peaks added as power) and `worst` (as amplitude), in dBFS, from `start` to `end` (timeline frames), with the clips sounding there.

## Functions and types in `mcp_kdenlive.edit.mixes`

### `mix_problems`

```text
mix_problems(spec: dict, source_length: Callable[[str], int | None] | dict | None = None) -> list[Problem]
```

Neighbour, length and handle problems of the mixes in a canonical spec, each with a fix line.

```python runnable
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
```

```text output
mix_handle | 'b' needs 7 source frames before its in point for the mix and has 4 | Set 'b'.in to at least 7, or make the mix at most 8 frames.
mix_handle | 'a' needs 6 source frames after its out point for the mix and has 4 | End 'a' 2 frame(s) earlier in its source (lower its in or duration), or make the mix at most 9 frames.
add_mix('b', previous_id='a', duration=13, type='linear_x')
```

### `check_mix`

```text
check_mix(clip: dict, fps: float, where: str) -> list[Problem]
```

Problems in a clip's `mix` field alone, each with a fix line.

### `split`

```text
split(duration: int) -> tuple[int, int]
```

Frames of a mix before and after the cut.

### `luma_file`

```text
luma_file(name: str, lumas_dir: str | Path) -> Path
```

The `.pgm` map of a wipe in a Kdenlive lumas folder (`.../lumas/HD`).

### `MIX_TYPES`

Constant: `tuple`.

Built-in immutable sequence.

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_color` | effects.py | Set {w} to a colour such as '#ff8800'. |
| `bad_time` | effects.py | Set {w} to frames or a time such as '0.5s'. |
| `bad_time` | mixes.py | Set {w}.duration to frames or a time such as '0.5s'. |
| `bad_time` | sound.py | Set {where}.{key} to frames or a time such as '0.5s'. |
| `bad_type` | effects.py | Set {where}.effects to a list of {'id', 'effect', 'params'} objects. |
| `bad_type` | effects.py | Set {w} to {'id', 'effect'}. |
| `bad_type` | effects.py | Set {w}.animate to a list of tracks. |
| `bad_type` | effects.py | Set {w}.enabled to true or false. |
| `bad_type` | effects.py | Set {w}.params to {name: value}. |
| `bad_type` | mixes.py | Set {w} to {'duration': '0.5s', 'type': 'dissolve'}. |
| `bad_type` | mixes.py | Set {w}.invert to true or false. |
| `bad_value` | effects.py | Set {w} to a number ({p.unit}). |
| `bad_value` | effects.py | Set {w} to one of {', '.join(p.choices)}. |
| `bad_value` | mixes.py | Set {w}.softness to a number from 0 (a hard edge) to 1. |
| `baked` | effects.py | Give the values that make one box (x, y, w and h, the four crop sides, or a mask's radii and feather) the same keyframe times and one named ease to keep it editable. |
| `duplicate_effect_id` | effects.py | Keep one of the two effects that use {kid} on this clip; Kdenlive addresses effects by id. |
| `duplicate_id` | effects.py | Give {w} an id no other effect of this clip has. |
| `fades_too_long` | sound.py | Make {where}.fade_in plus fade_out at most {duration} frames. |
| `missing_field` | effects.py | Add {w}.params.{k} in pixels. |
| `missing_field` | effects.py | Give {w} an 'id' such as 'blur1'; the id keeps the effect across applies. |
| `missing_field` | effects.py | Set {w}.shader to the .hook path that ShaderEffect.write returned. |
| `mix_clipping` | sound.py | Lower '{loud}' by about {cut} dB (its volume), or duck it under the others with sound.duck. |
| `mix_handle` | mixes.py | End '{a['id']}' {need_tail - max(0, spare)} frame(s) earlier in its source (lower its in or duration), or (built at run time: _shorter(2 * max(0, int(spare / speed)) + 1)) |
| `mix_handle` | mixes.py | Set '{b['id']}'.in to at least {need_head}, or (built at run time: _shorter(2 * int(b.get('in', 0) / float(b.get('speed', 1.0))) |
| `mix_no_neighbour` | mixes.py | Start '{b['id']}' with 'after:<previous clip>' on the same track, or remove its mix. |
| `mix_too_long` | mixes.py | Make the mix at most {2 * min(a['duration'], b['duration'])} frames, or the clips longer. |
| `no_sound` | sound.py | Remove volume, fade_in, fade_out and volume keys from {where}, or set 'streams' to 'both'. |
| `out_of_range` | effects.py | Set {w} to a value from {rng} ({p.unit}). |
| `out_of_range` | sound.py | Keep the volume keys of {where} from {lo} to {hi} dB. |
| `out_of_range` | sound.py | Set {where}.volume to dB from {lo} to {hi}; 0 leaves the sound as it is, -6 halves it. |
| `unknown_effect` | effects.py | Set {w}.effect to an MLT or Kdenlive effect id. |
| `unknown_effect` | effects.py | Set {w}.effect to one of {friendly_names()}, or add 'raw': true to pass an effect id unchecked. |
| `unknown_mix_type` | mixes.py | Set {w}.type to 'dissolve' on a sound clip. |
| `unknown_mix_type` | mixes.py | Set {w}.type to one of {', '.join(MIX_TYPES)}. |
| `unknown_param` | effects.py | Remove {w}.params.{k}; a {shape} mask takes {', '.join(need)} and optionally {', '.join(extra)}. / . |
| `unknown_param` | effects.py | Use one of {', '.join(declared) or '(none)'}. |
| `unknown_param` | effects.py | Use one of {', '.join(spec.params)} for {name}. |
| `wipe_option_on_dissolve` | mixes.py | Remove {', '.join(used)} from {w}, or set {w}.type to a wipe such as 'linear_x'. |
