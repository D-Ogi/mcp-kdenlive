"""Centred text stays centred in pixels (E17 b): a spaced title after reframe, and a line whose
first and last letters have different side bearings."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive import variants
from mcp_kdenlive.preview import render_frames
from mcp_kdenlive.text import FontNotFoundError, find_font, kinetic_text, title_clip

FPS = 25
FAMILY = "Bahnschrift"  # W has a left bearing of 2 px and D a right bearing of 12 px at 168 px


@pytest.fixture(autouse=True)
def _font():
    try:
        find_font(FAMILY, 400)
    except FontNotFoundError:
        pytest.skip(f"font {FAMILY} is not installed")


def ink_rows(spec, size, tmp_path, frame=10):
    """Per band of rows with ink: (first x, last x + 1)."""
    r = render_frames(spec, [frame], tmp_path / "frames", FPS, frame_size=size, scale=1.0)
    png = sorted((tmp_path / "frames").glob("*.png"))[0]
    ink = np.asarray(Image.open(png).convert("L")) > 90
    rows = np.nonzero(ink.any(axis=1))[0]
    assert r and len(rows), "nothing drawn"
    bands, start, prev = [], rows[0], rows[0]
    for y in rows[1:]:
        if y - prev > 6:
            bands.append((start, prev))
            start = y
        prev = y
    bands.append((start, prev))
    out = []
    for y0, y1 in bands:
        xs = np.nonzero(ink[y0:y1 + 1].any(axis=0))[0]
        out.append((int(xs[0]), int(xs[-1]) + 1))
    return out


def one_clip_spec(clip, size):
    return {"frame_size": list(size), "tracks": [{"id": clip["track"], "kind": "video"}], "clips": [clip]}


def test_a_spaced_title_stays_centred_after_reframe(tmp_path):
    """A spaced name at 56 px, spacing 18, was 30 px right of centre at 1080 x 1920 before E17 b."""
    clip = title_clip("NOVA", FAMILY, 56, tmp_path / "t", FPS, clip_id="artist", start=0, duration=25,
                      box=(160, 655, 1600, 80), letter_spacing=18, colour="#c8c8c8")
    wide = one_clip_spec(clip, (1920, 1080))
    (x0, x1), = ink_rows(wide, (1920, 1080), tmp_path / "w")
    assert abs((x0 + x1) / 2 - 960) <= 1.5, (x0, x1)
    tall = variants.reframe(wide, (1080, 1920), fps=FPS, out_dir=tmp_path / "r")
    assert not tall.problems
    (t0, t1), = ink_rows(tall.spec, (1080, 1920), tmp_path / "t9")
    assert abs((t0 + t1) / 2 - 540) <= 1.5, (t0, t1)
    assert t1 - t0 == pytest.approx(x1 - x0, abs=4)  # the spacing is kept, not dropped
    assert tall.spec["clips"][0]["content"]["anchor"][0] == pytest.approx(0.5, abs=0.003)


@pytest.mark.parametrize("mode", ["titles", "ass"])
def test_a_centred_line_is_centred_by_its_ink(tmp_path, mode):
    """WORLD: the advance box is centred, but D's right bearing put the ink 5 px left of centre."""
    size = (1080, 1920)
    kt = kinetic_text("WORLD", FAMILY, 168, (108, 800, 864, 300), tmp_path / "k", FPS, entrance="fade_up",
                      exit=None, hold=20, frame_size=size, mode=mode, letter_spacing=14)
    if mode == "titles":
        spec = {"frame_size": list(size), "tracks": [{"id": t, "kind": "video"} for t in kt.tracks],
                "clips": kt.clips}
        subtitles = None
    else:
        spec = {"frame_size": list(size), "tracks": [{"id": "V1", "kind": "video"}],
                "clips": [{"id": "bg", "source": "color:#000000", "track": "V1", "start": 0, "duration": 40}]}
        subtitles = [kt.ass_path]
    frame = kt.duration - 2
    r = render_frames(spec, [frame], tmp_path / "f", FPS, frame_size=size, scale=1.0, subtitles=subtitles)
    ink = np.asarray(Image.open(sorted((tmp_path / "f").glob("*.png"))[0]).convert("L")) > 90
    xs = np.nonzero(ink.any(axis=0))[0]
    assert r and len(xs)
    assert abs((xs[0] + xs[-1] + 1) / 2 - 540) <= 1.5, (xs[0], xs[-1])


def test_a_spaced_title_that_wraps_in_reframe_keeps_each_line_centred(tmp_path):
    clip = title_clip("NIGHT DRIVE", FAMILY, 150, tmp_path / "t", FPS, clip_id="long", start=0, duration=25,
                      box=(160, 440, 1600, 200), letter_spacing=18, colour="#c8c8c8")
    wide = one_clip_spec(clip, (1920, 1080))
    tall = variants.reframe(wide, (1080, 1920), fps=FPS, out_dir=tmp_path / "r")
    lines = ink_rows(tall.spec, (1080, 1920), tmp_path / "t9")
    assert len(lines) >= 2
    # E25 a: each line is its own item, centred by its ink (4.0 px off before)
    for x0, x1 in lines:
        assert abs((x0 + x1) / 2 - 540) <= 1.5, lines


E28_TEXTS = ["AWAY JAZZ", "Ty fjord LT.", "WAVE Tokyo", "L'AVENIR Type", "Ty fjord", "TRY AGAIN", "Vortex",
             "NIGHT DRIVE"]


@pytest.mark.parametrize("spacing", [0, 18])
@pytest.mark.parametrize("family", ["Bahnschrift", "Arial", "Georgia"])
@pytest.mark.parametrize("text", E28_TEXTS)
def test_every_line_stays_centred_by_its_ink_after_reframe(tmp_path, text, family, spacing):
    """E28: the old item's ink centre is kept, not its advance centre (title_clip moved it by its ink
    shift), and title-safe holds a line where its ink is. Before, 13 of 20 such cases were 2 to 5 px off."""
    try:
        find_font(family, 400)
    except FontNotFoundError:
        pytest.skip(f"font {family} is not installed")
    clip = title_clip(text, family, 168, tmp_path / "t", FPS, clip_id="c", start=0, duration=25,
                      box=(160, 400, 1600, 260), letter_spacing=spacing, colour="#ffffff")
    wide = one_clip_spec(clip, (1920, 1080))
    tall = variants.reframe(wide, (1080, 1920), fps=FPS, out_dir=tmp_path / "r")
    assert not tall.problems
    lines = ink_rows(tall.spec, (1080, 1920), tmp_path / "t9")
    assert lines and all(abs((x0 + x1) / 2 - 540) <= 1.5 for x0, x1 in lines), lines


def test_the_e28_texts_give_one_and_two_lines():
    from mcp_kdenlive.text import wrap
    counts = {len(list(wrap(t, "Arial", 168, 864))) for t in E28_TEXTS}
    assert {1, 2} <= counts


def test_a_georgia_title_that_wraps_is_centred_by_its_ink(tmp_path):
    try:
        find_font("Georgia", 400)
    except FontNotFoundError:
        pytest.skip("font Georgia is not installed")
    # TRY AGAIN: both lines 3 px off centre when each line was centred by its advance
    clip = title_clip("TRY AGAIN", "Georgia", 168, tmp_path / "t", FPS, clip_id="g", start=0, duration=25,
                      box=(160, 440, 1600, 220), colour="#c8c8c8")
    tall = variants.reframe(one_clip_spec(clip, (1920, 1080)), (1080, 1920), fps=FPS, out_dir=tmp_path / "r")
    lines = ink_rows(tall.spec, (1080, 1920), tmp_path / "g9")
    assert len(lines) >= 2
    for x0, x1 in lines:
        assert abs((x0 + x1) / 2 - 540) <= 1.5, lines
