# Live test of the Kdenlive backend

`KdenliveBackend` (`mcp_kdenlive/edit/kdenlive_backend.py`) was written against the client
source and a fake (`tests/fake_kdenlive.py`). This page is the procedure for the live runs and
the list of guesses about the real program, with what each run found.

First live run: 2026-12-07, Kdenlive 26.12, `scripts/live_smoke.py`: 6 of 6 steps passed
(connect, snapshot, apply with 7 operations, describe equal to `MemoryBackend`, second apply
without changes, undo).

## Run

1. Start the patched Kdenlive. Make a new, empty project with the default tracks and save it
   (the sidecar file `<project>.agent.json` is written next to it).
2. In a shell with ffmpeg on `PATH`:

   ```text
   python scripts/live_smoke.py --work F:/kdenlive-work/tmp/live_smoke
   python scripts/live_smoke_av.py --work F:/kdenlive-work/tmp/live_smoke_av
   ```

   The second script needs a new empty saved project too. Set `KDENLIVE_API_DIR` when
   `kdenlive-api` is not next to this checkout.
3. Read the lines. Each step prints `PASS` or `FAIL`; `INFO` lines carry the facts below.
   The last line is the total; the exit code is 0 only when every step passes.

All live scripts at once (the live gate): `python scripts/live_all.py`. Before each script it
starts a new project and saves it as `F:/kdenlive-work/tmp/live_all/<script>/scratch.kdenlive`,
so no project needs to be prepared. When the project open at the start has unsaved changes, it
stops and changes nothing (`--discard` drops them). It prints one table with a row per script
and writes it to `F:/kdenlive-work/logs/live_all.txt`. Each script's output goes to
`<work>/<script>.log`. The exit code is 1 when any script fails. `--only` and `--skip` take
script names. `--timeout` is the time limit per script, 900 s by default; the render comparison
gets three times as much.

Modal dialogs: a modal window in Kdenlive blocks D-Bus calls. The client's dialog guard
answers or lists them (`list_dialogs`, `dismiss_dialogs`, also as MCP tools). When a step
hangs or times out, call `list_dialogs` before anything else.

`live_smoke.py` steps: connect, snapshot (the project must have no clips), apply the SKILL.md
worked example (three ffmpeg colour clips, a sine tone, a title file), describe (compared
with `MemoryBackend`), apply again (no operations, undo index unchanged), undo the apply.

The row scripts `live_effects.py`, `live_mixes.py`, `live_titles.py` and `live_speed.py` have one
step per row. What a person sees in a dialog or the monitor is checked through the data Kdenlive
gives back and a timeline frame (`render_timeline_frame`) compared with melt: the worst of 16 x 9
blocks must differ by less than 20 (mean luma, 0 to 255). `LIVE_FAKE=1` runs any of them against
`tests/fake_kdenlive.py` (`tests/test_live_rows.py` does).

`live_smoke_av.py` steps (rows 4, 13 to 16, 20 to 24): a test video with sound (ffmpeg
`testsrc2` plus a sine tone), the dry-run collision with a song on A1, the grouped sound part,
`"streams": "video"`, speed 0.5, deleting a marker and a grouped clip, a new track, and the
subtitle and caption-title paths.

## Guesses and results

Results are not typed here. `scripts/live_all.py` writes `live-results.md` (row, result, date,
script) after each live gate run: every row below has a step in a script it runs, and a step names
its row as `(row 25)`. The column "Found by hand (before E15)" keeps what earlier runs found by hand;
it is not updated any more.

A wrong guess is a change in `kdenlive_backend.py`, then a change in `tests/fake_kdenlive.py`
so the fake behaves like the program.

| # | Guess | How a run shows it | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 1 | Every changing client call is one undo step. | `INFO undo index a -> b; steps recorded n`. | Wrong: 7 operations made 22 undo steps. The count now comes from `undo_status()["index"]`; the summary states it. | `live-results.md` |
| 2 | `undo(n)` also undoes guide changes and effect changes. | Step "undo the apply". | Confirmed. | `live-results.md` |
| 3 | Default tracks have an empty own name, so their tag (`V1`, `A1`) is the spec track id. | `snapshot` lists the track ids. | Confirmed. | `live-results.md` |
| 4 | `add_track` puts the new track on top and the planner does not need its index. | `live_smoke_av.py` step "new track". | - | `live-results.md` |
| 5 | `import_media` returns the existing bin id for a file already in the bin. | Bin after "apply again". | Confirmed. | `live-results.md` |
| 6 | A `.kdenlivetitle` file imports with `import_media` and plays as a title. | `title` clip on V2. | Confirmed. | `live-results.md` |
| 7 | Insert past the end, `resize_clip` from the right, `slip_clip`, `move_clip` give the wanted in point, duration and start. | Step "describe matches MemoryBackend". | Confirmed. | `live-results.md` |
| 8 | `slip_clip` works on a clip that is not selected. | Same step. | Confirmed. | `live-results.md` |
| 9 | Colour clips from ffmpeg (`-an`) have no sound, so no grouped audio part. | `INFO partners {}`. | Confirmed. | `live-results.md` |
| 10 | The transform effect id is `qtblend`, with `rect` and `rotation`; `add_clip_effect` accepts the `rect` keyframe string. | `INFO V2 clip ... rect '0h=0 80 ...'`. | Confirmed. | `live-results.md` |
| 11 | `get_clip_effects` lists effect ids. | Same line. | Wrong: it lists display names (`Transform` for qtblend), which can be translated. The adapter matches ids when the client has `get_clip_effect_ids`, then known names, then a non-empty `rect`. Needs an API method that returns effect ids. | `live-results.md` |
| 12 | Guide category numbers match colours: Purple 0, Blue 1, Green 2, Yellow 3, Orange 4, Red 5. | `INFO guides`. | Confirmed. | `live-results.md` |
| 13 | `delete_guide(frame)` deletes the guide at a frame. | `live_smoke_av.py` step "delete a marker". | - | `live-results.md` |
| 14 | `set_clip_speed` keeps the clip id and the in point; the adapter only restores the duration. | `live_smoke_av.py` step "speed 0.5". | - | `live-results.md` |
| 15 | `delete_timeline_clip` on a grouped clip removes the whole group. | `live_smoke_av.py` step "delete the clip with sound". | - | `live-results.md` |
| 16 | A video file with sound on V1 puts its audio on the mirror track (A1) as in `edit/streams.py`; the insert fails when that range is taken. | `live_smoke_av.py` steps "dry run reports partner_overlap" and "sound part on A1". | - | `live-results.md` |
| 17 | Arbitrary project properties (`kdenlive_agent_markers`) are saved in the project file. | Only for the clip-notes path. | Not reachable until the client has `get_clip_note` / `set_clip_note`. | `live-results.md` |
| 18 | `import_media` returns bin clip ids, not folder or sequence ids. | Step "apply". | Confirmed. | `live-results.md` |
| 19 | Boolean replies can be wrong, so every change is read back. | An `operation_failed` with "did not take effect". | The client's parser is fixed (kdenlive-api 84cb2ee); the read-back stays. | `live-results.md` |
| 20 | The bin id prefix `V` inserts the picture alone and `A` the sound alone. | `live_smoke_av.py` step "streams video". | - | `live-results.md` |
| 21 | ffprobe on this machine sees the same files as Kdenlive, so `has_audio` matches the program. | `live_smoke_av.py` step "sound part on A1". | - | `live-results.md` |
| 22 | `import_subtitle(path, offset, "UTF-8")` reads the SRT that `captions_to_srt` writes, with Polish letters, at the file's times in project frames. | `live_smoke_av.py` step "import subtitles". | - | `live-results.md` |
| 23 | `add_subtitle(start_frame, end_frame, text, layer)` takes an exclusive end frame, and a newline in the text is a line break. | `live_smoke_av.py` step "add one subtitle". | - | `live-results.md` |
| 24 | A `.kdenlivetitle` from `caption_spec(mode="titles")` imports and shows its text low in the frame. | `live_smoke_av.py` step "caption titles"; look at the monitor. | - | `live-results.md` |

## Vector clips (not in the smoke runs)

| # | Guess | How to check | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 25 | Kdenlive imports a `.json` written by `vector.write` as a glaxnimate clip with the scene's duration, plays it with alpha over the track below, and opens the generated file in Glaxnimate for editing (clip menu "Edit Animation"). | Apply a spec with `vector_clip(bar_chart([1, 2, 3]), "chart", "V2", 0, project_dir)`, play it, then use "Edit Animation" on the clip. | - | `live-results.md` |

## Clip effects (not in the smoke runs)

| # | Guess | How to check | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 26 | `add_clip_effect(clip, id, params)` with the ids `avfilter.gblur`, `brightness`, `frei0r.saturat0r`, `frei0r.tint0r`, `qtcrop`, `fade_from_black`, `fade_to_black` adds the effect with the MLT property names and values given, animation strings included (`0h=8;5=0`). | Apply a spec with one clip and all seven effects (one of `crop`/`mask`), then `get_clip_effect_ids` and `get_effect_param` for each; play it. | - | `live-results.md` |
| 27 | `get_clip_effect_ids` returns the stack in order, first applied first, and `remove_clip_effect` then `add_clip_effect` puts an effect last. | Reorder two effects in the spec and apply; read `get_clip_effect_ids`. | - | `live-results.md` |
| 28 | A `disable=1` param switches an effect off in Kdenlive the way the eye button does (the client has no enable call). | Apply with `"enabled": false`; look at the effect stack and the monitor. | - | `live-results.md` |
| 29 | `fade_from_black` and `fade_to_black` keep the `level` or `alpha` string they are given (Kdenlive's own fade dialog writes in and out points instead). | Apply `fade_in` with `"from": "transparent"`; read `get_effect_param(clip, "fade_from_black", "alpha")`; play it over another track. | - | `live-results.md` |
| 30 | `add_clip_effect(clip, "placebo.shader", {"shader_path": ...})` loads the hook and plays. | Apply a clip with a `placebo.shader` effect from `convert_shadertoy`. | - | `live-results.md` |

## Clip sound (not in the smoke runs)

| # | Guess | How to check | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 31 | `set_clip_volume(clip, dB)` sets the level, and undo_last_apply puts it back. The source suggests it does not: with built-in effects on, it sets the built-in volume filter directly, with no undo step. | Apply `"volume": -6` on a sound clip, undo_last_apply, read `get_clip_volume`. | Fixed in the program, verified live 2026-12-07 (other agent, `logs/undo_audit.txt`): one undo step that undo restores. | `live-results.md` |
| 32 | `set_effect_param(clip, "volume", "level", "0=0;46=0;50=-12")` keeps the animation string, and the volume found by id is the one `set_clip_volume` set. | Apply a `duck` envelope; read `get_effect_param(clip, "volume", "level")`; play it. | - | `live-results.md` |
| 33 | `set_audio_fade(clip, n, -1)` adds Kdenlive's `fadein` with n frames and `0` takes the fade away. | Apply `fade_in` 12, then without it; look at the clip's fade handle. | - | `live-results.md` |
| 34 | `remove_clip_effect` makes an undo step. The source suggests it does not (`removeEffectWithUndo` with undo lambdas that are not pushed), so undo_last_apply would not bring a removed effect back. | Apply an effect, apply without it, undo_last_apply; read `get_clip_effect_ids`. | Fixed in the program, verified live 2026-12-07 (other agent, `logs/undo_audit.txt`): one undo step that undo restores. | `live-results.md` |
| 35 | `get_clip_effect_ids` lists the hidden built-in volume effect of a sound clip. If it does, `describe` shows it as a hand-made `volume` effect (harmless, never touched). | Read `get_clip_effect_ids` on a fresh sound clip. | - | `live-results.md` |

## Mixes (not in the smoke runs)

| # | Guess | How to check | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 36 | `add_mix(a, b, n)` puts `n - n // 2` frames before the cut and `n // 2` after; afterwards `get_clips_on_track` reports `b` starting `n - n // 2` earlier (in point too) and `a` `n // 2` longer, and `get_mix_params(b)["duration"]` is `n`. `describe` relies on this to give the cut back. | Apply two butted clips with a 13-frame mix; read the clip positions and `get_mix_params`. | Confirmed for an odd length by the other agent (`logs/undo_audit2.txt`): a 25-frame mix on a cut at 5150 starts the later clip at 5137 (13 = n - n // 2 before) and ends the earlier clip at 5162 (12 = n // 2 after). | `live-results.md` |
| 37 | `add_mix` on a video with sound also mixes the grouped sound parts, with the same positions. | As row 36 with clips that have sound; read the A track. | - | `live-results.md` |
| 38 | `remove_mix(clip)` takes only the mix away, with undo, and both clips get their lengths back (26.12 fork; before it, `scriptRemoveMix` deleted the clip). The backend calls it and checks the clip is still there. | Verified live 2026-12-07 by the other agent (`logs/undo_audit.txt`). | Passed (other agent). | `live-results.md` |
| 39 | Deleting one clip of a mixed pair removes the mix, so `get_mix_params` of the other gives duration 0. | Apply a mix, then a spec without the earlier clip. | - | `live-results.md` |
| 40 | `set_mix_duration(b, n)` keeps the mix centred on the cut (`AlignCenter`). | Change a mix from 13 to 8 frames; read positions as in row 36. | - | `live-results.md` |

## Kinetic text and recipes (not in the smoke runs)

| # | Guess | How to check | Found by hand (before E15) | Result |
|---|---|---|---|---|
| 41 | Kdenlive opens a title from `pieces_title` (one left-aligned item per piece, no `box-width`, extra root attribute `kinetic`) and draws each piece where melt does. | Apply a `kinetic_text` spec; compare the monitor with a melt render of the same title. | - | `live-results.md` |
| 42 | Kdenlive keeps `av.planes=15` and `av.sigmaV` on `avfilter.gblur` given through `add_clip_effect` (its effect XML lists planes 0 to 8 and defaults sigmaV to 10), so titles blur with their alpha. | Apply `blur_in` on a title; read `get_effect_param(clip, "avfilter.gblur", "av.planes")`; look at the soft edge. | - | `live-results.md` |
| 43 | A spec with many title tracks from `kinetic_text` applies in one go (new tracks, many short clips) within the client's timeouts. | Apply a 12-letter `by="letter"` kinetic text (13 tracks). | - | `live-results.md` |
| 44 | `add_clip_effect(clip, "frei0r.alpha0ps_alphaspot", params)` with the parameter names `Shape`, `Position X`, `Size X`, `Tilt`, `Transition width`, `Operation` keeps the values, also `Size X` above 1 (the effect XML caps the slider at 1) and animation strings, and the monitor matches melt. | Apply the iris example from `reference/effects.md` (circle from a corner click, `r` past the frame) and an off-centre ellipse; read `get_effect_param`, compare the monitor with a melt render at frames 0, 2 and 4. | - | `live-results.md` |
| 45 | An effect parameter change (`set_effect_param`) is undone by undo: `undo_last_apply` after changing `blur` `radius` 4 to 10 gives `av.sigma` 4 again. The other agent is fixing params that bypass undo. | `scripts/live_smoke_fx.py`, step row 45. | - | `live-results.md` |
| 46 | With `begin_undo_group` / `end_undo_group` (`scriptBeginUndoGroup` / `scriptEndUndoGroup`) an apply of several operations (effects, volume) moves `undo_status()["index"]` by exactly 1, and the summary says one undo step. | `scripts/live_smoke_fx.py`, step row 46. | - | `live-results.md` |
| 47 | `set_clip_note` / `get_clip_note` (`scriptSetClipNote` / `scriptGetClipNote`) keep the JSON note through a save, so `identity` is `clip notes` and the spec ids come back without the sidecar. | `scripts/live_smoke_fx.py`, step row 47. | - | `live-results.md` |
| 48 | A wipe through `add_mix_of_type(a, b, d, "luma")` and `set_mix_param(b, "resource", <lumas>/HD/<name>.pgm)` plays as the wipe in the monitor, and a later `set_mix_param` with `resource` "" turns it into a dissolve. | Apply a `linear_x` mix, then the same spec with `dissolve`; watch the mix. | - | `live-results.md` |
| 49 | After a cut by hand, both parts carry the clip note; `describe` gives the spec id to the part at the original start and lists the other as hand-made (`identity_report()["copied"]`). | Cut a managed clip in Kdenlive, then `describe`. | - | `live-results.md` |
| 50 | Kdenlive imports the .ass with override tags and its render matches melt. | `kinetic_text(..., by="letter", entrance="pop")`, then `import_subtitle(kt.ass_path, 0, "UTF-8")`; render frames during the entrance and compare with melt `avfilter.subtitles`; open the subtitle editor and check the tags are kept. | - | `live-results.md` |
| 51 | The melt preview (`preview.spec_sheet`) is close to Kdenlive's render of the same spec: `compare_with_render` mean difference per frame, and which frames differ most (motion, effects, mixes, titles, sound fades by ear). | Apply the three-track spec of `tests/test_preview.py` at 1920x1080 with real footage, render in Kdenlive, run `compare_with_render(spec, render)`; record mean and worst frame. | - | `live-results.md` |
| 52 | In the head of a mix the later clip's effects apply and its motion shows the first key held: a clip with `saturation` 0 is grey on every frame of a dissolve, and a clip with `scale` keys from 0.5 is half size in the head. The preview draws the same frame. | `tests/test_preview.py::mixed_pair` with real footage: apply, render frames 44 to 55 (and 48 for the scale case) in Kdenlive; `compare_with_render(spec, render, frames=[44, 48, 52, 55])`; record mean and `worst_box`. | - | `live-results.md` |
| 53 | Keys are source frames: with `in` 20, the backend's `rect` starts at key 20 and the move starts at the clip's cut. | Apply `x` 0 to 100 over 10 frames on a clip with `in` 20; read `get_effect_param(clip, "qtblend", "rect")`; render the cut frame and 5 frames after. | - | `live-results.md` |
| 54 | Kdenlive moves the key at a resized edge (`resizeKeyframes`): adding a mix to an animated clip moves its first key to the new head, and `remove_mix` leaves a key at the old head. The backend writes the keys again after `add_mix`, `set_mix` and `remove_mix`, so `rect` reads the same before and after. | Apply an animated pair, then add, resize and remove the mix; read `rect` of both clips after each step (`tests/test_mixes.py` models it with the fake). | - | `live-results.md` |
| 55 | Kdenlive draws files from a folder with Polish letters: footage, a title, a vector `.json`, and a shader effect whose `shader_path` is the real non-ASCII path (melt's `placebo.shader` drew black on such a path; the filter is being fixed to open it). | Apply the spec of `tests/test_melt_paths.py` with its files in a `Zażółć gęślą` folder; look at one frame of each clip in the monitor and in a render. | - | `live-results.md` |
| 56 | `set_mix_param(b, "softness", "0.25")` sets the MLT value (Kdenlive's mix panel then shows 25) and `invert` "1" runs the wipe the other way; the mix stays intact. | Apply a `linear_x` mix with `softness` 0.25 and `invert` true; read `get_mix_params(b)["params"]`, open the mix panel, render the middle frame of the mix. | - | `live-results.md` |
| 57 | A generator clip (`shaders.generator_clip`) works in Kdenlive: its `color:#000000` source becomes a colour clip (`create_color_clip`), `placebo.shader` draws on it, and an overlay (`vignette`, `film_grain`) composites with its alpha over the track below. | Apply a spec with `gradient_drift` on V1 and `vignette` on V2 over footage; render; compare the middle frame with `preview_frame`. | - | `live-results.md` |
| 58 | `capabilities(backend)` with Kdenlive connected: the ids from `get_available_effects()` have the format of `Spec.kdenlive` (if not, every effect reads as missing). | Run `capabilities` with Kdenlive open; every effect of the friendly table that Kdenlive has must read as present. | - | `live-results.md` |
| 59 | A reframed title file (`variants.reframe`) opens in Kdenlive's title editor with the wrapped lines, the new size and the text centred in its box (since E25 a: one text item per line, each centred by its ink). | Reframe a spec with a long title to 1080 x 1920, apply it to a 1080 x 1920 project, open the title. | - | `live-results.md` |
| 60 | A batch apply (`transport == "batch"`) is one undo step; when a call or its `expect` fails, Kdenlive undoes the group (`rolled_back` true) and the timeline and the undo index are as before. | Apply `tests/test_batch_backend.py`'s `many_clips(20)` and undo once; then apply it with a bad effect id in one clip and compare `describe` and `undo_status` before and after. | - | `live-results.md` |
| 61 | GUESS: after `set_clip_speed` the clip's length is `round(duration * old / new)`; the backend resizes back to the spec duration only when that differs (an `expect` on the duration catches a wrong guess). | Apply a 50-frame clip at speed 0.5, 1.5 and 3; each apply must pass. | - | `live-results.md` |
| 62 | GUESS: `delete_timeline_clip` on a clip with a grouped sound part deletes the sound part too (`requestItemDeletion` of a grouped item). | Apply a video with sound, then a spec without it; `describe` must show no `.audio` part. | - | `live-results.md` |
| 63 | Speed: `scripts/live_timing.py` times one call, a describe, and applies of 7 and 60 operations; goals 2 s for 60 operations and 0.3 s for a describe. | Run the script on a scratch project; paste its table into this row. | - | `live-results.md` |
| 64 | A slipped in point survives a later move, mix and speed change (fork 1ba160fad1; before it, `move_clip`'s read-back of the in point refuses the apply and rolls it back). The backend never deletes and re-inserts a clip to change its in point, so hand-made effects stay. | Apply a clip with `in` 0, apply it with `in` 20 (a slip), then apply it at a new `start`; the last apply must pass with `in` 20. | PASS 2026-12-07 (fork 0a64379127..2c5c2a906a, first live_all run): slip to in 20 kept through a move and a speed change to 2.0; trim_clip, move_clip and set_speed only, the clip id stays, a hand-made brightness stays. The mix case was not part of this run. | `live-results.md` |
| 65 | `get_timeline_clip_info` of a colour clip made by `create_color_clip` gives MLT's resource (`0xrrggbbaa`) as `url`; an empty `url` also works (the note keeps `color:#rrggbb`). A colour clip one hour long in the bin can be cut to any length; `#rrggbbaa` keeps its alpha. | Apply `tests/test_colour_clips.py`'s `spec("#112233", "#44556680")`; read `get_timeline_clip_info` of both; `describe` must give the colour sources and a second apply no operations; render the middle frame. | PASS 2026-12-07 (after fork 2c5c2a906a: before it the url was `<project folder>/0x112233ff`): url `0x112233ff` and `0x44556680`; describe gives `color:#112233` and `color:#44556680`; a second apply gives "No changes"; middle pixel 19,35,50 (about #112233 in the JPEG). | `live-results.md` |
| 66 | GUESS: after a project is saved and opened again, `get_effect_param` gives keyed parameters with clock times (`00:00:00.400=0.5`; Kdenlive saves with `time_format` "clock", `projectitemmodel.cpp`). `same_param(..., fps=)` reads them as frames, and the same spec applies with no operation. | `scripts/live_smoke_fx.py`, step "keys after a reopen (row 66)": its INFO line lists the keys read in clock form. | Answered by fork 2026-12-07 07:12: the saved file has clock times, but a read through the API after a reopen gives frames (`0=0.2;25=0.8;50=0.5`), also after set and undo. The clock-time parsing of E10 stays as a guard. | `live-results.md` |
| 67 | with `install_effect` (fork bb8df463c4) a library generator goes on the clip as `gen.<name>`: `install_effect` is not an undo step; `add_clip_effect(clip, "gen.gradient_drift", {...})` takes `shader_param.*` names and ONE colour `shader_param.color_a` = `0xff8000ff`; `iTime` still runs (no control); a colour change is undone by `undo_last_apply` (reads `0x...` after a set, `0=#aaRRGGBB` after undo). | `scripts/live_smoke_fx.py`, step "library generator as gen.gradient_drift (row 67)"; look at the effect panel (colour button orange) and at two frames 1 s apart (the gradient moves). | PASS 2026-12-07 in `live_smoke_fx.py` (after fork 0a64379127: before it, a colour param in any form became black `0=#00000000`; now a read gives `0=#AARRGGBB` and the frame draws the colour). | `live-results.md` |
| 68 | GUESS (E8): the MCP `render` tool (`checks.kdenlive_render.start_render`) renders the saved scratch project through `render()` with the first usable MP4 H.264 preset and waits; `get_render_jobs` shows the job `finished` with its seconds; an existing file without `overwrite` is refused before Kdenlive is asked; `preflight(render_path=...)` with the connected backend waits for a job started with `wait=False` and then checks the file (frames and rate as the spec). | `scripts/live_compare_render.py` (renders through `start_render`, no melt fallback); then by hand: `start_render(client, path, wait=False)`, `preflight(spec, fps, render_path=path, backend=backend_for(client))`. | - | `live-results.md` |
| 69 | GUESS (E9): `enable_time_remap(clip, True)` on a clip at in point 0 keeps its position and duration (the backend checks both with an `expect`), and its grouped sound part is remapped too; `set_time_remap(clip, map, pitch, 'nearest')` takes a map such as `0=0;25=2;50=3` with key positions in clip frames and source seconds, one undo step each. | Apply `tests/test_remap.py`'s keys spec (`at` 0/25/50, `source` 0/2 s/3 s) to a video with sound; read `get_time_remap` of the clip and of its sound part; `undo_last_apply`. | - | `live-results.md` |
| 70 | GUESS (E9): the time remap panel shows the keys of an applied `remap` (an ease such as `power2.out` as its ease menu names it); the last key sits on the clip's last frame, as Kdenlive writes it one frame after. | Apply the row 69 spec, open the clip's Time Remap panel, screenshot to `F:/kdenlive-work/logs/ui/`. | - | `live-results.md` |
| 71 | GUESS (E9): a speed lane (`ramp([(1, 25), (0.25, 25), (2, 25)])`, `in` 10) plays as in the preview: Kdenlive's render matches `preview.render_video` within the usual difference (`compare_with_render`); with `pitch` true the sound keeps its pitch. | Apply, render with the `render` tool, `compare_with_render(spec, path, fps, frames=[0, 30, 60, 74])`. | - | `live-results.md` |
| 72 | GUESS (E9): removing a remap (`enable_time_remap(clip, False)`) gives the clip the length of the source span it played; the backend resizes it back to the spec duration in the same apply, and the in point is the spec's `in`. | Apply the row 71 spec, then the same spec without the speed track; `describe` must give the spec back. | - | `live-results.md` |
| 73 | GUESS (E17 i): a picture the transform shrinks to a copy 7 px or less on its short side (`preview.thin_pictures`, note `thin_picture`; qtblend's 0.85 steps) draws in Kdenlive as in the preview (faded, rows lost, or not at all), because Kdenlive's Transform is the same qtblend filter. | Apply a 3000 x 30 px white picture at scale 0.25 over black; compare Kdenlive's frame 25 with the preview frame (`frame_difference`). | - | `live-results.md` |
| 74 | GUESS (E25 d): a remap with a hold (two keys on one source time) and a stretch that runs backwards plays in Kdenlive the source frames the preview shows, frame for frame. Rows 69 to 72 use maps that run forwards only; until this row passes the plan counts "time change" (AE13) as part. | Apply a 50 frame clip of a counter video (frame n has luma 16 + 2n) with keys 0 to 0 s, 15 to 0.6 s, 30 to 0.6 s, 49 to 0.2 s; read the source frame Kdenlive shows at frames 10, 22, 29, 40 and 48 (`render_timeline_frame`) and the one the preview shows. | - | `live-results.md` |
| 75 | GUESS (E30): a mix of two clips with sound parts, changed from 20 to 12 frames and then removed by the spec, changes and removes the mix of the sound parts too (Kdenlive's `set_mix_duration` and `remove_mix` on the clip change only the clip's mix; the backend also calls them on the sound part and reads `get_mix_params` back). After each apply: one undo step, the sound parts start and end with their clips, `describe` shows one mix (on the later clip) or none, and a new session finds no changes. | Apply a pair of the A/V test video with a 20-frame mix, then 12, then no mix; read `get_mix_params` of the later clip and of its sound part after each apply. | - | `live-results.md` |
| 76 | GUESS (E32 g): `lower_third` as it comes (no `bar_source`) shows in Kdenlive as in the preview: a colour clip whose Rect mask effect (qtcrop) leaves a box in the lower left, 120, 830, 998, 130 at 1920x1080, and the mask's x keys slide the box in from -480 over 0.4 s; the clip's Transform only fades it out. The effect panel shows the mask with its keyframes, and a second apply changes nothing. | Apply example 3 (`03_component_mount.py`), render frames 13, 17 and 25 with the `render` tool and with `preview.render_frames`, compare the box of the bar colour; open the bar clip's effect panel and screenshot to `F:/kdenlive-work/logs/ui/`. | - | `live-results.md` |
| 77 | GUESS (E19): a clip with `"in": "shot:2"` starts in Kdenlive on the first frame of shot 2 of its source, as in the preview: the index resolves the shot to a frame before the apply, so Kdenlive gets a plain in point; a second apply changes nothing. | Make a 3-shot video (red 1 s, green 1 s, blue 2 s), apply a 25-frame clip with `in` `shot:2`, read the clip's in point (`describe`) and compare frame 0 with the preview. | - | `live-results.md` |

Also confirmed live: `get_clip_properties` no longer deadlocks (under 1 s on clips and
sequences); `add_clip_effect` with an unknown effect id returns false instead of aborting the
program.

## Missing client methods

- `get_clip_note(clip_id) -> str` and `set_clip_note(clip_id, text)`: without them identity
  lives in the sidecar file, which a person can lose or copy without the project.
- An undo group (for example `begin_undo_group(label)` / `end_undo_group()`): without it one
  apply is many undo steps in Kdenlive's history (22 for 7 operations in the first run), and
  only `undo_last_apply()` undoes them together.
- `get_clip_effect_ids(clip_id) -> list[str]`: `get_clip_effects` returns display names, which
  depend on the UI language.
