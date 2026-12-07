"""variants.reframe and checks.phone_sheet (task 16C)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.checks.phone import phone_sheet
from mcp_kdenlive.checks.preflight import preflight
from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate
from mcp_kdenlive.variants import reframe
from mcp_kdenlive.vector.render import _melt

FPS = 25
WIDE = (320, 180)
TALL = (180, 320)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def halves(tmp_path) -> str:
    img = Image.new("RGB", WIDE, (255, 0, 0))
    img.paste((0, 0, 255), (160, 0, 320, 180))
    path = tmp_path / "halves.png"
    img.save(path)
    return path.as_posix()


def title(path: Path, text: str, px: int = 24, x: int = 20, y: int = 70, box_w: int = 280) -> str:
    path.write_text(
        f'<kdenlivetitle width="{WIDE[0]}" height="{WIDE[1]}" duration="50" out="49" LC_NUMERIC="C">'
        f'<item type="QGraphicsTextItem" z-index="0"><position x="{x}" y="{y}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
        f'<content font="Arial" font-pixel-size="{px}" font-weight="400" font-color="255,255,255,255" '
        f'alignment="4" box-width="{box_w}">{text}</content></item>'
        f'<startviewport rect="0,0,320,180"/><endviewport rect="0,0,320,180"/>'
        f'<background color="0,0,0,0"/></kdenlivetitle>\n', encoding="utf-8")
    return path.as_posix()


def film(tmp_path, clips) -> dict:
    return {"frame_size": list(WIDE), "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": clips}


def test_focus_field_validates_and_apply_ignores_it(tmp_path):
    spec = film(tmp_path, [{"id": "a", "source": halves(tmp_path), "track": "V1", "start": 0, "duration": 25,
                            "focus": [0.25, 0.5]}])
    assert validate(spec, FPS) == []
    memory = MemoryBackend(fps=FPS, frame_size=WIDE)
    assert apply_edit(memory, spec, FPS).ok
    assert apply_edit(memory, spec, FPS, dry_run=True).operations == []
    spec["clips"][0]["focus"] = [1.5, 0]
    [p] = validate(spec, FPS)
    assert p.code == "bad_value" and "focus" in p.fix


@needs_melt
def test_cover_keeps_the_focus_in_view(tmp_path):
    from mcp_kdenlive.preview import render_frames
    src = halves(tmp_path)
    for focus, expect_centre in (([0.25, 0.5], "red"), ([0.75, 0.5], "blue"), ([0.0, 0.5], "red")):
        spec = film(tmp_path, [{"id": "a", "source": src, "track": "V1", "start": 0, "duration": 25,
                                "focus": focus}])
        r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
        assert r.notes == [], r.notes
        f = render_frames(r.spec, [5], tmp_path / f"f{focus[0]}", FPS, frame_size=TALL).paths[5]
        img = np.asarray(Image.open(f).convert("RGB")).astype(int)
        centre = img[160, 90]
        assert (centre[0] > 200) == (expect_centre == "red") and (centre[2] > 200) == (expect_centre == "blue")
        for corner in (img[1, 1], img[1, -2], img[-2, 1], img[-2, -2]):
            assert corner.max() > 200, "an edge shows: the cover failed"
        if focus[0] == 0.0:  # clamped to the source's left edge: the whole frame is the red half
            assert img[160, 170][0] > 200


def test_ken_burns_keeps_its_framing_and_eases(tmp_path):
    spec = film(tmp_path, [{"id": "a", "source": halves(tmp_path), "track": "V1", "start": 0, "duration": 50,
                            "animate": [{"property": "scale", "from": 1, "to": 1.5, "duration": 49, "ease": "sine.inOut"},
                                        {"property": "x", "from": 0, "to": -40, "duration": 49, "ease": "sine.inOut"}]}])
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
    assert r.notes == []
    tracks = {t["property"]: t["keyframes"] for t in r.spec["clips"][0]["animate"]}
    cover = 320 / 180 * 180 / 180  # the 16:9 picture fitted to 180 wide is 101 high: cover is 320 / 101.25
    s0, s1 = (k["value"] for k in tracks["scale"])
    assert abs(s0 - 320 / (180 * 180 / 320)) < 0.01 and abs(s1 / s0 - 1.5) < 1e-3 and cover
    x0, x1 = (k["value"] for k in tracks["x"])
    assert x0 == 0 and abs(x1 - (-40 * s0 * (180 / 320))) < 0.1
    assert tracks["x"][1]["ease"] == "sine.inOut"


def test_pip_keeps_its_share_or_says_it_does_not_fit(tmp_path):
    src = halves(tmp_path)
    ok = film(tmp_path, [{"id": "p", "source": src, "track": "V2", "start": 0, "duration": 25,
                          "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.3}]}]}])
    r = reframe(ok, TALL, fps=FPS, out_dir=tmp_path / "o1")
    assert r.notes == []
    out = film(tmp_path, [{"id": "p", "source": src, "track": "V2", "start": 0, "duration": 25,
                           "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.5}]},
                                       {"property": "x", "keyframes": [{"at": 0, "value": 200}]}]}])
    [note] = reframe(out, TALL, fps=FPS, out_dir=tmp_path / "o2").notes
    assert note.code == "pip_does_not_fit" and note.fix


def test_title_is_wrapped_into_title_safe_and_the_original_stays(tmp_path):
    src = title(tmp_path / "t.kdenlivetitle", "A rather long headline here")
    before = Path(src).read_bytes()
    spec = film(tmp_path, [{"id": "bg", "source": halves(tmp_path), "track": "V1", "start": 0, "duration": 50},
                           {"id": "t", "source": src, "track": "V2", "start": 0, "duration": 50}])
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out", min_text_px=4)
    assert Path(src).read_bytes() == before
    new = r.spec["clips"][1]["source"]
    assert new != src and new in r.files
    root = ET.parse(new).getroot()
    assert (root.get("width"), root.get("height")) == ("180", "320")
    lines = root.findall(".//content")  # a wrapped title is one item per line, each centred by its ink (E25 a)
    assert len(lines) >= 2 and " ".join(c.text for c in lines) == "A rather long headline here"
    assert all(int(c.get("font-pixel-size")) <= 24 for c in lines)
    ys = [float(i.find("position").get("y")) for i in root.iter("item")]
    assert ys == sorted(ys) and len(set(ys)) == len(ys)
    pf = preflight(r.spec, FPS, contrast=False, out_dir=tmp_path / "pf")
    assert pf.ready and not [p for p in pf.warnings if p.code.startswith("text_outside")], pf.summary
    small = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out2", min_text_px=40)
    assert [n.code for n in small.notes] == ["text_too_small"]


def test_kinetic_text_is_laid_out_again(tmp_path):
    from mcp_kdenlive.text import kinetic_text
    kt = kinetic_text("one two three", "Arial", 30, (20, 60, 280, 60), tmp_path / "kt", FPS, frame_size=WIDE,
                      tracks=["V2", "V3", "V4", "V5"], mode="titles", prefix="kt")
    spec = film(tmp_path, kt.clips)
    spec["tracks"] += [{"id": t, "kind": "video"} for t in ("V3", "V4", "V5")]
    assert validate(spec, FPS) == []
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
    assert r.notes == [] and len(r.spec["clips"]) == len(kt.clips)
    for c in r.spec["clips"]:
        root = ET.parse(c["source"]).getroot()
        assert root.get("width") == "180" and str(tmp_path / "out") in str(Path(c["source"]).resolve())
    assert validate(r.spec, FPS) == []


def test_generator_gets_a_base_for_the_new_size(tmp_path):
    from mcp_kdenlive.shaders.library import base_picture, generator_clip
    clip = generator_clip("vignette", "v", "V2", 0, 25, out_dir=tmp_path / "gen", frame_size=WIDE)
    assert clip["source"] == "color:#000000"  # a colour fills any frame: nothing to change
    r = reframe(film(tmp_path, [clip]), TALL, fps=FPS, out_dir=tmp_path / "out")
    assert r.spec["clips"][0]["source"] == "color:#000000" and not r.notes
    old = dict(clip, source=base_picture(WIDE, tmp_path / "gen").as_posix())  # a spec written before
    r = reframe(film(tmp_path, [old]), TALL, fps=FPS, out_dir=tmp_path / "out")
    assert r.spec["clips"][0]["source"].endswith("base_180x320.png") and Image.open(r.spec["clips"][0]["source"]).size == TALL


@needs_melt
def test_phone_sheet_flags_small_text_for_each_variant(tmp_path):
    spec = film(tmp_path, [{"id": "bg", "source": halves(tmp_path), "track": "V1", "start": 0, "duration": 50},
                           {"id": "t", "source": title(tmp_path / "s.kdenlivetitle", "tiny", px=10), "track": "V2",
                            "start": 0, "duration": 50}])
    tall = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "tall", min_text_px=1).spec
    sheet = phone_sheet({"wide": spec, "tall": tall}, FPS, tmp_path / "phone")
    assert set(sheet.paths) == {"wide", "tall"} and all(Path(p).is_file() for p in sheet.paths.values())
    # 10 px in a 320 wide frame is 11.2 px on the phone; kept at 10 px in the 180 wide frame it is 20 px
    assert sheet.text_px["wide"]["t"] == pytest.approx(10 * 360 / 320, abs=0.1)
    assert sheet.text_px["tall"]["t"] == pytest.approx(20, abs=0.1)
    assert [p.where for p in sheet.problems] == ["wide: clip 't'"] and "under 14 px" in sheet.summary


def test_kinetic_text_that_needs_more_tracks_gets_them_with_a_note(tmp_path):
    """1e6e3e3 review: the tall layout wraps into more lines, so more pieces move at once."""
    from mcp_kdenlive.text import kinetic_text
    kt = kinetic_text("alpha beta gamma delta", "Arial", 24, (20, 60, 280, 60), tmp_path / "kt", FPS,
                      frame_size=WIDE, by="line", mode="titles", prefix="kt", stagger=2, tracks=["V2", "V3"])
    assert kt.tracks_needed == 2
    spec = film(tmp_path, kt.clips)
    spec["tracks"] += [{"id": "V3", "kind": "video"}, {"id": "V4", "kind": "video"}]
    assert validate(spec, FPS) == []
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
    [note] = [n for n in r.notes if n.code == "tracks_added"]
    assert "added KT1 above V3" in note.message and note.fix
    assert [t["id"] for t in r.spec["tracks"]] == ["V1", "V2", "V3", "KT1", "V4"]
    assert {c["track"] for c in r.spec["clips"]} == {"V2", "V3", "KT1"}
    assert validate(r.spec, FPS) == []


def test_kinetic_text_that_cannot_be_laid_out_is_a_note_not_an_exception(tmp_path, monkeypatch):
    from mcp_kdenlive import text as text_pkg
    from mcp_kdenlive.text import kinetic_text
    kt = kinetic_text("one two", "Arial", 24, (20, 60, 280, 60), tmp_path / "kt", FPS, frame_size=WIDE,
                      mode="titles", prefix="kt", tracks=["V2", "V3", "V4"])
    spec = film(tmp_path, kt.clips)
    spec["tracks"] += [{"id": "V3", "kind": "video"}, {"id": "V4", "kind": "video"}]

    def broken(*a, **k):
        raise ValueError("the exit needs at least 2 frames; pass a longer exit_length")
    monkeypatch.setattr(text_pkg, "kinetic_text", broken)
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
    [note] = [n for n in r.notes if n.code == "kinetic_not_reframed"]
    assert "exit needs at least 2 frames" in note.message and note.fix.startswith("Write kinetic text 'kt' again")
    assert [c["source"] for c in r.spec["clips"]] == [c["source"] for c in kt.clips]


def test_a_spec_with_problems_is_not_reframed(tmp_path):
    """1e6e3e3 review: an unknown field ("size") was accepted silently."""
    spec = film(tmp_path, [{"id": "a", "source": halves(tmp_path), "track": "V1", "start": 0, "duration": 25,
                            "size": 2}])
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "out")
    assert not r.ok and r.problems[0].where.startswith("clips[0]") and "size" in r.problems[0].message
    assert r.spec == spec and r.files == [] and not (tmp_path / "out").exists()


def test_kinetic_ass_records_its_arguments_and_is_laid_out_again(tmp_path):
    from mcp_kdenlive.text import kinetic_text
    from mcp_kdenlive.variants import reframe_ass
    kt = kinetic_text("one two three four five", "Arial", 24, (20, 60, 280, 60), tmp_path / "kt", FPS,
                      frame_size=WIDE, mode="ass", prefix="sub", start=50)
    head = Path(kt.ass_path).read_text(encoding="utf-8").splitlines()
    assert head[0] == "[Script Info]" and head[1].startswith("; kinetic-args: {")
    r = reframe(film(tmp_path, []), TALL, fps=FPS, out_dir=tmp_path / "out", subtitles=[kt.ass_path])
    [path] = r.files
    text = Path(path).read_text(encoding="utf-8")
    assert "PlayResX: 180" in text and "PlayResY: 320" in text and path != kt.ass_path
    assert text.count("Dialogue:") >= 5 and "0:00:02.00" in text  # still starts at frame 50
    again = reframe_ass(path, WIDE, tmp_path / "back")  # the new file records its arguments too
    assert again.ok and "PlayResX: 320" in Path(again.files[0]).read_text(encoding="utf-8")
    plain = tmp_path / "plain.ass"
    plain.write_text("[Script Info]\nScriptType: v4.00+\n", encoding="utf-8")
    [p] = reframe_ass(plain, TALL, tmp_path / "x").problems
    assert p.code == "not_kinetic_ass" and p.fix


def test_a_clip_with_a_content_box_has_scale_one_whatever_its_text_size():
    """E12 (b): the scale was the content box width over the frame width, so the text height grew
    with the square of the font size (an artist line read 1.6 px and asked for 453 px)."""
    from mcp_kdenlive.checks.phone import clip_scale_at
    size = (1920, 1080)
    for w in (120, 428, 900):
        clip = {"id": "t", "start": 0, "duration": 50, "content": {"w": w, "h": 60, "anchor": [0.5, 0.5]}}
        assert clip_scale_at(clip, 25, FPS, size) == pytest.approx(1.0)
        half = dict(clip, animate=[{"property": "scale", "from": 0.5, "to": 0.5, "duration": 50}])
        assert clip_scale_at(half, 25, FPS, size) == pytest.approx(0.5)
    assert clip_scale_at({"id": "bg", "start": 0, "duration": 50}, 25, FPS, size) == pytest.approx(1.0)


def test_a_builder_vector_is_built_again_for_the_new_frame(tmp_path):
    """E12 (f): the accent line was only fitted into the tall frame and landed on the title."""
    import json

    from mcp_kdenlive.vector import line_draw, underline, vector_clip
    line = vector_clip(underline(160, x=80, y=120, size=WIDE, thickness=4), "accent", "V2", 0, tmp_path / "v", FPS,
                       frame_size=WIDE)
    free = vector_clip(line_draw("M20 20 L300 160", size=WIDE), "scribble", "V3", 0, tmp_path / "v", FPS,
                       frame_size=WIDE)
    spec = film(tmp_path, [line, free])
    spec["tracks"].append({"id": "V3", "kind": "video"})
    r = reframe(spec, TALL, fps=FPS, out_dir=tmp_path / "tall")
    accent = next(c for c in r.spec["clips"] if c["id"] == "accent")
    doc = json.loads(open(accent["source"], encoding="utf-8").read())
    assert (doc["w"], doc["h"]) == TALL and doc["meta"]["builder"]["name"] == "underline"
    args = doc["meta"]["builder"]["args"]
    k = 180 / 180  # shorter side 180 in both
    assert args["width"] == pytest.approx(160 * k) and args["y"] == pytest.approx(120 * 320 / 180)
    assert args["x"] + args["width"] / 2 == pytest.approx((80 + 80) * 180 / 320)  # the centre keeps its place
    assert accent["content"]["anchor"][1] == pytest.approx(120 * 320 / 180 / 320, abs=0.01)
    assert any(n.code == "vector_rebuilt" and n.where == "clip 'accent'" for n in r.notes)
    scribble = next(c for c in r.spec["clips"] if c["id"] == "scribble")
    assert scribble["source"] == free["source"]  # free path data: fitted by the producer, as before


def test_a_relative_out_dir_gives_absolute_paths(tmp_path, monkeypatch):
    """E12 (f): reframe(out_dir="tall") wrote "tall/..." into the spec."""
    monkeypatch.chdir(tmp_path)
    spec = film(tmp_path, [{"id": "t", "source": title(tmp_path / "s.kdenlivetitle", "hello"), "track": "V2",
                            "start": 0, "duration": 50}])
    r = reframe(spec, TALL, fps=FPS, out_dir="tall")
    t = next(c for c in r.spec["clips"] if c["id"] == "t")
    assert Path(t["source"]).is_absolute() and all(Path(f).is_absolute() for f in r.files)
