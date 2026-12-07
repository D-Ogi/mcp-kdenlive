"""``checks.review``: validate, dry run, key frames, preflight and the phone sheet in one call (E18)."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

from mcp_kdenlive.checks import key_frames, review, review_text
from mcp_kdenlive.edit import validate

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_kdenlive import FakeClientWithUndoGroup  # noqa: E402

FPS = 25


def spec(blur: bool = True) -> dict:
    a = {"id": "a", "source": "color:#203040", "track": "V1", "start": 0, "duration": 40}
    if blur:
        a["effects"] = [{"id": "soft", "effect": "blur", "params": {"radius": 4}}]
    return {"frame_size": [1920, 1080], "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": [a,
                      {"id": "b", "source": "color:#604020", "track": "V1", "start": 40, "duration": 40},
                      {"id": "dot", "source": "color:#ffcc00", "track": "V2", "start": 0, "duration": 80, "animate": [
                          {"property": "scale", "keyframes": [{"at": 0, "value": 0.1}]},
                          {"property": "x", "from": -600, "to": 600, "duration": 40, "ease": "power2.inOut"}]}]}


def test_key_frames_hold_the_cut_the_ends_and_the_fastest_move():
    frames = key_frames(spec(), FPS)
    assert "cut on V1" in frames[40] and "before the cut on V1" in frames[39]
    assert "start a" in frames[0] and "last frame b" in frames[79]
    fastest = [f for f, why in frames.items() if "fastest move dot" in why]
    assert fastest and 19 <= fastest[0] <= 21  # power2.inOut over frames 0 to 40 is fastest in the middle


def test_key_frames_keep_the_most_telling_when_there_are_too_many():
    s = spec()
    s["clips"] += [{"id": f"c{i}", "source": "color:#101010", "track": "V1", "start": 80 + 10 * i, "duration": 10}
                   for i in range(20)]
    frames = key_frames(s, FPS, max_frames=6)
    assert len(frames) == 6
    assert any("fastest move dot" in why for why in frames.values())


def test_a_static_spec_has_no_fastest_move():
    s = spec()
    s["clips"][2]["animate"] = [{"property": "scale", "keyframes": [{"at": 0, "value": 0.1}]}]
    assert not any("fastest move" in r for why in key_frames(s, FPS).values() for r in why)


def _one(animate: list, duration: int = 50) -> dict:
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "logo", "source": "color:#ffcc00", "track": "V1", "start": 10, "duration": duration,
                       "animate": animate}]}


def test_a_fast_turn_and_the_middle_of_a_fast_fade_are_key_frames():
    """E32 c: a turn or a fade without a change of place gave no key frame."""
    turn = key_frames(_one([{"property": "rotation", "from": 0, "to": 90, "duration": 20, "ease": "power2.inOut"}]),
                      FPS)
    assert [f for f, why in turn.items() if "fastest turn logo" in why] in ([19], [20], [21])
    fade = key_frames(_one([{"property": "opacity", "keyframes": [{"at": 0, "value": 0}, {"at": 20, "value": 1}]}]),
                      FPS)
    assert [f for f, why in fade.items() if "fade logo" in why] == [20]  # frames 10 to 30, linear: the middle


def test_a_slow_turn_or_fade_is_not_a_key_frame():
    """E32 c: 'fast' is at least 45 degrees or a whole fade a second; slower is not a moment to look at."""
    # the default ease starts at twice the mean rate: 37.5 degrees a second, 0.625 opacity a second
    slow = _one([{"property": "rotation", "from": 0, "to": 30, "duration": 40},
                 {"property": "opacity", "keyframes": [{"at": 0, "value": 0}, {"at": 80, "value": 1}]}], 100)
    assert not any(r.startswith(("fastest turn", "fade")) for why in key_frames(slow, FPS).values() for r in why)


def test_a_landing_names_its_clip():
    """E32 d: the reason was 'lands' alone."""
    s = _one([{"property": "x", "from": -600, "to": 0, "duration": 13}])
    assert "lands logo" in key_frames(s, FPS)[10 + 13]


WRONG_ARGUMENTS = [("variants.tall", dict(variants={"tall": "abc"})), ("variants.tall", dict(variants={"tall": (0, 0)})),
                   ("variants.tall", dict(variants={"tall": (1080,)})), ("variants.tall", dict(variants={"tall": None})),
                   ("variants.tall", dict(variants={"tall": 5})), ("variants.tall", dict(variants={"tall": (-1080, 1920)})),
                   ("variants", dict(variants=[(1080, 1920)])), ("max_frames", dict(max_frames=0)),
                   ("max_frames", dict(max_frames="16")), ("scale", dict(scale=0)), ("scale", dict(scale="big")),
                   ("beats", dict(beats="x")), ("subtitles", dict(subtitles=5)), ("spec", dict(spec=None)),
                   ("spec", dict(spec=[]))]


@pytest.mark.parametrize("where, kw", WRONG_ARGUMENTS)
def test_a_wrong_argument_is_an_error_with_a_fix_line_and_nothing_runs(tmp_path, where, kw):
    """E32 b: review raised on these."""
    kw = dict(kw)
    r = review(kw.pop("spec", spec()), FPS, tmp_path / "out", phone=False, **kw)
    [p] = r.errors
    assert p.where == where and p.code == "bad_type" and p.fix and not r.ready
    assert r.versions["main"].skipped and not (tmp_path / "out").exists()


@pytest.mark.parametrize("spec_json, variants_json, where", [("[]", "", "spec"), ("null", "", "spec"),
                                                             (None, "[[1080, 1920]]", "variants"),
                                                             (None, '{"main": [1080, 1920]}', "variants.main")])
def test_the_mcp_tool_answers_a_wrong_argument_with_its_problem(tmp_path, spec_json, variants_json, where):
    """E32 b: through MCP the arguments arrive as JSON text."""
    from mcp_kdenlive.tools.edit_spec import run_review
    text = run_review(spec_json or json.dumps(spec()), FPS, variants_json=variants_json, out_dir=str(tmp_path))
    assert f"] {where}: " in text and "Fix: " in text
    assert text.splitlines()[-1].endswith(": not reviewed")


def test_beats_from_the_beat_grid_and_numpy_frames_are_taken(tmp_path):
    import numpy as np

    from mcp_kdenlive.audio_analysis.rhythm import beat_grid
    for beats in (beat_grid(120, 0, 3.2, FPS), list(np.array([0, 12, 25]))):
        r = review(spec(), FPS, tmp_path / "b", beats=beats, max_frames=np.int64(4), phone=False)
        assert not [p for p in r.errors if p.where in ("beats", "max_frames")]


def test_a_variant_named_main_is_refused(tmp_path):
    """E32 a: it replaced the spec itself, and the review then showed only the variant."""
    r = review(spec(), FPS, tmp_path, variants={"main": (1080, 1920)}, phone=False)
    [p] = r.errors
    assert p.code == "reserved_name" and p.where == "variants.main" and "Rename" in p.fix
    assert r.versions["main"].spec["frame_size"] == [1920, 1080]


def test_a_variant_s_problem_is_named_by_the_variant_and_every_problem_has_a_fix(tmp_path):
    r = review(spec(), FPS, tmp_path, variants={"tall": (1080, 1920)}, phone=False)
    tall = [p for p in r.warnings if p.where.startswith("tall: ")]
    assert any(p.code == "pixel_effect_kept" for p in tall), r.warnings
    assert not any(p.code == "pixel_effect_kept" and p.where.startswith("main") for p in r.problems)
    assert all(p.fix for p in r.problems)
    assert r.versions["tall"].spec["frame_size"] == [1080, 1920] and r.versions["tall"].operations > 0
    for v in r.versions.values():
        assert Path(v.sheets["contact"]).is_file() and Path(v.sheets["cuts"]).is_file()
        assert 40 in v.frames
    assert r.ready and r.summary.startswith("ready")


def test_a_version_that_does_not_validate_stops_alone_with_its_validation_problems(tmp_path):
    bad = copy.deepcopy(spec())
    bad["clips"][0]["colour"] = "red"  # an unknown field
    r = review(spec(blur=False), FPS, tmp_path, variants={"other": bad}, phone=False)
    assert not r.ready
    assert [p.code for p in r.errors] == [p.code for p in validate(bad, FPS)]
    assert all(p.where.startswith("other: ") for p in r.errors)
    assert not r.versions["other"].valid and not r.versions["other"].sheets and not (tmp_path / "other").exists()
    assert Path(r.versions["main"].sheets["contact"]).is_file()  # the main spec is still reviewed


def test_one_version_is_not_named_and_the_text_ends_with_the_summary(tmp_path):
    bad = copy.deepcopy(spec())
    bad["clips"][1]["start"] = "after:nobody"
    r = review(bad, FPS, tmp_path, phone=False)
    assert r.errors and not any(p.where.startswith("main: ") for p in r.errors)
    text = review_text(r)
    assert text.splitlines()[-1] == r.summary and "Fix: " in text


@pytest.mark.parametrize("kd_transport", ["batch", "single"], indirect=True)
def test_review_never_changes_the_live_timeline(tmp_path, kd_transport):
    from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
    client = FakeClientWithUndoGroup(project_path=tmp_path / "film.kdenlive")
    client.add_track("V1", False)
    client.add_track("V2", False)
    before = (copy.deepcopy(client.clips), copy.deepcopy(client.bin), list(client.undo_stack))
    r = review(spec(blur=False), FPS, tmp_path / "r", backend=KdenliveBackend(client), phone=False)
    assert r.versions["main"].operations > 0, r.summary
    assert (client.clips, client.bin, client.undo_stack) == before


def test_the_mcp_tool_reviews_a_variant(tmp_path):
    from mcp_kdenlive.tools.edit_spec import run_review
    text = run_review(json.dumps(spec()), FPS, variants_json='{"tall": [1080, 1920]}', out_dir=str(tmp_path))
    assert "tall (1080x1920)" in text.splitlines()[0] and "pixel_effect_kept" in text
    assert (tmp_path / "phone").is_dir()
