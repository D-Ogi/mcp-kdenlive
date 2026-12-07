"""Recipes on clips that give ``end`` in place of ``duration`` (E17 a), and ``generator_clip(end=)`` (E17 d)."""

from __future__ import annotations

import pytest

from mcp_kdenlive.edit import validate
from mcp_kdenlive.edit.recipes import (RecipeError, add_entrance, add_exit, blur_swap, clip_frames, dip_cut,
                                       ken_burns, whip)
from mcp_kdenlive.shaders.library import generator_clip

FPS = 25
CTX = {"bpm": 120.005, "beat_offset": "0.1509s"}


def _title(**fields):
    clip = {"id": "rule", "source": "x.kdenlivetitle", "track": "V2", "start": "beat:6"}
    clip.update(fields)
    return clip


def _keys(clip, prop):
    return [k["at"] for k in next(t for t in clip["animate"] if t["property"] == prop)["keyframes"]]


def test_clip_frames_reads_duration_or_resolves_end():
    assert clip_frames({"id": "a", "start": 0, "duration": "2s"}, FPS) == 50
    assert clip_frames({"id": "a", "start": 10, "end": "3s"}, FPS) == 65
    # beat 6 = frame 79, beat 19 + 0.3 s = frame 249 (A2 context)
    assert clip_frames(_title(end="beat:19+0.3s"), FPS, CTX) == 249 - 79
    spec = {"clips": [{"id": "intro", "source": "a.mp4", "track": "V1", "start": 0, "duration": 40}]}
    assert clip_frames({"id": "b", "start": "after:intro", "end": 100}, FPS, spec=spec) == 60


def test_add_exit_on_a_clip_with_end_matches_the_same_clip_with_duration():
    with_end = add_exit(_title(end="beat:19+0.3s"), "fade_out", FPS, context=CTX)
    with_duration = add_exit(_title(duration=249 - 79), "fade_out", FPS)
    assert _keys(with_end, "opacity") == _keys(with_duration, "opacity")
    assert _keys(with_end, "opacity")[-1] == 249 - 79 - 1
    assert "duration" not in with_end and with_end["end"] == "beat:19+0.3s"


def test_add_exit_without_context_refuses_with_a_fix_line_not_a_key_error():
    with pytest.raises(RecipeError) as err:
        add_exit(_title(end="beat:19"), "fade_out", FPS)
    assert err.value.problem.code == "length_unresolved"
    assert "context=" in err.value.problem.fix
    with pytest.raises(RecipeError) as err:
        add_exit({"id": "x", "start": 0}, "fade_out", FPS)
    assert err.value.problem.code == "no_length"


def test_an_end_before_the_start_says_so_not_missing_context():
    """E25 c: both positions resolve, in the wrong order; the fix line names that, not context=."""
    for end in (40, 50, "beat:3"):
        with pytest.raises(RecipeError) as err:
            clip_frames({"id": "x", "start": 50, "end": end}, FPS, CTX)
        p = err.value.problem
        assert p.code == "end_before_start" and p.where == "clip 'x'"
        assert p.fix == "Move the end of clip 'x' after its start, or give it a duration." and "context=" not in p.fix


def test_add_entrance_works_on_a_clip_with_end():
    clip = add_entrance(_title(end="beat:19"), "fade_up", FPS)
    assert _keys(clip, "opacity")[0] == 0


def test_transitions_read_the_length_from_end_too():
    out_clip = {"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "end": "4s"}
    in_clip = {"id": "b", "source": "b.mp4", "track": "V1", "start": "4s", "duration": "2s"}
    last = 99
    a, _ = blur_swap(out_clip, in_clip, FPS)
    assert _keys(a, "opacity")[-1] == last
    a, _ = whip(out_clip, in_clip, FPS)
    assert _keys(a, "x")[-1] == last
    d = dip_cut(out_clip, FPS)
    assert d["effects"][0]["animate"][0]["keyframes"][-1]["at"] in (last - 3, last - 2, last - 1, last)
    k = ken_burns(out_clip, (0, 0, 1920, 1080), (480, 270, 960, 540), FPS)
    assert _keys(k, "scale")[-1] == last


def test_generator_clip_takes_end_in_place_of_duration(tmp_path):
    clip = generator_clip("gradient_drift", "bg", "V1", 0, end="beat:22", out_dir=tmp_path)
    assert clip["end"] == "beat:22" and "duration" not in clip
    spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}
    assert validate(spec, FPS, CTX) == []
    with pytest.raises(ValueError, match="duration or end"):
        generator_clip("gradient_drift", "bg", "V1", 0, out_dir=tmp_path)
    with pytest.raises(ValueError, match="both"):
        generator_clip("gradient_drift", "bg", "V1", 0, "2s", end="beat:22", out_dir=tmp_path)
    assert generator_clip("gradient_drift", "bg", "V1", 0, "2s", out_dir=tmp_path)["duration"] == "2s"
