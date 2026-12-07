"""Tests for mcp_kdenlive.edit.animate: GSAP-style motion compiled to MLT animation strings.

No running Kdenlive or melt is needed (tests/test_animate_melt.py checks against melt).
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.edit import (EASE_MAP, AnimateError, MemoryBackend, apply_edit, compile_track,  # noqa: E402
                               compile_transform, describe, ease_value, format_problems, normalize, validate)
from mcp_kdenlive.edit.animate import check_track, parse_ease  # noqa: E402

FPS = 25

# Type chars from MLT 7.42 mlt_animation.c keyframe_type_map, written out by hand.
EXPECTED_CHARS = {
    "sine": "abc", "power1": "def", "power2": "ghi", "power3": "jkl", "power4": "mno", "expo": "pqr",
    "circ": "stu", "back": "vwx", "elastic": "yzA", "bounce": "BCD",
}
ALIASES = {"quad": "power1", "cubic": "power2", "quart": "power3", "quint": "power4"}


def expected_map():
    table = {"none": "", "linear": "", "power0": "", "steps(1)": "|"}
    for family, chars in EXPECTED_CHARS.items():
        table.update({f"{family}.in": chars[0], f"{family}.out": chars[1], f"{family}.inOut": chars[2],
                      family: chars[1]})
    for alias, family in ALIASES.items():
        table.update({f"{alias}.in": table[f"{family}.in"], f"{alias}.out": table[f"{family}.out"],
                      f"{alias}.inOut": table[f"{family}.inOut"], alias: table[family]})
    return table


def parse_animation(text):
    """'0g=0;12=1' -> [(0, 'g', 0.0), (12, '', 1.0)] (first value only for rect strings)."""
    out = []
    for item in text.split(";"):
        head, value = item.split("=", 1)
        digits = "".join(ch for ch in head if ch.isdigit())
        out.append((int(digits), head[len(digits):], value))
    return out


# -- EASE_MAP ---------------------------------------------------------------------------

def test_ease_map_has_exact_type_chars():
    assert EASE_MAP == expected_map()
    natives = {c for c in EASE_MAP.values() if c not in ("", "|")}
    assert len(natives) == 30


@pytest.mark.parametrize("name", sorted(expected_map()))
def test_type_char_sits_on_keyframe_that_starts_the_segment(name):
    track = {"property": "x", "from": 0, "to": 1, "start": 5, "duration": 10, "ease": name}
    char = expected_map()[name]
    assert compile_track(track, FPS).animation == f"5{char}=0;15=1"


def test_three_keyframes_with_different_eases():
    track = {"property": "x", "keyframes": [
        {"at": 0, "value": 0},
        {"at": 12, "value": 100, "ease": "power2.in"},
        {"at": "1s", "value": 50, "ease": "bounce.out"},
    ]}
    result = compile_track(track, FPS)
    assert result.animation == "0g=0;12C=100;25=50"
    assert not result.baked and result.notes == []


def test_four_keyframes_with_linear_and_default_ease():
    track = {"property": "x", "keyframes": [
        {"at": 0, "value": 0}, {"at": 10, "value": 1.5}, {"at": 20, "value": 1.5, "ease": "none"},
        {"at": 30, "value": -2, "ease": "expo.inOut"}]}
    assert compile_track(track, FPS).animation == "0e=0;10=1.5;20r=1.5;30=-2"


def test_aliases_and_bare_family_names_canonicalise():
    assert parse_ease("quad").name == "power1.out"
    assert parse_ease("cubic.inOut").name == "power2.inOut"
    assert parse_ease("linear").name == "none"
    assert parse_ease("back.out( 2 )").name == "back.out(2)"


@pytest.mark.parametrize("bad", ["power5.out", "sine.sideways", "spring(2)", "steps(0)", "steps(1.5)",
                                 "cubic-bezier(2,0,0,1)", "power2(3)", "", None, "elastic.out(1,2,3)"])
def test_unknown_eases_are_rejected(bad):
    with pytest.raises(ValueError):
        parse_ease(bad)


# -- ease_value ------------------------------------------------------------------------

ALL_EASES = sorted(expected_map()) + [
    "spring(0.3,2)", "spring(1,3)", "spring(2,1)", "spring(0,1)", "cubic-bezier(0.4,0,0.2,1)",
    "cubic-bezier(0.68,-0.55,0.27,1.55)", "back.out(2.5)", "back.inOut(1)", "elastic.out(1,0.3)",
    "elastic.in(1.5)", "elastic.inOut(0.5,0.2)", "steps(3)",
]


@pytest.mark.parametrize("name", ALL_EASES)
def test_ease_value_starts_at_0_and_ends_at_1(name):
    assert ease_value(name, 0) == 0
    assert ease_value(name, 1) == 1


@pytest.mark.parametrize("name, t, value", [
    ("power2.in", 0.5, 0.125), ("sine.inOut", 0.5, 0.5), ("power1.out", 0.5, 0.75), ("power1.in", 0.5, 0.25),
    ("power4.out", 0.5, 1 - 0.5 ** 5), ("expo.in", 0.5, 2 ** -5), ("circ.out", 0.5, 0.75 ** 0.5),
    ("bounce.out", 0.5, 0.765625), ("back.out", 0.5, 1.0876975), ("back.out(3)", 0.5, 1.25),
    ("sine.in", 0.5, 1 - 0.5 ** 0.5), ("none", 0.3, 0.3), ("steps(4)", 0.6, 0.5),
    ("cubic-bezier(0,0,1,1)", 0.37, 0.37), ("elastic.out", 0.5, 1.015625),
])
def test_ease_value_known_points(name, t, value):
    assert ease_value(name, t) == pytest.approx(value, abs=1e-6)


def test_spring_overshoots_when_underdamped_only():
    under = max(ease_value("spring(0.3,2)", t / 100) for t in range(101))
    critical = max(ease_value("spring(1,2)", t / 100) for t in range(101))
    assert under > 1.2 and critical <= 1.0


# -- baking ----------------------------------------------------------------------------

@pytest.mark.parametrize("ease", ["spring(0.4,3)", "cubic-bezier(0.68,-0.55,0.27,1.55)", "back.out(2.5)",
                                  "elastic.out(1,0.4)"])
def test_baked_segment_matches_ease_value_at_every_frame(ease):
    track = {"property": "x", "from": 10, "to": 110, "start": 3, "duration": 20, "ease": ease}
    result = compile_track(track, FPS)
    assert result.baked
    keys = parse_animation(result.animation)
    assert [k[0] for k in keys] == list(range(3, 24))
    assert all(k[1] == "" for k in keys)
    for frame, _char, value in keys:
        expected = 10 + 100 * ease_value(ease, (frame - 3) / 20, 20 / FPS)
        assert float(value) == pytest.approx(expected, abs=1e-5)
    assert any(n.code == "baked" and n.fix for n in result.notes)


def test_plain_back_is_native_with_note_and_exact_bakes():
    track = {"property": "x", "from": 0, "to": 1, "duration": 10, "ease": "back.out"}
    native = compile_track(track, FPS)
    assert native.animation == "0w=0;10=1" and not native.baked
    assert [n.code for n in native.notes] == ["curve_differs"]
    exact = compile_track(track, FPS, exact=True)
    assert exact.baked and len(parse_animation(exact.animation)) == 11
    assert compile_track(dict(track, exact=True), FPS).baked


def test_steps_compile_to_discrete_keys():
    track = {"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "steps(4)"}
    result = compile_track(track, FPS)
    assert result.animation == "0|=0;3|=25;5|=50;8|=75;10=100"
    assert not result.baked


def test_more_steps_than_frames_samples_gsap_at_each_frame():
    track = {"property": "x", "from": 0, "to": 1, "duration": 3, "ease": "steps(10)"}
    keys = parse_animation(compile_track(track, FPS).animation)
    frames = [k[0] for k in keys]
    assert frames == [0, 1, 2, 3] and len(set(frames)) == len(frames)
    for frame, char, value in keys[:-1]:
        assert char == "|"
        assert float(value) == pytest.approx(ease_value("steps(10)", frame / 3))
    assert keys[1][2] == "0.3" and keys[-1] == (3, "", "1")


# -- clamped overshoot -------------------------------------------------------------------

@pytest.mark.parametrize("ease, warns", [("back.out", True), ("elastic.inOut", True), ("spring(0.3,2)", True),
                                         ("spring(1,2)", False), ("power2.out", False), ("bounce.out", False)])
def test_clamped_overshoot_warning(ease, warns):
    track = {"property": "opacity", "from": 0, "to": 1, "duration": 12, "ease": ease}
    notes = compile_track(track, FPS, clamped=True).notes
    found = [n for n in notes if n.code == "overshoot_clipped"]
    assert bool(found) == warns
    for n in found:
        assert "power2.out" in n.fix and "frames 0-12" in n.fix
    assert not [n for n in compile_track(track, FPS).notes if n.code == "overshoot_clipped"]


# -- compile_transform -------------------------------------------------------------------

def test_transform_same_ease_and_timing_stays_native():
    tracks = [{"property": "x", "from": 0, "to": "10%", "duration": 10, "ease": "expo.out"},
              {"property": "opacity", "from": 0, "to": 1, "duration": 10, "ease": "expo.out"},
              {"property": "rotation", "from": 0, "to": 90, "duration": 10, "ease": "sine.inOut"}]
    result = compile_transform(tracks, FPS, (1920, 1080))
    assert result.rect == "0q=0 0 1920 1080 0;10=192 0 1920 1080 1"
    assert result.rotation == "0c=0;10=90"
    assert not result.baked and result.baked_segments == [] and result.notes == []


def test_transform_scale_about_anchor_and_hold():
    tracks = [{"property": "scale", "keyframes": [{"at": 0, "value": 1}, {"at": 10, "value": 2, "ease": "power2.out"},
                                                  {"at": 20, "value": 2}]},
              {"property": "y", "keyframes": [{"at": 10, "value": 0}, {"at": 20, "value": -100, "ease": "power1.in"}]}]
    centre = compile_transform(tracks, FPS, (100, 50))
    assert centre.rect == "0h=0 0 100 50 1;10d=-50 -25 200 100 1;20=-50 -125 200 100 1"
    corner = compile_transform(tracks[:1], FPS, (100, 50), anchor=(0, 0))
    assert corner.rect == "0h=0 0 100 50 1;10=0 0 200 100 1;20=0 0 200 100 1"  # a hold needs no type


def test_transform_different_eases_on_overlapping_segments_are_baked():
    tracks = [{"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "expo.out"},
              {"property": "opacity", "keyframes": [{"at": 0, "value": 0}, {"at": 5, "value": 1, "ease": "none"},
                                                    {"at": 20, "value": 1}]}]
    result = compile_transform(tracks, FPS, (1920, 1080))
    assert result.baked
    assert [(a, b) for a, b, _ in result.baked_segments] == [(0, 5), (5, 10)]
    keys = parse_animation(result.rect)
    assert [k[0] for k in keys] == list(range(0, 11)) + [20]  # 10-20 holds, so it stays one segment
    assert keys[5][2] == f"{100 * ease_value('expo.out', 0.5):.6f}".rstrip("0") + " 0 1920 1080 1"
    notes = [n for n in result.notes if n.code == "baked_segment"]
    assert len(notes) == 2
    assert "x moves over frames 0-10" in notes[0].message
    assert notes[0].fix.startswith("Give x and opacity the same ease and the same keyframe times")


def test_transform_same_timing_different_eases_is_baked_with_reason():
    tracks = [{"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "expo.out"},
              {"property": "opacity", "from": 0, "to": 1, "duration": 10, "ease": "sine.out"}]
    result = compile_transform(tracks, FPS, (1920, 1080))
    [(first, last, reason)] = result.baked_segments
    assert (first, last) == (0, 10)
    assert "different eases" in reason and "expo.out" in reason and "sine.out" in reason


def test_transform_opacity_is_clamped():
    result = compile_transform([{"property": "opacity", "from": 0, "to": 1, "duration": 10, "ease": "back.out"}],
                               FPS, (1920, 1080))
    assert "overshoot_clipped" in [n.code for n in result.notes]


def test_transform_without_rect_properties():
    result = compile_transform([{"property": "rotation", "from": 0, "to": 45, "duration": 5}], FPS)
    assert result.rect is None and result.rotation == "0e=0;5=45"


def test_transform_rejects_bad_input():
    with pytest.raises(AnimateError) as info:
        compile_transform([{"property": "x", "from": 0, "to": 1, "duration": 5},
                           {"property": "x", "from": 0, "to": 1, "duration": 5},
                           {"property": "skew", "from": 0, "to": 1, "duration": 5}], FPS)
    assert {p.code for p in info.value.problems} == {"duplicate_property", "bad_property"}


@pytest.mark.parametrize("track, code", [
    ({"property": "x", "from": 0, "to": 1, "duration": 5, "ease": "wobble"}, "bad_ease"),
    ({"property": "x", "from": 0, "to": 1, "duration": "soon"}, "bad_time"),
    ({"property": "x", "from": 0, "to": 1, "duration": 0}, "bad_duration"),
    ({"property": "x", "from": 0, "to": 1}, "missing_field"),
    ({"property": "x", "keyframes": [{"at": 10, "value": 0}, {"at": 5, "value": 1}]}, "keyframe_order"),
    ({"property": "x", "keyframes": [{"at": 0, "value": 0}, {"at": 500, "value": 1}]}, "keyframe_outside"),
    ({"property": "opacity", "from": 0, "to": "50%", "duration": 5}, "bad_value"),
    ({"property": "x", "from": 0, "to": 1, "duration": 5, "eas": "power2.out"}, "unknown_field"),
    ({"property": "x", "keyframes": [{"at": 0, "value": 0}], "to": 1}, "mixed_forms"),
    ({"property": "x", "keyframes": []}, "bad_type"),
])
def test_check_track_problems_have_fix(track, code):
    problems = check_track(track, FPS, "clip 'a'.animate[0]", clip_duration=100)
    assert code in [p.code for p in problems]
    for p in problems:
        assert p.fix.strip() and "{where}" not in p.fix and p.where.startswith("clip 'a'.animate[0]")


def test_typo_in_track_names_nearest_field():
    [p] = check_track({"property": "x", "from": 0, "to": 1, "duration": 5, "eas": "power2.out"}, FPS, "t")
    assert p.fix == "Rename t.eas to 'ease'."


# -- spec integration -------------------------------------------------------------------

def spec_with_animation(ease="power2.out"):
    return {
        "tracks": [{"id": "V1", "kind": "video"}],
        "clips": [{"id": "title", "source": "C:/m/title.png", "track": "V1", "start": 0, "duration": "2s",
                   "animate": [{"property": "opacity", "from": 0, "to": 1, "duration": "0.5s", "ease": ease},
                               {"property": "x", "keyframes": [{"at": 0, "value": "-10%"},
                                                               {"at": 13, "value": 0, "ease": ease}]}]},
                  {"id": "bg", "source": "C:/m/bg.mp4", "track": "V1", "start": "after:title", "duration": 50}],
    }


def test_normalize_puts_animate_in_canonical_form():
    clip = normalize(spec_with_animation("cubic"), FPS)["clips"][0]
    assert clip["animate"] == [
        {"property": "x", "keyframes": [{"at": 0, "value": "-10%", "ease": "power1.out"},
                                        {"at": 13, "value": 0, "ease": "power2.out"}]},
        {"property": "opacity", "keyframes": [{"at": 0, "value": 0, "ease": "none"},
                                              {"at": 13, "value": 1, "ease": "power2.out"}]},
    ]
    assert clip["animation"] == {"rect": "0h=-192 0 1920 1080 0;13=0 0 1920 1080 1", "rotation": None}


def test_apply_with_animate_round_trips_and_is_idempotent():
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, spec_with_animation(), FPS)
    assert result.ok, format_problems(result.problems)
    assert [op.kind for op in result.operations] == ["add_track", "insert_clip", "insert_clip", "set_animation"]
    assert describe(b) == normalize(spec_with_animation(), FPS)
    again = apply_edit(b, spec_with_animation(), FPS)
    assert again.operations == [] and len(b.transactions) == 1
    assert apply_edit(b, describe(b), FPS).operations == []


def test_changing_an_ease_is_one_set_animation():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec_with_animation(), FPS)
    result = apply_edit(b, spec_with_animation("expo.out"), FPS)
    assert [op.kind for op in result.operations] == ["set_animation"]
    assert result.operations[0].args["rect"].startswith("0q=")
    spec = spec_with_animation()
    del spec["clips"][0]["animate"]
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["set_animation"]
    assert describe(b)["clips"][0]["animation"] is None


def test_apply_returns_animation_notes():
    result = apply_edit(MemoryBackend(fps=FPS), spec_with_animation("back.out"), FPS)
    assert result.ok
    assert {"overshoot_clipped", "curve_differs", "baked_segment"} >= {n.code for n in result.notes}
    assert "overshoot_clipped" in [n.code for n in result.notes]
    assert all(n.where.startswith("clip 'title' ") for n in result.notes)


def test_frame_size_comes_from_the_backend():
    b = MemoryBackend(fps=FPS, frame_size=(1080, 1920))
    apply_edit(b, spec_with_animation(), FPS)
    assert describe(b)["clips"][0]["animation"]["rect"] == "0h=-108 0 1080 1920 0;13=0 0 1080 1920 1"
    spec = dict(spec_with_animation(), frame_size=[1920, 1080])
    result = apply_edit(b, spec, FPS)
    assert [p.code for p in result.problems] == ["frame_size_mismatch"]


@pytest.mark.parametrize("mutate, code", [
    (lambda c: c["animate"][0].update(ease="wobble.out"), "bad_ease"),
    (lambda c: c["animate"][0].update(property="blur"), "bad_property"),
    (lambda c: c["animate"].append({"property": "x", "from": 0, "to": 1, "duration": 5}), "duplicate_property"),
    (lambda c: c["animate"][0].update(duration="3s"), "keyframe_outside"),
    (lambda c: c.update(animate={"property": "x"}), "bad_type"),
    (lambda c: c["animate"][1]["keyframes"][1].update(valeu=3), "unknown_field"),
])
def test_validate_checks_animate(mutate, code):
    spec = spec_with_animation()
    mutate(spec["clips"][0])
    problems = validate(spec, FPS)
    assert code in [p.code for p in problems], format_problems(problems)
    assert all(p.fix and p.where.startswith("clip 'title'.animate") for p in problems)


def test_shift_keyframes_moves_frame_keys_only():
    from mcp_kdenlive.edit.animate import is_keyframed, shift_keyframes
    assert shift_keyframes("0h=0 0 10 10 1;10~=1;25|=2;-1=3", 20) == "20h=0 0 10 10 1;30~=1;45|=2;-1=3"
    assert shift_keyframes("0.5", 20) == "0.5" and shift_keyframes(7, 20) == 7 and not is_keyframed("a=b")
    assert shift_keyframes("0=1", 0) == "0=1"
