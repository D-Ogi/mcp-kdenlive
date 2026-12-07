"""Tests for mcp_kdenlive.checks.motion: assertions on the spec, no render needed."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.checks.motion import KINDS, check_motion, sample_clip  # noqa: E402
from mcp_kdenlive.edit import SpecError, beat_frame, ease_value  # noqa: E402

FPS = 25
SIZE = (1920, 1080)


def spec_with(*clips):
    return {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}], "clips": list(clips),
            "markers": []}


def clip(cid, start, duration=100, track="V1", **kw):
    return {"id": cid, "source": "C:/m/x.mp4", "track": track, "start": start, "duration": duration, **kw}


FADE_IN = {"property": "opacity", "from": 0, "to": 1, "duration": "1s", "ease": "none"}
TITLE = clip("title", "2s", "4s", track="V2", animate=[
    FADE_IN,
    {"property": "x", "from": 400, "to": 0, "duration": "1s", "ease": "power2.out"},
])


def check(assertion, *clips, context=None):
    return check_motion(spec_with(*(clips or (TITLE, clip("bg", 0, 200)))), [assertion], FPS, SIZE, context)


def one(assertion, *clips, context=None):
    problems = check(assertion, *clips, context=context)
    assert len(problems) == 1, problems
    p = problems[0]
    assert p.fix and p.fix.endswith(".") and p.where.startswith("assertions[0]")
    return p


# -- sample_clip ---------------------------------------------------------------------------

def test_sample_clip_follows_the_compiler():
    samples = sample_clip(spec_with(TITLE), "title", FPS, SIZE)
    assert len(samples) == 100 and samples[0].frame == 50 and samples[-1].frame == 149
    assert samples[0].opacity == 0 and samples[0].x == 400 and samples[0].w == 1920
    assert samples[10].opacity == pytest.approx(0.4)
    assert samples[10].x == pytest.approx(400 - 400 * ease_value("power2.out", 10 / 25))
    assert samples[25].values() == {"x": 0, "y": 0, "w": 1920, "h": 1080, "opacity": 1, "rotation": 0}


def test_sample_clip_scale_percent_and_rotation():
    c = clip("c", 0, 10, animate=[{"property": "scale", "from": 0.5, "to": 0.5, "duration": 5},
                                  {"property": "y", "from": "10%", "to": "10%", "duration": 5},
                                  {"property": "rotation", "from": 0, "to": 90, "duration": 10, "ease": "none"}])
    s = sample_clip(spec_with(c), "c", FPS, SIZE)
    assert (s[0].x, s[0].y, s[0].w, s[0].h) == (480, 270 + 108, 960, 540)
    assert s[5].rotation == pytest.approx(45)


def test_sample_clip_unknown_id():
    with pytest.raises(SpecError) as info:
        sample_clip(spec_with(TITLE), "nope", FPS, SIZE)
    assert info.value.problems[0].code == "unknown_clip" and "title" in info.value.problems[0].fix


# -- each kind passes and fails ---------------------------------------------------------------

def test_appears_by():
    assert check({"kind": "appearsBy", "clip": "title", "by": "3s"}) == []  # 0.9 reached at frame 72
    p = one({"kind": "appearsBy", "clip": "title", "by": "2.5s"})
    assert p.code == "appears_late" and "frame 73" in p.message and "10 frames" in p.fix
    p = one({"kind": "appearsBy", "clip": "title", "by": "1s"})
    assert p.code == "appears_late" and "starts at frame 50" in p.message
    dim = clip("dim", 0, 50, animate=[{"property": "opacity", "from": 0, "to": 0.5, "duration": 10}])
    p = one({"kind": "appearsBy", "clip": "dim", "by": 40}, dim)
    assert p.code == "not_visible" and "0.500" in p.message


def test_before():
    assert check({"kind": "before", "a": "bg", "b": "title"}) == []
    assert check({"kind": "before", "a": "bg", "b": "title", "gap": "2s"}) == []
    p = one({"kind": "before", "a": "bg", "b": "title", "gap": "3s"})
    assert p.code == "order" and "25 frames" in p.fix
    p = one({"kind": "before", "a": "title", "b": "bg"})
    assert p.code == "order" and "51 frames" in p.fix


def test_stays_in_frame():
    assert check({"kind": "staysInFrame", "clip": "bg"}) == []
    p = one({"kind": "staysInFrame", "clip": "title"})  # starts 400 px right of centre, at opacity 0
    assert p.code == "leaves_frame" and "frame 51" in p.message and "right edge" in p.message
    small = clip("small", 0, 20, animate=[{"property": "scale", "from": 0.5, "to": 0.5, "duration": 1}])
    assert check({"kind": "staysInFrame", "clip": "small", "margin": 0.1}, small) == []
    turned = clip("turned", 0, 20, animate=[{"property": "scale", "from": 0.5, "to": 0.5, "duration": 1},
                                            {"property": "rotation", "from": 0, "to": 90, "duration": 10}])
    p = one({"kind": "staysInFrame", "clip": "turned", "margin": 0.1}, turned)
    assert "top edge" in p.message or "bottom edge" in p.message


def test_still_after():
    assert check({"kind": "stillAfter", "clip": "title", "after": "3s"}) == []
    p = one({"kind": "stillAfter", "clip": "title", "after": "2.5s"})
    assert p.code == "still_moving" and "opacity" in p.message and "until frame 75" in p.fix
    assert check({"kind": "stillAfter", "clip": "title", "after": 75}) == []


def test_on_beat():
    context = {"bpm": 120, "beat_offset": "0.3s"}
    on = clip("on", beat_frame(5, FPS, 120, "0.3s"), 10)
    assert check({"kind": "onBeat", "clip": "on"}, on, context=context) == []
    off = clip("off", beat_frame(5, FPS, 120, "0.3s") + 3, 10)
    p = one({"kind": "onBeat", "clip": "off"}, off, context=context)
    assert p.code == "off_beat" and "'beat:5'" in p.fix
    assert check({"kind": "onBeat", "clip": "off", "tolerance": 3}, off, context=context) == []
    assert one({"kind": "onBeat", "clip": "off"}, off).code == "no_beat_grid"


def test_holds_for():
    assert check({"kind": "holdsFor", "clip": "title", "min": "3s"}) == []
    p = one({"kind": "holdsFor", "clip": "title", "min": "3.5s"})
    assert p.code == "too_short" and "77 frames" in p.message and "11 frames" in p.fix


def test_no_overlap():
    assert check({"kind": "noOverlap", "track": "V1"}) == []
    p = one({"kind": "noOverlap", "track": "V1"}, clip("a", 0, 50), clip("b", 40, 50))
    assert p.code == "overlap" and "10 frames" in p.fix
    p = one({"kind": "noOverlap", "track": "V9"})
    assert p.code == "unknown_track" and "V1, V2" in p.fix


def test_ends_by():
    assert check({"kind": "endsBy", "clip": "title", "by": "6s"}) == []
    p = one({"kind": "endsBy", "clip": "title", "by": "5s"})
    assert p.code == "ends_late" and "25 frames" in p.fix


# -- authoring errors ---------------------------------------------------------------------------

def test_unknown_kind_lists_valid_kinds():
    p = one({"kind": "appearBy", "clip": "title", "by": 10})
    assert p.code == "unknown_kind" and all(k in p.fix for k in KINDS)


def test_unknown_clip_lists_ids():
    p = one({"kind": "endsBy", "clip": "titel", "by": 10})
    assert p.code == "unknown_clip" and "bg, title" in p.fix


def test_missing_and_extra_fields_and_bad_values():
    assert one({"kind": "endsBy", "clip": "title"}).code == "missing_field"
    assert one({"kind": "endsBy", "clip": "title", "by": 1, "at": 2}).code == "unknown_field"
    assert one({"kind": "endsBy", "clip": "title", "by": "soon"}).code == "bad_time"
    assert one({"kind": "appearsBy", "clip": "title", "by": 1, "min_opacity": 2}).code == "bad_value"


def test_bad_spec_returns_its_problems():
    problems = check_motion(spec_with(clip("a", "after:nope", 10)), [], FPS, SIZE)
    assert problems and problems[0].code == "unknown_id"


# -- content box (task 8 part C) ---------------------------------------------------------------

def _title(content=None, y_to=-300):
    clip = {"id": "title", "source": "t.kdenlivetitle", "track": "V1", "start": 0, "duration": 50,
            "animate": [{"property": "y", "from": 0, "to": y_to, "duration": 20}]}
    if content:
        clip["content"] = content
    return {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}


def test_stays_in_frame_uses_the_content_box():
    a = [{"kind": "staysInFrame", "clip": "title"}]
    [p] = check_motion(_title(), a, 25)
    assert p.code == "leaves_frame" and '"content"' in p.fix and "text.content_box" in p.fix
    assert check_motion(_title({"w": 800, "h": 120, "anchor": [0.5, 0.5]}), a, 25) == []
    [p] = check_motion(_title({"w": 800, "h": 120, "anchor": [0.5, 0.2]}), a, 25)
    assert p.code == "leaves_frame" and "content of clip" in p.message and "top edge" in p.message
    s = sample_clip(_title({"w": 800, "h": 120, "anchor": [0.5, 0.5]}), "title", 25)[0]
    assert (s.x, s.y, s.w, s.h) == (560, 480, 800, 120)


def test_bad_content_is_a_problem():
    from mcp_kdenlive.edit import validate
    [p] = validate(_title({"w": 0, "h": 10}), 25)
    assert p.code == "bad_content" and "text.content_box" in p.fix
