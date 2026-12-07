# Element coverage

Written by `scripts/live_coverage.py` (do not edit by hand). One row for each of the 54
elements; the example file is the snippet for that element. Offline: validate, apply on a
`MemoryBackend`, a second apply finds no changes, melt draws three frames, and the row's own check.
Live: the same apply on Kdenlive, read back by a new session as "No changes". A row without an
example is missing; "part" names what the element still lacks.

| Nr | Element | Example | Offline | Live | Date |
|---|---|---|---|---|---|
| | **Structure and time** | | | | |
| 1 | Clip with data-start and data-duration | [01_timed_clip.py](examples/01_timed_clip.py) | PASS | not run | 2026-12-07 |
| 2 | Lanes and drawing order (z-index) | [02_track_order.py](examples/02_track_order.py) | PASS | not run | 2026-12-07 |
| 3 | Sub-composition mounted in a scene | [03_component_mount.py](examples/03_component_mount.py) | PASS | not run | 2026-12-07 |
| 4 | Typed variables with values per use | [04_typed_variables.py](examples/04_typed_variables.py) | PASS | not run | 2026-12-07 |
| 5 | Relative start (intro + 0.5) | [05_relative_start.py](examples/05_relative_start.py) | PASS | not run | 2026-12-07 |
| 6 | Source trim (data-media-start) | [06_source_trim.py](examples/06_source_trim.py) | PASS | not run | 2026-12-07 |
| | **Media** | | | | |
| 7 | `<video>`, `<img>`, `<audio>` | [07_media_files.py](examples/07_media_files.py) | PASS | not run | 2026-12-07 |
| 8 | Constant speed | [08_constant_speed.py](examples/08_constant_speed.py) | PASS | not run | 2026-12-07 |
| 9 | Speed change over time | [09_speed_change.py](examples/09_speed_change.py) | PASS | not run | 2026-12-07 |
| 10 | Volume and fades at the edges | [10_volume_and_fades.py](examples/10_volume_and_fades.py) | PASS | not run | 2026-12-07 |
| 11 | Volume envelope | [11_volume_envelope.py](examples/11_volume_envelope.py) | PASS | not run | 2026-12-07 |
| 12 | Linked picture and sound | [12_picture_and_sound.py](examples/12_picture_and_sound.py) | PASS | not run | 2026-12-07 |
| 13 | Grading, grain, blur, vignette on footage | [13_effects_on_footage.py](examples/13_effects_on_footage.py) | PASS | not run | 2026-12-07 |
| 14 | Cutting a person out of the background | missing | - | - | - |
| | **Motion** | | | | |
| 15 | Property tween with easing | [15_tween_with_ease.py](examples/15_tween_with_ease.py) | PASS | not run | 2026-12-07 |
| 16 | Punch-in, pan, Ken Burns | [16_punch_in_ken_burns.py](examples/16_punch_in_ken_burns.py) | PASS | not run | 2026-12-07 |
| 17 | Reveal through clip-path or a mask | [17_mask_reveal.py](examples/17_mask_reveal.py) | PASS | not run | 2026-12-07 |
| 18 | Stagger and overlapping motion | [18_stagger.py](examples/18_stagger.py) | PASS | not run | 2026-12-07 |
| 19 | Springs | [19_spring.py](examples/19_spring.py) | PASS | not run | 2026-12-07 |
| 20 | Motion blur | missing | - | - | - |
| 21 | Beat grid | [21_beat_grid.py](examples/21_beat_grid.py) | PASS | not run | 2026-12-07 |
| | **Text** | | | | |
| 22 | Title entrance word by word and letter by letter | [22_kinetic_title.py](examples/22_kinetic_title.py) | PASS | not run | 2026-12-07 |
| 23 | Word-by-word captions with a highlight | [23_word_captions.py](examples/23_word_captions.py) | PASS | not run | 2026-12-07 |
| 24 | Caption styles | [24_caption_style.py](examples/24_caption_style.py) (part: no library of named caption styles) | PASS | not run | 2026-12-07 |
| 25 | Fitting text to a width | [25_fit_width.py](examples/25_fit_width.py) | PASS | not run | 2026-12-07 |
| 26 | Text behind a person | missing | - | - | - |
| 27 | Typing character by character | missing | - | - | - |
| | **Overlays** | | | | |
| 28 | Lower third, card | [28_lower_third_card.py](examples/28_lower_third_card.py) | PASS | not run | 2026-12-07 |
| 29 | Picture in picture, split frame | [29_picture_in_picture.py](examples/29_picture_in_picture.py) (part: no ready-made layouts (split screen, grid)) | PASS | not run | 2026-12-07 |
| 30 | Glass card with a blurred background | missing | - | - | - |
| 31 | Social cards | missing | - | - | - |
| 32 | Counter rising to a value | missing | - | - | - |
| | **Transitions** | | | | |
| 33 | Cut, dissolve, wipe, push, slide | [33_mix_and_whip.py](examples/33_mix_and_whip.py) | PASS | not run | 2026-12-07 |
| 34 | Shader transitions | missing | - | - | - |
| 35 | Dip before a cut, blur swap, colour flood | [35_dip_blur_flood.py](examples/35_dip_blur_flood.py) | PASS | not run | 2026-12-07 |
| 36 | Fly-through an object, container morph | missing | - | - | - |
| | **Generated graphics, data, 3D** | | | | |
| 37 | Shader background | [37_shader_background.py](examples/37_shader_background.py) | PASS | not run | 2026-12-07 |
| 38 | Grain, light leak, sheen | [38_grain_and_sheen.py](examples/38_grain_and_sheen.py) | PASS | not run | 2026-12-07 |
| 39 | Charts | [39_chart.py](examples/39_chart.py) (part: line and pie charts) | PASS | not run | 2026-12-07 |
| 40 | Maps | missing | - | - | - |
| 41 | 3D scene and glTF models | missing | - | - | - |
| 42 | Lottie and shape animation | [42_vector_shapes.py](examples/42_vector_shapes.py) | PASS | not run | 2026-12-07 |
| 43 | Code animations, HTML screens on 3D models, liquid glass | missing | - | - | - |
| | **Sound** | | | | |
| 44 | Music and effects on event frames | [44_sound_on_event.py](examples/44_sound_on_event.py) | PASS | not run | 2026-12-07 |
| 45 | Levels and target loudness | [45_levels.py](examples/45_levels.py) | PASS | not run | 2026-12-07 |
| 46 | Beat detection | [46_beat_detection.py](examples/46_beat_detection.py) | PASS | not run | 2026-12-07 |
| 47 | Transcription with word timings | missing | - | - | - |
| | **Review** | | | | |
| 48 | Frame grabs and contact sheet | [48_contact_sheet.py](examples/48_contact_sheet.py) | PASS | not run | 2026-12-07 |
| 49 | Clip list with times | [49_describe.py](examples/49_describe.py) | PASS | not run | 2026-12-07 |
| 50 | Layout check and errors with a fix hint | [50_preflight.py](examples/50_preflight.py) | PASS | not run | 2026-12-07 |
| 51 | Motion assertions | [51_motion_assertions.py](examples/51_motion_assertions.py) | PASS | not run | 2026-12-07 |
| 52 | Keyframe sheet and motion paths | [52_motion_strip.py](examples/52_motion_strip.py) | PASS | not run | 2026-12-07 |
| | **Render** | | | | |
| 53 | Output formats, alpha included | [53_render_formats.py](examples/53_render_formats.py) (part: a preset with alpha is not checked) | PASS | not run | 2026-12-07 |
| 54 | Variants through variables | [54_variants.py](examples/54_variants.py) (part: variants through variable values) | PASS | not run | 2026-12-07 |

**elements 54: examples 41 (part 5), missing 13; offline pass 41, live pass 0.**
