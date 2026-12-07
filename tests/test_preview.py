"""Preview of an edit spec through melt: MLT structure, pixels at known frames, timing."""

from __future__ import annotations

import time
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.preview import PreviewError, render_frames, render_video, spec_sheet, spec_to_mlt
from mcp_kdenlive.text import pieces_title, split_layout
from mcp_kdenlive.vector.render import _melt

FPS = 25
SIZE = (320, 180)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def three_tracks(tmp_path, seconds=4, size=SIZE):
    red, blue = tmp_path / "red.png", tmp_path / "blue.png"
    Image.new("RGB", size, (255, 0, 0)).save(red)
    Image.new("RGB", size, (0, 0, 255)).save(blue)
    layout = split_layout("Hej", "Arial", 40, (0, 0, *size), by="line")
    title = tmp_path / "t.kdenlivetitle"
    title.write_text(pieces_title(layout.pieces, "Arial", 40, size, seconds * FPS), encoding="utf-8")
    half = seconds * FPS // 2
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "V3", "kind": "video"}],
            "clips": [
                {"id": "a", "source": red.as_posix(), "track": "V1", "start": 0, "duration": half, "in": 20},
                {"id": "b", "source": blue.as_posix(), "track": "V1", "start": "after:a", "duration": half, "in": 20,
                 "mix": {"duration": 10}},
                {"id": "card", "source": "C:/not/here/shot.mp4", "track": "V2", "start": 10, "duration": 30,
                 "animate": [{"property": "scale", "from": 0.5, "to": 0.5, "duration": 1},
                             {"property": "x", "from": 0, "to": 160, "duration": 20, "ease": "none"}],
                 "effects": [{"id": "grey", "effect": "saturation", "params": {"amount": 0}}]},
                {"id": "title", "source": title.as_posix(), "track": "V3", "start": 5, "duration": 2 * half - 5,
                 "in": 7, "animate": [{"property": "y", "from": 40, "to": 0, "duration": 10, "ease": "none"}]}]}
    return spec, layout.pieces[0]


def test_mlt_is_built_like_a_kdenlive_project(tmp_path):
    spec, _ = three_tracks(tmp_path)
    pv = spec_to_mlt(spec, FPS, SIZE, path=tmp_path / "p.mlt")
    root = ET.parse(pv.path).getroot()
    main = root.find("tractor[@id='main']")
    services = [t.find("property[@name='mlt_service']").text for t in main.findall("transition")]
    assert services == ["qtblend", "mix"] * 3  # each video track composited, each track's sound mixed
    assert [t.get("producer") for t in main.find("multitrack")] == ["black", "V1", "V2", "V3"]
    v1 = root.find("tractor[@id='V1']")
    assert {t.find("property[@name='mlt_service']").text for t in v1.findall("transition")} == {"luma", "mix"}
    assert pv.cards == ["card"] and pv.frames == 100


def test_invalid_spec_raises_with_its_problems(tmp_path):
    with pytest.raises(PreviewError) as err:
        spec_to_mlt({"tracks": [], "clips": [{"id": "x"}]}, FPS, SIZE, path=tmp_path / "p.mlt")
    assert err.value.problems


@needs_melt
def test_melt_three_tracks_motion_effect_mix_title(tmp_path):
    spec, piece = three_tracks(tmp_path)
    t0 = time.perf_counter()
    one = render_frames(spec, [0], tmp_path / "one", FPS, frame_size=SIZE)
    single = time.perf_counter() - t0
    frames = render_frames(spec, [0, 12, 20, 30, 47, 50, 53, 60], tmp_path / "f", FPS, frame_size=SIZE)
    f = {k: np.asarray(Image.open(p).convert("RGB")).astype(int) for k, p in frames.paths.items()}
    assert list(f[0][90, 40]) == [255, 1, 0] or abs(f[0][90, 40][0] - 255) < 4  # red, full frame, no border
    assert abs(f[0][90, 2][0] - 255) < 4
    # the card: half size, grey (saturation 0), moving 160 px right over 20 frames from frame 10
    grey = f[12][90, 100]
    assert abs(grey[0] - grey[1]) < 4 and abs(grey[1] - grey[2]) < 4 and grey[0] != 255
    assert abs(f[20][90, 70][0] - 255) < 4 and abs(f[20][90, 170][0] - f[20][90, 170][1]) < 4  # 80 px further
    # the mix: about half way at the cut (frame 50), all blue after it. As in Kdenlive, the transition
    # runs from mixIn to mixIn + duration and MLT counts its progress over duration + 1 frames, so the
    # cut frame is a little short of half (Kdenlive 26.12 render: 0.49 at the cut of a 20-frame mix)
    assert 120 < f[50][90, 20][0] < 145 and abs(f[50][90, 20][0] + f[50][90, 20][2] - 255) < 8
    assert f[60][90, 20][2] > 250 and f[60][90, 20][0] < 4
    assert f[47][90, 20][0] > 160 > f[47][90, 20][2] and f[53][90, 20][2] > 160 > f[53][90, 20][0]  # red to blue
    # the title, in point 7, slides up 40 px over 10 frames from its start (frame 5): at 20 it has landed
    ys, xs = np.nonzero(f[20].sum(2) > 700)
    assert piece.y <= ys.min() <= piece.y + 12 and piece.x <= xs.min() <= piece.x + 8
    ys0, _ = np.nonzero(f[12].sum(2) > 700)
    assert ys0.min() > ys.min() + 8  # still lower half way
    print(f"\none frame: {single:.2f} s (melt start included)")
    assert one.paths


@needs_melt
def test_melt_ten_seconds_at_half_size_and_a_sheet(tmp_path):
    spec, _ = three_tracks(tmp_path, seconds=10)
    t0 = time.perf_counter()
    sheet = spec_sheet(spec, tmp_path / "sheet", FPS, frame_size=SIZE, scale=0.5, count=6)
    took = time.perf_counter() - t0
    print(f"\n10 s spec at half size, video and sheets: {took:.2f} s")
    assert Image.open(sheet.contact).width > 0 and sheet.cuts and "card" in sheet.summary
    assert "estimate" in sheet.summary


@needs_melt
def test_ass_subtitles_draw_over_the_edit(tmp_path):
    from mcp_kdenlive.text import kinetic_text
    spec, _ = three_tracks(tmp_path)
    kt = kinetic_text("one two three four five", "Arial", 30, (0, 120, 320, 60), tmp_path, FPS, frame_size=SIZE,
                      start=0, exit=None)
    plain = render_frames(spec, [40], tmp_path / "p", FPS, frame_size=SIZE).paths[40]
    withs = render_frames(spec, [40], tmp_path / "s", FPS, frame_size=SIZE, subtitles=[kt.ass_path]).paths[40]
    a = np.asarray(Image.open(plain).convert("L")).astype(int)
    b = np.asarray(Image.open(withs).convert("L")).astype(int)
    assert (np.abs(a - b)[120:180] > 60).sum() > 200 and (np.abs(a - b)[:110] > 60).sum() == 0


@needs_melt
def test_render_video_has_every_frame(tmp_path):
    from mcp_kdenlive.checks.technical import probe
    spec, _ = three_tracks(tmp_path)
    render_video(spec, tmp_path / "v.mp4", FPS, frame_size=SIZE, scale=0.5)
    info = probe(tmp_path / "v.mp4")
    assert info["frames"] == 100 and (info["width"], info["height"]) == (160, 92)  # sides a multiple of 4


@needs_melt
def test_melt_timing_at_full_hd(tmp_path):
    spec, _ = three_tracks(tmp_path, seconds=10, size=(1920, 1080))
    t0 = time.perf_counter()
    render_frames(spec, [120], tmp_path / "one", FPS, frame_size=(1920, 1080))
    one = time.perf_counter() - t0
    t0 = time.perf_counter()
    render_video(spec, tmp_path / "v.mp4", FPS, frame_size=(1920, 1080), scale=0.5)
    video = time.perf_counter() - t0
    print(f"\n1920x1080: one frame {one:.2f} s; the 10 s spec at half size {video:.2f} s")


@needs_melt
def test_compare_with_render_measures_the_difference(tmp_path):
    from mcp_kdenlive.preview import compare_with_render
    spec, _ = three_tracks(tmp_path)
    render_video(spec, tmp_path / "k.mp4", FPS, frame_size=SIZE, scale=1.0)  # stands in for Kdenlive's render
    same = compare_with_render(spec, tmp_path / "k.mp4", FPS, frames=[0, 30, 60], frame_size=SIZE,
                               out_dir=tmp_path / "c")
    assert set(same.frames) == {0, 30, 60} and same.mean < 12  # H.264 and YUV only
    other = dict(spec, clips=[dict(c, source=c["source"].replace("red", "blue")) for c in spec["clips"]])
    far = compare_with_render(other, tmp_path / "k.mp4", FPS, frames=[0], frame_size=SIZE, out_dir=tmp_path / "d")
    assert far.mean > 60 and "frame 0" in far.summary
    # only the title differs (it does not slide): the worst cell lies on its line
    still = dict(spec, clips=[{k: v for k, v in c.items() if k != "animate"} if c["id"] == "title" else c
                              for c in spec["clips"]])
    near = compare_with_render(still, tmp_path / "k.mp4", FPS, frames=[0, 8], frame_size=SIZE, out_dir=tmp_path / "e")
    x, y, w, h = near.worst_box
    assert near.worst[0] == 8 and near.boxes[8][1] > 2 * near.frames[8] and near.boxes[0][1] < near.boxes[8][1] / 2
    assert 40 <= y + h / 2 <= 140  # the line of text, not the background
    assert "box x" in near.summary and Image.open(near.heatmap).width == 3 * SIZE[0]


def mixed_pair(tmp_path, a_colour, b_colour, a_extra=None, b_extra=None):
    a_png, b_png = tmp_path / "a.png", tmp_path / "b.png"
    Image.new("RGB", SIZE, a_colour).save(a_png)
    Image.new("RGB", SIZE, b_colour).save(b_png)
    a = {"id": "a", "source": a_png.as_posix(), "track": "V1", "start": 0, "duration": 50, "in": 20, **(a_extra or {})}
    b = {"id": "b", "source": b_png.as_posix(), "track": "V1", "start": "after:a", "duration": 50, "in": 20,
         "mix": {"duration": 13}, **(b_extra or {})}
    return {"tracks": [{"id": "V1", "kind": "video"}], "clips": [a, b]}


def test_filters_cover_the_whole_entry_and_keys_sit_at_source_frames(tmp_path):
    spec = mixed_pair(tmp_path, (0, 0, 0), (0, 255, 0), b_extra={
        "animate": [{"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "none"}]})
    root = ET.parse(spec_to_mlt(spec, FPS, SIZE, path=tmp_path / "p.mlt").path).getroot()
    entries = root.findall(".//entry")
    b = entries[-1]
    assert b.get("in") == "13"  # the mix head: 7 frames before the cut at source frame 20
    qt = b.find("filter")
    assert qt.get("in") is None and qt.find("property[@name='rect']").text.startswith("20")


@needs_melt
def test_melt_mix_head_and_tail_keep_each_clips_effect(tmp_path):
    """saturation 0 on both clips: every frame of the dissolve is grey; before the fix the head of
    the later clip (where it plays before the cut) had no effect and the mix turned green."""
    grey = {"effects": [{"id": "grey", "effect": "saturation", "params": {"amount": 0}}]}
    spec = mixed_pair(tmp_path, (255, 0, 0), (0, 255, 0), grey, grey)
    frames = list(range(44, 56))  # the mix: 43 to 55, cut at 50
    got = render_frames(spec, frames, tmp_path / "f", FPS, frame_size=SIZE).paths
    for f in frames:
        r, g, b = np.asarray(Image.open(got[f]).convert("RGB")).astype(int)[90, 160]
        assert max(r, g, b) - min(r, g, b) < 5 and r > 20, (f, r, g, b)


@needs_melt
def test_melt_mix_head_holds_the_first_key(tmp_path):
    """b is half size from its cut on (scale keys from 0.5): in the head it is half size too."""
    spec = mixed_pair(tmp_path, (0, 0, 0), (0, 255, 0), b_extra={
        "animate": [{"property": "scale", "from": 0.5, "to": 1, "duration": 10, "ease": "none"}]})
    got = render_frames(spec, [48, 62], tmp_path / "f", FPS, frame_size=SIZE).paths
    head = np.asarray(Image.open(got[48]).convert("RGB")).astype(int)
    assert head[90, 160][1] > 40 and head[90, 20][1] < 4  # green only in the centre half
    landed = np.asarray(Image.open(got[62]).convert("RGB")).astype(int)
    assert landed[90, 20][1] > 250  # full size 10 frames after the cut


def _kdenlive_pair(tmp_path, mix):
    red, blue = tmp_path / "red.png", tmp_path / "blue.png"
    Image.new("RGB", SIZE, (255, 0, 0)).save(red)
    Image.new("RGB", SIZE, (0, 0, 255)).save(blue)
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": red.as_posix(), "track": "V1", "start": 0, "duration": 100, "in": 0},
                      {"id": "b", "source": blue.as_posix(), "track": "V1", "start": "after:a", "duration": 100,
                       "in": 50, "mix": mix}]}


def test_mix_transition_spans_like_kdenlive(tmp_path):
    """Kdenlive sets a mix to in = mixIn, out = mixIn + duration (here 90..110), with alpha_over 0 and
    fix_background_alpha 1 on the luma transition (read from a project Kdenlive 26.12 saved)."""
    pv = spec_to_mlt(_kdenlive_pair(tmp_path, {"duration": 20}), FPS, SIZE, path=tmp_path / "p.mlt")
    v1 = ET.parse(pv.path).getroot().find("tractor[@id='V1']")
    for t in v1.findall("transition"):
        assert (t.get("in"), t.get("out")) == ("90", "110")
    luma = next(t for t in v1.findall("transition") if t.find("property[@name='mlt_service']").text == "luma")
    props = {p.get("name"): p.text for p in luma.findall("property")}
    assert props["alpha_over"] == "0" and props["fix_background_alpha"] == "1"


@needs_melt
def test_melt_dissolve_matches_kdenlive_render(tmp_path):
    """Red channel in the middle of a 20-frame red-to-blue dissolve, as Kdenlive 26.12 rendered the same
    edit (live 2026-12-07): linear from frame 90 to 110. Before the fix the preview lagged at the start
    and led at the end (default alpha_over and out one frame early): 255, 246, 203, 134, 63, 23, 0."""
    frames = [90, 92, 95, 100, 105, 108, 110]
    out = render_frames(_kdenlive_pair(tmp_path, {"duration": 20}), frames, tmp_path / "f", FPS, frame_size=SIZE)
    got = [np.asarray(Image.open(out.paths[f]).convert("RGB"))[SIZE[1] // 2, SIZE[0] // 2, 0] for f in frames]
    # Kdenlive's numbers came from H.264 sources (pure red decodes as 252): scaled to the PNG's 255
    want = [round(v * 255 / 252) for v in (252, 225, 189, 129, 69, 33, 0)]
    assert np.allclose(got, want, atol=4), (got, want)


@needs_melt
def test_melt_wipe_matches_kdenlive_render(tmp_path):
    """linear_x wipe, softness 0.2, 20 frames: the share of red along the middle row, as Kdenlive rendered it."""
    frames = [92, 96, 100, 104, 108]
    out = render_frames(_kdenlive_pair(tmp_path, {"duration": 20, "type": "linear_x", "softness": 0.2}), frames,
                        tmp_path / "f", FPS, frame_size=SIZE)
    got = [float(np.asarray(Image.open(out.paths[f]).convert("RGB"))[SIZE[1] // 2, :, 0].mean()) for f in frames]
    want = [v * 255 / 252 for v in (244.3, 187.0, 126.7, 66.3, 8.6)]  # H.264 red 252 -> PNG 255
    assert np.allclose(got, want, atol=5), (got, want)


# -- E12 (e): the sheet takes chosen frames and positions, and shows where entrances land --------

def _entrances():
    from mcp_kdenlive.edit.recipes import add_entrance
    clips = [{"id": "bg", "source": "color:#203040", "track": "V1", "start": 0, "duration": 100}]
    for i, at in enumerate((54, 66)):
        clip = {"id": f"w{i}", "source": "color:#f0f0f0", "track": f"V{i + 2}", "start": at, "duration": 30}
        clips.append(add_entrance(clip, "scale_settle", FPS, (320, 180)))
    return {"tracks": [{"id": f"V{k}", "kind": "video"} for k in (1, 2, 3)], "clips": clips,
            "frame_size": [320, 180]}


def test_landing_frames_are_where_each_entrance_ends():
    from mcp_kdenlive.preview.render import landing_frames
    assert landing_frames(_entrances(), FPS) == [54 + 13, 66 + 13]


@needs_melt
def test_spec_sheet_shows_chosen_positions_or_the_landings(tmp_path):
    spec = _entrances()
    chosen = spec_sheet(spec, tmp_path / "a", FPS, {"bpm": 120}, (320, 180), scale=0.5, frames=[3],
                        at=["beat:4", "marker:none"])
    assert chosen.frames == [3, 50] and [p.code for p in chosen.problems] == ["unknown_marker"]
    default = spec_sheet(spec, tmp_path / "b", FPS, None, (320, 180), scale=0.5, count=4)
    assert {67, 79} <= set(default.frames) and {0, 99} <= set(default.frames)
