"""Lengths in beats, an entrance that ends on a position, ``frame_of`` (E17 c) and a colour per word
in one kinetic line (E17 e). Context of a trial run: 120.005 bpm, first beat at 0.1509 s, 25 fps,
so a beat is 12.4997 frames and beats 4 to 9 are frames 54, 66, 79, 91, 104, 116."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive import variants
from mcp_kdenlive.edit import PositionError, beat_steps, frame_of, length_frames, resolve_positions
from mcp_kdenlive.edit.recipes import RecipeError, add_entrance
from mcp_kdenlive.preview import render_frames
from mcp_kdenlive.text import kinetic_text
from mcp_kdenlive.variants import _ass_args

FPS = 25
CTX = {"bpm": 120.005, "beat_offset": "0.1509s"}
BEATS = {4: 54, 5: 66, 6: 79, 7: 91, 8: 104, 9: 116, 19: 241}
SIZE = (480, 270)
TEXT = "one two three four"


def starts(kt, context=CTX):
    """Resolved start frame of each piece's entrance clip, by piece index."""
    spec = {"tracks": [{"id": t, "kind": "video"} for t in kt.tracks], "clips": kt.clips}
    resolved, problems = resolve_positions(spec, FPS, context)
    assert not problems
    return {int(c["id"].split("_in")[1]): c["start"] for c in resolved["clips"] if "_in" in c["id"]}


def kinetic(tmp_path, **kw):
    args = dict(text=TEXT, family="Arial", size_px=30, box=(20, 100, 440, 60), out_dir=tmp_path, fps=FPS,
                frame_size=SIZE, mode="titles", entrance="fade_up", exit=None, hold=10, context=CTX)
    args.update(kw)
    return kinetic_text(**args)


def test_frame_of_gives_the_frame_of_any_position():
    assert frame_of("beat:19+0.3s", FPS, CTX) == BEATS[19] + 8
    assert frame_of("2s", FPS) == 50
    assert frame_of("after:a", FPS, spec={"clips": [{"id": "a", "start": 10, "duration": 5}]}) == 15
    with pytest.raises(PositionError) as err:
        frame_of("beat:4", FPS)
    assert err.value.problem.code == "no_beat_grid" and "context" in err.value.problem.fix


def test_lengths_in_beats():
    assert length_frames("1beat", FPS, CTX) == 12 and length_frames("2 beats", FPS, CTX) == 25
    assert length_frames("0.5beats", FPS, CTX) == 6 and length_frames("0.5s", FPS) == 13
    assert beat_steps("beat:4", "1beat", 6, FPS, CTX) == [BEATS[n] - 54 for n in range(4, 10)]
    with pytest.raises(PositionError) as err:
        length_frames("1beat", FPS)
    assert err.value.problem.code == "no_beat_grid"


def test_a_stagger_of_one_beat_puts_every_word_on_its_beat(tmp_path):
    kt = kinetic(tmp_path, start="beat:4", stagger="1beat")
    assert starts(kt) == {i: BEATS[4 + i] for i in range(4)}
    # the A2 agent's way: half a second rounds to 13 frames, so word 1 starts a frame after beat 5
    assert starts(kinetic(tmp_path / "s", start="beat:4", stagger="0.5s"))[1] == BEATS[5] + 1


def test_land_at_ends_the_first_entrance_on_the_position(tmp_path):
    kt = kinetic(tmp_path, land_at="beat:5", stagger="1beat", entrance_length="0.4s")
    assert {i: s + 10 for i, s in starts(kt).items()} == {i: BEATS[5 + i] for i in range(4)}
    with pytest.raises(RecipeError) as err:
        kinetic(tmp_path / "b", start="1s", land_at="beat:5")
    assert err.value.problem.code == "start_and_land_at"
    with pytest.raises(RecipeError) as err:
        kinetic(tmp_path / "c", land_at=3, entrance_length="0.4s")
    assert err.value.problem.code == "land_before_entrance"


def test_kinetic_lengths_in_beats(tmp_path):
    kt = kinetic(tmp_path, start="beat:4", stagger="1beat", entrance_length="1beat", hold="2beats",
                 exit="fade_out", exit_length="0.5beats")
    # last word starts on beat 7 (frame 91), lands a beat later (12 frames), holds 25, leaves over 6
    assert kt.duration == (91 - 54) + 12 + 25 + 6
    with pytest.raises(RecipeError) as err:
        kinetic(tmp_path / "n", stagger="1beat", context=None)
    assert err.value.problem.code == "no_beat_grid"


def test_add_entrance_can_land_on_a_position():
    clip = {"id": "rule", "source": "r.json", "track": "V2", "start": "beat:6", "duration": 100}
    out = add_entrance(clip, "fade_up", FPS, land_at="beat:7", context=CTX, duration="0.4s")
    keys = out["animate"][0]["keyframes"]
    assert keys[-1]["at"] == BEATS[7] - BEATS[6] and keys[0]["at"] == BEATS[7] - BEATS[6] - 10
    with pytest.raises(RecipeError) as err:
        add_entrance(clip, "fade_up", FPS, land_at="beat:6", context=CTX)
    assert err.value.problem.code == "land_before_clip"
    with pytest.raises(RecipeError) as err:
        add_entrance(clip, "fade_up", FPS, land_at="beat:7")
    assert err.value.problem.code == "land_at_unresolved"


def test_reframe_replays_beats_and_land_at(tmp_path):
    kt = kinetic(tmp_path, land_at="beat:5", stagger="1beat", entrance_length="0.4s", tracks=["A", "B", "C"])
    spec = {"frame_size": list(SIZE), "tracks": [{"id": t, "kind": "video"} for t in ("A", "B", "C")],
            "clips": kt.clips}
    tall = variants.reframe(spec, (270, 480), fps=FPS, out_dir=tmp_path / "r", context=CTX)
    assert not tall.problems and not [n for n in tall.notes if n.code == "kinetic_not_reframed"]
    resolved, _ = resolve_positions(tall.spec, FPS, CTX)
    got = {int(c["id"].split("_in")[1]): c["start"] for c in resolved["clips"] if "_in" in c["id"]}
    assert got == starts(kt)


def test_reframe_ass_replays_a_beat_stagger_without_a_context(tmp_path):
    kt = kinetic(tmp_path, mode="ass", start="beat:4", stagger="1beat")
    again = variants.reframe_ass(kt.ass_path, (270, 480), out_dir=tmp_path / "r")
    assert not again.problems
    args = _ass_args(again.files[0])
    assert args["start_position"] == "beat:4" and args["beat_grid"]["bpm"] == 120.005

    def times(path):
        return [line.split(",")[1] for line in open(path, encoding="utf-8") if line.startswith("Dialogue:")]
    assert times(again.files[0]) == times(kt.ass_path)


def test_reframe_ass_replays_a_marker_start_from_its_frame(tmp_path):
    """A start or land_at that needs markers or clip ids cannot resolve in reframe_ass (no spec): the
    resolved start frame is replayed, as before E17."""
    ctx = dict(CTX, markers=[{"label": "drop", "at": 60}])

    def times(path):
        return [line.split(",")[1] for line in open(path, encoding="utf-8") if line.startswith("Dialogue:")]
    for kw in ({"start": "marker:drop+0.5s"}, {"land_at": "marker:drop", "entrance_length": "0.4s"}):
        kt = kinetic(tmp_path / str(len(kw)), mode="ass", stagger="1beat", context=ctx, **kw)
        again = variants.reframe_ass(kt.ass_path, (270, 480), out_dir=tmp_path / f"r{len(kw)}")
        assert not again.problems, again.problems
        assert times(again.files[0]) == times(kt.ass_path)


# -- E17 (e): a colour per word ------------------------------------------------------------------------

RED = "#ff0000"


def _red_columns(png):
    a = np.asarray(Image.open(png).convert("RGB")).astype(int)
    red = (a[..., 0] > 150) & (a[..., 1] < 80) & (a[..., 2] < 80)
    white = (a[..., 0] > 150) & (a[..., 1] > 150) & (a[..., 2] > 150)
    return np.nonzero(red.any(axis=0))[0], np.nonzero(white.any(axis=0))[0]


@pytest.mark.parametrize("mode", ["titles", "ass"])
def test_one_word_of_a_line_takes_its_own_colour(tmp_path, mode):
    kt = kinetic(tmp_path, text="NIGHT DRIVE", mode=mode, colours={1: RED}, start=0, context=None,
                 size_px=60, box=(20, 80, 440, 100))
    if mode == "titles":
        spec = {"frame_size": list(SIZE), "tracks": [{"id": t, "kind": "video"} for t in kt.tracks],
                "clips": kt.clips}
        subs = None
    else:
        spec = {"frame_size": list(SIZE), "tracks": [{"id": "V1", "kind": "video"}],
                "clips": [{"id": "bg", "source": "color:#000000", "track": "V1", "start": 0, "duration": 60}]}
        subs = [kt.ass_path]
    render_frames(spec, [kt.duration - 2], tmp_path / "f", FPS, frame_size=SIZE, scale=1.0, subtitles=subs)
    red, white = _red_columns(sorted((tmp_path / "f").glob("*.png"))[0])
    world = kt.layout.pieces[1]
    assert len(red) > 20 and len(white) > 20
    assert red.min() >= world.x - 3 and white.max() < world.x  # DRIVE red, NIGHT white


def test_colours_follow_their_word_through_reframe_and_bad_keys_are_refused(tmp_path):
    kt = kinetic(tmp_path, text="NIGHT DRIVE", colours={"1": RED}, start=0, context=None, tracks=["A", "B", "C"])
    spec = {"frame_size": list(SIZE), "tracks": [{"id": t, "kind": "video"} for t in ("A", "B", "C")],
            "clips": kt.clips}
    tall = variants.reframe(spec, (270, 480), fps=FPS, out_dir=tmp_path / "r")
    xml = next(x for x in (open(c["source"], encoding="utf-8").read() for c in tall.spec["clips"])
               if 'kinetic="full"' in x)
    assert xml.count('font-color="255,0,0,255"') == 1 and ">DRIVE<" in xml.split('font-color="255,0,0,255"')[1]
    with pytest.raises(RecipeError) as err:
        kinetic(tmp_path / "x", text="NIGHT DRIVE", colours={2: RED}, context=None)
    assert err.value.problem.code == "bad_value" and "0 to 1" in err.value.problem.message
