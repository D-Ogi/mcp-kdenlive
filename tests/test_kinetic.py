"""Kinetic text and motion recipes: layout, tracks, holds, merging, and pixels through melt."""

from __future__ import annotations

import os
import subprocess
import unicodedata

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, normalize, validate
from mcp_kdenlive.edit.recipes import (RecipeError, add_entrance, add_exit, blur_swap, colour_flood, dip_cut,
                                       ken_burns, load_recipes, punch_in, whip)
from mcp_kdenlive.text import check_holds, hold_time, kinetic_text, pieces_title, split_layout, wrap
from mcp_kdenlive.preview.render import IMAGE_FORMAT  # an explicit image format (E33)
from mcp_kdenlive.vector.render import _melt

FPS = 25
SIZE = (320, 180)
POLISH = "Zażółć gęślą jaźń"


# -- layout -----------------------------------------------------------------------------------------

def test_layout_wraps_like_wrap_and_keeps_polish_letters_whole():
    decomposed = unicodedata.normalize("NFD", POLISH)
    layout = split_layout(decomposed, "Arial", 40, (10, 10, 300, 160), by="letter")
    assert [p.text for p in layout.pieces] == [ch for ch in POLISH if ch != " "]
    words = split_layout(POLISH + " " + POLISH, "Arial", 40, (10, 10, 300, 160), by="word")
    assert words.lines == list(wrap(POLISH + " " + POLISH, "Arial", 40, 300))
    assert len(words.lines) > 1 and all(p.text in words.lines[p.line].split() for p in words.pieces)
    first = [p for p in words.pieces if p.line == 0]
    assert all(a.x + a.w < b.x for a, b in zip(first, first[1:]))


def test_alignment_in_the_box():
    centre = split_layout("Hamburg", "Arial", 40, (0, 0, 320, 180), by="line").pieces[0]
    assert abs(centre.x + centre.w / 2 - 160) < 0.5 and abs(centre.y + centre.h / 2 - 90) < 0.5
    left = split_layout("Hamburg", "Arial", 40, (20, 0, 280, 180), by="line", align="left", valign="top").pieces[0]
    assert (left.x, left.y) == (20, 0)


# -- kinetic text -----------------------------------------------------------------------------------

def kinetic(tmp_path, **kw):
    args = dict(text="one two three", family="Arial", size_px=40, box=(10, 60, 300, 60), out_dir=tmp_path, fps=FPS,
                frame_size=SIZE, mode="titles")
    args.update(kw)
    return kinetic_text(**args)


def test_tracks_are_one_for_still_pieces_plus_the_most_moving_at_once(tmp_path):
    k = kinetic(tmp_path)  # blur_in: 5 frames, words 2 frames apart -> 3 move at once
    assert k.tracks_needed == 4 and k.tracks == ["KT1", "KT2", "KT3", "KT4"]
    assert kinetic(tmp_path / "s", stagger="0.2s").tracks_needed == 2
    assert kinetic(tmp_path / "l", text="Nova", by="letter", entrance="scale_settle").tracks_needed == 5
    with pytest.raises(ValueError, match="needs 4 tracks"):
        kinetic(tmp_path / "t", tracks=["V3", "V4"])


def test_clips_follow_each_other_and_hold_for_reading(tmp_path):
    k = kinetic(tmp_path, start="1s", last=True)
    spec = {"tracks": [{"id": t, "kind": "video"} for t in k.tracks], "clips": k.clips}
    assert validate(spec, FPS) == []
    result = apply_edit(MemoryBackend(fps=FPS), spec, FPS)
    assert result.ok and result.notes == []
    clips = {c["id"]: c for c in normalize(spec, FPS)["clips"]}
    assert clips["kt_in0"]["start"] == 25
    full = clips["kt_still2"]
    assert full["start"] == clips["kt_in2"]["start"] + clips["kt_in2"]["duration"]  # lands, then holds
    assert full["duration"] == k.hold == 50  # last line: 2 s
    assert clips["kt_out0"]["start"] == full["start"] + full["duration"]
    assert check_holds(normalize(spec, FPS), FPS) == []


def test_check_holds_reports_short_titles(tmp_path):
    k = kinetic(tmp_path, hold="0.5s")
    spec = normalize({"tracks": [{"id": t, "kind": "video"} for t in k.tracks], "clips": k.clips}, FPS)
    [p] = check_holds(spec, FPS)
    assert p.code == "short_hold" and "frame(s) longer" in p.fix and "(the last title)" in p.message
    assert hold_time("one two three") == pytest.approx(1.4) and hold_time("one", last=True) == 2.0
    title = tmp_path / "t.kdenlivetitle"
    title.write_text(pieces_title(split_layout("a b c d e", "Arial", 40, (0, 0, 320, 180)).pieces, "Arial", 40, SIZE,
                                  50), encoding="utf-8")
    clip = {"id": "t", "source": str(title), "track": "V1", "start": 0, "duration": 50,
            "animate": [{"property": "opacity", "keyframes": [{"at": 0, "value": 0}, {"at": 10, "value": 1},
                                                              {"at": 40, "value": 1}, {"at": 49, "value": 0}]}]}
    spec = normalize({"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}, FPS)
    [p] = check_holds(spec, FPS, last="other")
    assert "fully visible 1.24 s; 5 word(s) need 2.00 s" in p.message


# -- recipes ----------------------------------------------------------------------------------------

CLIP = {"id": "t", "source": "t.png", "track": "V1", "start": 0, "duration": 50}


def test_recipe_library_numbers():
    recipes = load_recipes()
    entrances = [r for r in recipes.values() if r["kind"] == "entrance"]
    exits = [r for r in recipes.values() if r["kind"] == "exit"]
    assert {r["id"] for r in entrances} == {"blur_in", "fade_up", "grey_to_ink", "scale_settle", "slide_in", "pop"}
    assert {r["id"] for r in exits} == {"blur_out", "fade_out", "drop"}
    from mcp_kdenlive.edit.spec import parse_seconds
    assert all(0.13 <= float(parse_seconds(r["duration"], FPS)) <= 0.6 for r in entrances)
    assert all(r["stagger"]["letter"] == 1 and 0.06 <= float(parse_seconds(r["stagger"]["word"], FPS)) <= 0.12
               for r in entrances)


def test_entrance_and_exit_share_one_track_per_property_and_compile_natively():
    clip = add_exit(add_entrance(CLIP, "fade_up", FPS), "drop", FPS)
    assert [t["property"] for t in clip["animate"]] == ["opacity", "y"]
    spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}
    assert apply_edit(MemoryBackend(fps=FPS), spec, FPS).notes == []  # no baked segment
    both = add_exit(add_entrance(CLIP, "blur_in", FPS), "blur_out", FPS)
    [blur] = both["effects"]
    assert [k["at"] for k in blur["animate"][0]["keyframes"]] == [0, 5, 46, 49]
    with pytest.raises(RecipeError, match="over frames"):
        add_entrance(add_entrance(CLIP, "blur_in", FPS), "fade_up", FPS)


def test_slide_direction_and_pivot():
    left = add_entrance(CLIP, "slide_in", FPS, direction="left", distance=50)
    assert left["animate"][1]["property"] == "x" and left["animate"][1]["keyframes"][0]["value"] == -50
    up = add_entrance(CLIP, "slide_in", FPS, direction="up")
    assert up["animate"][1]["property"] == "y" and up["animate"][1]["keyframes"][0]["value"] == -80
    with pytest.raises(RecipeError, match="direction"):
        add_entrance(CLIP, "slide_in", FPS, direction="north")
    pinned = add_entrance(CLIP, "scale_settle", FPS, frame_size=SIZE, pivot=(260, 40))
    x = next(t for t in pinned["animate"] if t["property"] == "x")
    assert x["keyframes"][0]["value"] == pytest.approx((1 - 1.12) * (260 - 160))


def test_transition_recipes_build_valid_clips(tmp_path):
    a, b = dict(CLIP, id="a"), dict(CLIP, id="b", start=50)
    out = [dip_cut(a, FPS), *blur_swap(a, b, FPS), *whip(a, b, FPS, SIZE), punch_in(a, 20, FPS, SIZE, focus=(80, 45)),
           ken_burns(a, (0, 0, 160, 90), (160, 90, 160, 90), FPS, SIZE),
           colour_flood("#3060ff", "flood", "V1", 0, 50, tmp_path, FPS, SIZE)]
    for clip in out:
        spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}
        assert validate(spec, FPS) == [], clip["id"]
    assert dip_cut(a, FPS)["effects"][0]["animate"][0]["keyframes"][1] == {"at": 47, "value": 0.6, "ease": "steps(1)"}


# -- pixels through melt ------------------------------------------------------------------------------

needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def render(tmp_path, clip, frames, name="r"):
    """Render one clip with its compiled motion (qtblend rect) and effects; RGBA frames."""
    prof = tmp_path / "p.profile"
    prof.write_text("width=320\nheight=180\nframe_rate_num=25\nframe_rate_den=1\nprogressive=1\nsample_aspect_num=1\n"
                    "sample_aspect_den=1\ndisplay_aspect_num=16\ndisplay_aspect_den=9\ncolorspace=709\n")
    clip = dict(clip, start=0)  # alone, without the clip its start may be anchored to
    c = normalize({"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}, FPS, frame_size=SIZE)["clips"][0]
    args = []
    if c.get("animation"):
        args += ["-attach", "qtblend", f"rect={c['animation']['rect']}"]
    for e in c.get("effects", []):
        args += ["-attach", e["mlt"]["service"]] + [f"{k}={v}" for k, v in e["mlt"]["properties"].items()]
    melt = _melt(None)
    out = tmp_path / f"{name}_%03d.png"
    subprocess.run([str(melt), "-profile", str(prof), str(clip["source"]), f"out={c['duration'] - 1}", *args,
                    "-consumer", f"avformat:{out}", "vcodec=png", "pix_fmt=rgba", "mlt_image_format=rgba"],
                   env=dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"]),
                   capture_output=True, timeout=120, check=True)
    return {f: np.asarray(Image.open(tmp_path / f"{name}_{f + 1:03d}.png").convert("RGBA")).astype(int) for f in frames}


def ink(a, threshold=128):
    ys, xs = np.nonzero(a[:, :, 3] > threshold)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


@needs_melt
def test_melt_draws_each_polish_letter_inside_its_piece(tmp_path):
    layout = split_layout(POLISH, "Arial", 40, (0, 0, 320, 180), by="letter")
    title = tmp_path / "t.kdenlivetitle"
    title.write_text(pieces_title(layout.pieces, "Arial", 40, SIZE, 5), encoding="utf-8")
    frame = render(tmp_path, {"id": "t", "source": str(title), "track": "V1", "start": 0, "duration": 5}, [0])[0]
    x0, y0, x1, y1 = ink(frame)
    first, last = layout.pieces[0], layout.pieces[-1]
    assert first.x - 1 <= x0 <= first.x + 4 and last.x + last.w - 4 <= x1 <= last.x + last.w + 2
    assert first.y <= y0 and y1 <= first.y + first.h
    for p in layout.pieces:  # ink inside every piece's columns
        assert (frame[int(p.y):int(p.y + p.h), int(p.x) + 1:int(p.x + p.w), 3] > 128).any(), p.text


@needs_melt
def test_melt_scale_settle_grows_the_word_in_place(tmp_path):
    k = kinetic(tmp_path, text="three", entrance="scale_settle", exit=None, hold=5)
    clip = next(c for c in k.clips if c["id"] == "kt_in0")
    frames = render(tmp_path, clip, [4, 12])
    (a0, b0, a1, b1), (c0, d0, c1, d1) = ink(frames[4], 40), ink(frames[12], 40)
    assert abs((a0 + a1) / 2 - (c0 + c1) / 2) <= 1.5 and abs((b0 + b1) / 2 - (d0 + d1) / 2) <= 1.5
    assert (a1 - a0) > (c1 - c0)  # still larger at frame 4


@needs_melt
def test_melt_grey_to_ink_starts_grey(tmp_path):
    k = kinetic(tmp_path, text="ink", entrance="grey_to_ink", exit=None, hold=5, colour="#ff0000")
    clip = next(c for c in k.clips if c["id"] == "kt_in0")
    f = render(tmp_path, clip, [0, 7])
    first = f[0][f[0][:, :, 3] == 255][:, :3].mean(axis=0)
    later = f[7][f[7][:, :, 3] == 255][:, :3].mean(axis=0)
    assert abs(first[0] - first[1]) < 10 and first[0] > 150  # light grey
    assert later[0] > 200 and later[1] < 60  # red again


def picture(tmp_path):
    img = np.zeros((180, 320, 3), np.uint8)
    img[:, :] = (40, 40, 40)
    img[0:20, 0:20] = (255, 0, 0)  # top-left marker
    img[80:100, 150:170] = (0, 255, 0)  # centre marker
    Image.fromarray(img).save(tmp_path / "pic.png")
    return str(tmp_path / "pic.png")


@needs_melt
def test_melt_dip_cut_darkens_the_last_three_frames(tmp_path):
    clip = dip_cut({"id": "a", "source": picture(tmp_path), "track": "V1", "start": 0, "duration": 20}, FPS)
    f = render(tmp_path, clip, [16, 17, 19])
    assert f[16][40, 40][0] == pytest.approx(40, abs=3)
    assert f[17][40, 40][0] == pytest.approx(24, abs=3) and f[19][40, 40][0] == pytest.approx(24, abs=3)


@needs_melt
def test_melt_ken_burns_and_punch_in_frame_the_boxes(tmp_path):
    src = picture(tmp_path)
    clip = ken_burns({"id": "k", "source": src, "track": "V1", "start": 0, "duration": 20},
                     (0, 0, 160, 90), (80, 45, 160, 90), FPS, SIZE)
    f = render(tmp_path, clip, [0, 19], "k")
    assert f[0][1, 1][0] > 200 and f[0][37, 37][0] > 200 and f[0][43, 43][0] < 100  # 20 px marker now 40 px
    assert f[19][90, 160][1] > 200  # the green centre marker stays in the middle
    clip = punch_in({"id": "p", "source": src, "track": "V1", "start": 0, "duration": 20}, 10, FPS, SIZE,
                    focus=(160, 90), scale=2)
    f = render(tmp_path, clip, [9, 10], "p")
    assert f[9][10, 10][0] > 200 and f[10][10, 10][0] < 100  # the corner marker is gone after the cut
    assert f[10][90, 160][1] > 200 and f[10][72, 142][1] > 200  # the centre marker, twice as big, in place


@needs_melt
def test_melt_whip_smears_across_only(tmp_path):
    src = picture(tmp_path)
    a, _ = whip({"id": "a", "source": src, "track": "V1", "start": 0, "duration": 20},
                {"id": "b", "source": src, "track": "V1", "start": 20, "duration": 20}, FPS, SIZE)
    f = render(tmp_path, a, [19], "w")[19]
    row = f[90, :, 1]
    assert (row > 60).sum() > 30  # the green marker is stretched sideways
    assert f[60, :, 1].max() < 60  # but not up or down


def test_exits_are_40_to_50_percent_shorter_than_entrances(tmp_path):
    from mcp_kdenlive.edit.recipes import exit_duration
    from mcp_kdenlive.edit.spec import parse_time
    for r in [r for r in load_recipes().values() if r["kind"] == "entrance"]:
        e = parse_time(r["duration"], FPS)
        assert 0.5 <= exit_duration(r["duration"], FPS) / e <= 0.6, r["id"]
    k = kinetic(tmp_path, entrance="fade_up", exit="drop")
    clips = {c["id"]: c for c in k.clips}
    assert (clips["kt_in0"]["duration"], clips["kt_out0"]["duration"]) == (10, 6)


ENTRANCES = sorted(r["id"] for r in load_recipes().values() if r["kind"] == "entrance")
EXITS = sorted(r["id"] for r in load_recipes().values() if r["kind"] == "exit")


@needs_melt
@pytest.mark.parametrize("name", ENTRANCES)
def test_melt_every_entrance_changes_the_piece_then_lands_in_its_box(tmp_path, name):
    k = kinetic(tmp_path, text="word", entrance=name, exit=None, hold=5)
    clip = next(c for c in k.clips if c["id"] == "kt_in0")
    still = next(c for c in k.clips if c["id"] == "kt_still0")
    first = render(tmp_path, clip, [0], "a")[0]
    landed = render(tmp_path, still, [0], "b")[0]
    p = k.layout.pieces[0]
    x0, y0, x1, y1 = ink(landed)
    assert p.x - 1 <= x0 and x1 <= p.x + p.w + 2 and p.y <= y0 and y1 <= p.y + p.h
    assert np.abs(first - landed).mean() > 1.0  # the first frame differs from the landed one


@needs_melt
@pytest.mark.parametrize("name", EXITS)
def test_melt_every_exit_is_gone_on_its_last_frame(tmp_path, name):
    k = kinetic(tmp_path, text="word", exit=name, hold=5)
    clip = next(c for c in k.clips if c["id"] == "kt_out0")
    f = render(tmp_path, clip, [0, clip["duration"] - 1])
    assert f[0][:, :, 3].max() > 200 and f[clip["duration"] - 1][:, :, 3].max() < 20


@needs_melt
@pytest.mark.parametrize("direction,axis,sign", [("left", 0, -1), ("right", 0, 1), ("up", 1, -1), ("down", 1, 1)])
def test_melt_slide_in_comes_from_its_side(tmp_path, direction, axis, sign):
    k = kinetic(tmp_path, text="word", entrance="slide_in", exit=None, hold=5,
                entrance_params={"direction": direction, "distance": 40})
    clip = next(c for c in k.clips if c["id"] == "kt_in0")
    f = render(tmp_path, clip, [2, clip["duration"] - 1])
    early, late = ink(f[2], 20), ink(f[clip["duration"] - 1], 20)
    shift = (early[axis] + early[axis + 2]) / 2 - (late[axis] + late[axis + 2]) / 2
    assert shift * sign > 10


@needs_melt
def test_melt_colour_flood_and_blur_swap(tmp_path):
    flood = colour_flood("#3060ff", "flood", "V1", 0, 20, tmp_path, FPS, SIZE, flood=10, ease="none")
    f = render(tmp_path, flood, [5, 15], "f")
    assert 100 < f[5][90, 160][3] < 160 and np.abs(f[15][90, 160] - (48, 96, 255, 255)).max() <= 2
    src = picture(tmp_path)
    a, b = blur_swap({"id": "a", "source": src, "track": "V1", "start": 0, "duration": 20},
                     {"id": "b", "source": src, "track": "V1", "start": 20, "duration": 20}, FPS)
    end_a = render(tmp_path, a, [18], "s1")[18]  # power2.in is a cubic: 58 % left here
    start_b, sharp_b = (render(tmp_path, b, [0, 10], "s2")[k] for k in (0, 10))
    assert end_a[:, :, 3].max() < 160  # fading out
    assert sharp_b[90, 149][1] < 60 < start_b[90, 147][1]  # the green marker's edge is soft at the start


# -- ASS mode ------------------------------------------------------------------------------------------

def test_ass_is_the_default_for_letters_and_many_pieces(tmp_path):
    kt = kinetic(tmp_path, text=POLISH, by="letter", mode=None)
    assert kt.mode == "ass" and kt.tracks_needed == 0 and kt.clips == [] and kt.files == [kt.ass_path]
    assert kinetic(tmp_path, text="one two three four five", mode=None, prefix="five").mode == "ass"
    assert kinetic(tmp_path, text="one two three", mode=None).mode == "titles"
    text = open(kt.ass_path, encoding="utf-8").read()
    assert "PlayResX: 320" in text and text.count("Dialogue:") == len(kt.events) >= len(POLISH.replace(" ", ""))
    assert all(e["text"].startswith("{\\an5") and e["end_frame"] > e["start_frame"] for e in kt.events)


def test_ass_eases_map_to_accel_and_chained_t(tmp_path):
    from mcp_kdenlive.edit.animate import ease_value
    from mcp_kdenlive.text.kinetic_ass import tween_pieces
    assert [round(p[3], 3) for p in tween_pieces(lambda t: ease_value("power2.in", t), 0, 1)] == [3.0]
    assert [round(p[3], 3) for p in tween_pieces(lambda t: ease_value("power1.in", t), 0, 1)] == [2.0]
    back = tween_pieces(lambda t: ease_value("back.out", t), 0, 1)
    assert len(back) >= 2 and max(p[2] for p in back) > 1.05  # the overshoot is its own \t
    kt = kinetic(tmp_path, text="one two", entrance="pop", exit="fade_out", mode="ass")
    first = kt.events[0]["text"]
    assert "\\fscx60" in first and "\\fscx10" in first and "\\fscx100\\fscy100)" in first
    assert ",3,\\alpha&HFF&)" in first  # power2.in exit: accel 3


def test_ass_exact_slide_cuts_the_eased_move_into_straight_pieces(tmp_path):
    kt = kinetic(tmp_path, text="one two", entrance="slide_in", exit=None, mode="ass", entrance_params={"distance": 60},
                 exact=True)
    first = [e for e in kt.events if e["piece"] == "one"]
    assert len(first) > 2 and all(a["end_frame"] == b["start_frame"] for a, b in zip(first, first[1:]))
    assert "\\move(" in first[0]["text"] and "\\pos(" in first[-1]["text"]
    piece = kt.layout.pieces[0]
    assert f"\\pos({piece.x + piece.w / 2:.2f}".rstrip("0").rstrip(".") in first[-1]["text"]
    assert kt.notes == []


def test_ass_slide_is_one_event_a_piece_with_a_straight_move_and_a_note(tmp_path):
    kt = kinetic(tmp_path, text="one two three", entrance="slide_in", exit="drop", mode="ass",
                 entrance_params={"distance": 60})
    assert len(kt.events) == 6  # each piece: the slide in (and the hold), then the slide out
    kt = kinetic(tmp_path, text="one two three", entrance="slide_in", exit="blur_out", mode="ass",
                 entrance_params={"distance": 60}, prefix="in")
    assert len(kt.events) == 3 and all(e["text"].count("\\move(") == 1 for e in kt.events)
    piece = kt.layout.pieces[0]
    cx = f"{piece.x + piece.w / 2:.2f}".rstrip("0").rstrip(".")
    assert f",{cx}," in kt.events[0]["text"] and ",0,440)" in kt.events[0]["text"]  # 0.45 s: 11 frames
    assert [n.code for n in kt.notes] == ["ass_linear_move"] and "exact=True" in kt.notes[0].fix


def test_ass_start_takes_any_position_with_a_context(tmp_path):
    from mcp_kdenlive.edit.positions import beat_frame
    kt = kinetic(tmp_path, text="one two", mode="ass", start="beat:8", context={"bpm": 120})
    assert kt.events[0]["start_frame"] == beat_frame(8, FPS, 120)
    kt = kinetic(tmp_path, text="one two", mode="ass", start="marker:drop+10", context={"markers": [
        {"label": "drop", "frame": 100}]})
    assert kt.events[0]["start_frame"] == 110
    spec = {"clips": [{"id": "intro", "source": "a.mp4", "track": "V1", "start": 25, "duration": 50}]}
    kt = kinetic(tmp_path, text="one two", mode="ass", start="after:intro", spec=spec, context={})
    assert kt.events[0]["start_frame"] == 75
    with pytest.raises(ValueError, match="beat grid") as err:
        kinetic(tmp_path, text="one two", mode="ass", start="beat:8", context={})
    assert "start" in str(err.value)
    with pytest.raises(ValueError, match="pass context="):
        kinetic(tmp_path, text="one two", mode="ass", start="beat:8")


def test_ass_refuses_what_it_cannot_express():
    from mcp_kdenlive.text.kinetic_ass import AssError, Prop, _props
    props = {k: Prop(0.0) for k in ("opacity", "x", "y", "scale", "blur", "tint")}
    with pytest.raises(AssError) as err:
        _props({"id": "spin", "tracks": [{"property": "rotation", "from": 0, "to": 90, "ease": "none"}]}, {}, 0, 5,
               props, "piece 0")
    assert err.value.problem.code == "ass_unsupported" and "mode='titles'" in err.value.problem.fix


def render_ass(tmp_path, ass, frames, length):
    """Black with the subtitle file drawn over it, through an MLT XML file (as the toolset runs melt)."""
    from mcp_kdenlive.preview import subtitle_filter
    mlt = tmp_path / "subs.mlt"
    mlt.write_text('<?xml version="1.0" encoding="utf-8"?>\n<mlt LC_NUMERIC="C" producer="c">'
                   '<profile width="320" height="180" frame_rate_num="25" frame_rate_den="1" progressive="1" '
                   'sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="16" display_aspect_den="9" '
                   f'colorspace="709"/><producer id="c" in="0" out="{length}">'
                   '<property name="mlt_service">color</property><property name="resource">#000000</property>'
                   f'{subtitle_filter(ass)}</producer></mlt>\n', encoding="utf-8")
    melt = _melt(None)
    out = tmp_path / "a_%03d.png"
    subprocess.run([str(melt), str(mlt.resolve()), "-consumer", f"avformat:{out.resolve()}", "vcodec=png", IMAGE_FORMAT],
                   env=dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"]),
                   capture_output=True, timeout=120, check=True)
    return {f: np.asarray(Image.open(tmp_path / f"a_{f + 1:03d}.png").convert("L")).astype(float) for f in frames}


@needs_melt
@pytest.mark.parametrize("folder", ["sub dir", "Zażółć ż"])
def test_subtitle_filter_draws_at_a_drive_letter_path_with_a_space(tmp_path, folder):
    """A silent empty render is the failure: the helper's filter must draw ink."""
    from mcp_kdenlive.preview import subtitle_filter
    work = tmp_path.resolve()
    assert work.drive  # a path with a drive letter, such as F:
    kt = kinetic(work / folder, text="one two", mode="ass", exit=None, hold=5, prefix="w x")
    assert " " in kt.ass_path and ":" in kt.ass_path
    f = render_ass(work, kt.ass_path, [8], 8)  # the profile and the frames: ASCII paths
    assert (f[8] > 128).sum() > 100
    with pytest.raises(FileNotFoundError):
        subtitle_filter(work / "missing.ass")


@needs_melt
def test_melt_default_slide_moves_at_constant_speed(tmp_path):
    kt = kinetic(tmp_path, text="word", mode="ass", entrance="slide_in", exit=None, hold=5,
                 entrance_params={"distance": 60})
    f = render_ass(tmp_path, kt.ass_path, [3, 6, 14], 14)

    def cx(img):
        cols = img.sum(axis=0)
        return (cols * np.arange(img.shape[1])).sum() / cols.sum()
    landed = cx(f[14])
    for frame in (3, 6):  # linear: 60 px over 440 ms
        want = -60 * (1 - frame * 40 / 440)
        assert abs(cx(f[frame]) - landed - want) < 2, frame


@needs_melt
def test_melt_ass_lands_where_the_title_draws_and_fades_by_its_ease(tmp_path):
    from mcp_kdenlive.edit.animate import ease_value
    kt = kinetic(tmp_path, text=POLISH, entrance="blur_in", exit="blur_out", mode="ass")
    e_len = 5  # blur_in 0.2 s
    landed = 2 * 2 + e_len  # third word, 0.067 s (2 frames) apart
    f = render_ass(tmp_path, kt.ass_path, [1, 2, landed], kt.duration)
    title = tmp_path / "t.kdenlivetitle"
    title.write_text(pieces_title(kt.layout.pieces, "Arial", 40, SIZE, 5), encoding="utf-8")
    t = render(tmp_path, {"id": "t", "source": str(title), "track": "V1", "start": 0, "duration": 5}, [0], "t")[0]
    ys, xs = np.nonzero(f[landed] > 128)
    x0, y0, x1, y1 = ink(t)
    assert abs(xs.min() - x0) <= 2 and abs(xs.max() + 1 - x1) <= 2 and abs(ys.min() - y0) <= 2 and abs(ys.max() + 1 - y1) <= 2
    p = kt.layout.pieces[0]  # the first word: its light grows as its opacity (blur keeps the sum)
    box = (slice(int(p.y) - 8, int(p.y + p.h) + 8), slice(int(p.x) - 8, int(p.x + p.w) + 8))
    full = f[landed][box].sum()
    for frame in (1, 2):
        want = ease_value("power2.out", frame / e_len)
        assert abs(f[frame][box].sum() / full - want) < 0.08, frame


# -- E12 (a): letter spacing reaches the title and the line stays centred --------------------------

def test_letter_spacing_is_written_to_the_title_and_the_ass_events(tmp_path):
    plain = split_layout("NOVA", "Arial", 40, (0, 0, 320, 180), by="line")
    spaced = split_layout("NOVA", "Arial", 40, (0, 0, 320, 180), by="line", letter_spacing=6)
    assert spaced.pieces[0].w == pytest.approx(plain.pieces[0].w + 6 * 3, abs=0.01)
    xml = pieces_title(spaced.pieces, "Arial", 40, SIZE, 5, letter_spacing=6)
    assert 'letter-spacing="6"' in xml and 'letter-spacing' not in pieces_title(plain.pieces, "Arial", 40, SIZE, 5)
    kt = kinetic_text("NOVA", "Arial", 40, (0, 0, 320, 180), tmp_path / "t", FPS, by="line",
                      frame_size=SIZE, letter_spacing=6, mode="titles")
    assert kt.layout.pieces[0].w == spaced.pieces[0].w
    assert all('letter-spacing="6"' in open(f, encoding="utf-8").read() for f in kt.files)
    ass = kinetic_text("NOVA", "Arial", 40, (0, 0, 320, 180), tmp_path / "a", FPS, by="letter",
                       frame_size=SIZE, letter_spacing=6, mode="ass")
    assert all(e["tags"].startswith(r"\fsp6") for e in ass.events)


@needs_melt
def test_melt_draws_a_spaced_line_centred_in_its_box(tmp_path):
    layout = split_layout("NIGHTDRIVE", "Arial", 24, (0, 0, 320, 180), by="line", letter_spacing=8)
    title = tmp_path / "t.kdenlivetitle"
    title.write_text(pieces_title(layout.pieces, "Arial", 24, SIZE, 5, letter_spacing=8), encoding="utf-8")
    frame = render(tmp_path, {"id": "t", "source": str(title), "track": "V1", "start": 0, "duration": 5}, [0])[0]
    x0, _, x1, _ = ink(frame)
    assert abs((x0 + x1) / 2 - 160) <= 2.5, (x0, x1)  # unspaced it sits about 36 px left of centre
    assert x1 - x0 == pytest.approx(layout.pieces[0].w, abs=4)


# -- E12 (c): entrance length, recipe params with fix lines, exit_at ------------------------------

def test_entrance_length_sets_the_entrance_and_exit_at_places_the_exit(tmp_path):
    kt = kinetic_text("one two", "Arial", 30, (0, 0, 320, 180), tmp_path / "a", FPS, by="word",
                      entrance="scale_settle", entrance_length="0.6s", stagger=5, exit="blur_out", mode="titles",
                      frame_size=SIZE)
    ins = [c for c in kt.clips if "_in" in c["id"]]
    assert {c["duration"] for c in ins} == {15}
    context = {"bpm": 120}  # a beat is 12.5 frames at 25 fps
    placed = kinetic_text("one two", "Arial", 30, (0, 0, 320, 180), tmp_path / "b", FPS, by="word",
                          entrance="scale_settle", stagger=5, start="beat:4", exit_at="beat:18", context=context,
                          mode="titles", frame_size=SIZE)
    start, exit_start = round(4 * 12.5), round(18 * 12.5)
    out = [c for c in placed.clips if "_out" in c["id"]]
    offset = int(str(out[0]["start"]).split("+")[1])
    assert start + offset == exit_start and placed.hold == exit_start - start - (5 + 13)  # 0.5 s is 13 frames


@pytest.mark.parametrize("kwargs, code, words", [
    ({"entrance_params": {"duration": "0.6s"}}, "param_clash", "entrance_length"),
    ({"entrance": "slide_in", "entrance_params": {"speed": 2}}, "unknown_param", "direction"),
    ({"exit_params": {"duration": 3}}, "param_clash", "exit_length"),
    ({"hold": 10, "exit_at": 100}, "hold_and_exit_at", "not both"),
    ({"exit_at": 2}, "exit_before_landing", "later"),
    ({"start": "beat:4", "exit_at": "beat:18"}, "exit_at_unresolved", "context="),
])
def test_bad_recipe_arguments_are_problems_with_a_fix_line(tmp_path, kwargs, code, words):
    from mcp_kdenlive.edit.recipes import RecipeError
    with pytest.raises(RecipeError) as info:
        kinetic_text("one two", "Arial", 30, (0, 0, 320, 180), tmp_path / "k", FPS, by="word", mode="titles",
                     frame_size=SIZE, **kwargs)
    assert info.value.problem.code == code and words in info.value.problem.fix


def test_add_entrance_refuses_a_param_the_recipe_does_not_take():
    from mcp_kdenlive.edit.recipes import RecipeError, recipe_params
    clip = {"id": "t", "source": "t.kdenlivetitle", "track": "V1", "start": 0, "duration": 50}
    assert recipe_params("slide_in", "entrance") == {"direction": "left", "distance": 80}
    add_entrance(clip, "slide_in", FPS, SIZE, direction="up")
    with pytest.raises(RecipeError, match="takes direction"):
        add_entrance(clip, "slide_in", FPS, SIZE, angle=3)


# -- E12 (g): one line of text as a title, in one call -----------------------------------------------

def test_title_clip_writes_a_centred_title_and_its_content_box(tmp_path):
    from mcp_kdenlive.text import title_clip
    clip = title_clip("NIGHT DRIVE", "Arial", 24, tmp_path / "t", FPS, frame_size=SIZE, letter_spacing=4, start="1s",
                      duration="2s")
    assert clip["id"] == "title" and clip["track"] == "V2" and clip["duration"] == "2s"
    # the advance box moves by half the difference of the side bearings so that the ink is centred
    assert clip["content"]["anchor"] == [pytest.approx(0.5, abs=0.002), 0.5] and clip["content"]["w"] < 0.8 * SIZE[0]
    xml = open(clip["source"], encoding="utf-8").read()
    assert 'letter-spacing="4"' in xml and ">NIGHT DRIVE<" in xml and 'duration="50"' in xml
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}], "clips": [clip]}
    assert validate(spec, FPS) == []
    ended = title_clip("END", "Arial", 40, tmp_path / "t", FPS, clip_id="end", duration=None, end="4s",
                       frame_size=SIZE)
    assert "duration" not in ended and ended["end"] == "4s"


@needs_melt
def test_melt_draws_a_spaced_ass_line_centred_in_its_box(tmp_path):
    """E12 detail: libass adds the spacing after the last letter too, so the line sat left by half of it."""
    kt = kinetic(tmp_path, text="NIGHTDRIVE", size_px=24, box=(0, 0, 320, 180), by="line", mode="ass",
                 entrance="fade_up", exit=None, hold=5, letter_spacing=12)
    last = kt.duration - 1
    xs = np.nonzero(render_ass(tmp_path, kt.ass_path, [last], kt.duration)[last].max(axis=0) > 128)[0]
    x0, x1 = xs.min(), xs.max() + 1
    assert abs((x0 + x1) / 2 - 160) <= 1.5, (x0, x1)  # was 6 px left of centre
