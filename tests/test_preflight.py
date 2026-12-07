"""preflight and capabilities (task 16A)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from PIL import Image

from mcp_kdenlive.checks.capabilities import CLIENT_METHODS, capabilities, missing_client_methods
from mcp_kdenlive.checks.preflight import contrast_ratio, preflight, preflight_text, title_look
from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClient

FPS = 25
SIZE = (320, 180)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def title(path: Path, text="Hello", x=60, y=70, px=28, colour="255,255,255,255", outline=0, box_w=200) -> str:
    path.write_text(
        f'<kdenlivetitle width="{SIZE[0]}" height="{SIZE[1]}" duration="50" out="49" LC_NUMERIC="C">'
        f'<item type="QGraphicsTextItem" z-index="0"><position x="{x}" y="{y}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
        f'<content font="Arial" font-pixel-size="{px}" font-weight="400" font-color="{colour}" '
        f'font-outline="{outline}" font-outline-color="0,0,0,255" alignment="4" box-width="{box_w}">{text}</content>'
        f'</item><startviewport rect="0,0,{SIZE[0]},{SIZE[1]}"/><endviewport rect="0,0,{SIZE[0]},{SIZE[1]}"/>'
        f'<background color="0,0,0,0"/></kdenlivetitle>\n', encoding="utf-8")
    return path.as_posix()


def film(tmp_path, bg=(0, 0, 0), **title_args) -> dict:
    Image.new("RGB", SIZE, bg).save(tmp_path / "bg.png")
    return {"frame_size": list(SIZE), "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": [{"id": "bg", "source": (tmp_path / "bg.png").as_posix(), "track": "V1", "start": 0,
                       "duration": 75},
                      {"id": "t", "source": title(tmp_path / "t.kdenlivetitle", **title_args), "track": "V2",
                       "start": 0, "duration": 75}]}


def test_title_look_measures_the_centred_text():
    import tempfile
    with tempfile.TemporaryDirectory(dir="F:/kdenlive-work/tmp") as d:
        look = title_look(title(Path(d) / "a.kdenlivetitle", "Hello", x=60, box_w=200))
    l, t, w, h = look.box
    assert 0 < w < 200 and abs((l + w / 2) - 160) < 1 and t == 70 and look.colour == (255, 255, 255)
    assert contrast_ratio(1.0, 0.0) == 21.0


def test_assertions_live_in_the_spec_and_apply_ignores_them(tmp_path):
    spec = film(tmp_path)
    spec["assertions"] = [{"kind": "holdsFor", "clip": "t", "min": "1s"}]
    assert validate(spec, FPS) == []
    memory = MemoryBackend(fps=FPS, frame_size=SIZE)
    assert apply_edit(memory, spec, FPS).ok
    assert apply_edit(memory, spec, FPS, dry_run=True).operations == []
    spec["assertions"] = [{"kind": "endsBy", "clip": "t", "by": "1s"}]
    r = preflight(spec, FPS, contrast=False, out_dir=tmp_path / "pf")
    assert not r.ready and r.summary.startswith("not ready: 1 error") and r.errors[0].fix


def test_spec_problems_stop_preflight_early(tmp_path):
    spec = film(tmp_path)
    spec["clips"][1]["track"] = "V9"
    r = preflight(spec, FPS, out_dir=tmp_path / "pf")
    assert not r.ready and all(p.fix for p in r.errors)
    assert any("the spec has problems" in s for s in r.skipped)


def test_text_outside_frame_is_an_error_and_outside_title_safe_a_warning(tmp_path):
    out = preflight(film(tmp_path, x=280, box_w=0), FPS, contrast=False, out_dir=tmp_path / "a")
    assert [p.code for p in out.errors] == ["text_outside_frame"] and "'t'" in out.errors[0].where
    edge = preflight(film(tmp_path, x=0, y=2, box_w=0), FPS, contrast=False, out_dir=tmp_path / "b")
    assert edge.ready and [p.code for p in edge.warnings] == ["text_outside_title_safe"]
    moved = film(tmp_path)
    moved["clips"][1]["animate"] = [{"property": "x", "from": 0, "to": 400, "start": 0, "duration": 50}]
    r = preflight(moved, FPS, contrast=False, out_dir=tmp_path / "c")
    assert [p.code for p in r.errors] == ["text_outside_frame"]


def test_short_hold_and_captions_are_warnings(tmp_path):
    spec = film(tmp_path, text="Five words in this line", px=16)
    spec["clips"][1]["duration"] = 20
    srt = tmp_path / "c.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:00,400\nfar too many words to read in so short a time\n",
                   encoding="utf-8")
    r = preflight(spec, FPS, captions=srt, contrast=False, out_dir=tmp_path / "pf")
    codes = {p.code for p in r.warnings}
    assert r.ready and "short_hold" in codes and "reading_speed" in codes
    assert r.summary.startswith("ready (") and "no render_path" in r.summary


@needs_melt
def test_contrast_with_the_picture_under_the_text(tmp_path):
    (tmp_path / "w").mkdir()
    low = preflight(film(tmp_path / "w", (235, 235, 235)), FPS, out_dir=tmp_path / "w" / "pf")
    [p] = [p for p in low.warnings if p.code == "low_contrast"]
    assert "outline" in p.fix and Path(low.preview_frames["t"]).is_file()
    (tmp_path / "b").mkdir()
    assert not [p for p in preflight(film(tmp_path / "b", (10, 10, 10)), FPS, out_dir=tmp_path / "b" / "pf").warnings
                if p.code == "low_contrast"]
    (tmp_path / "o").mkdir()
    outlined = preflight(film(tmp_path / "o", (235, 235, 235), outline=3), FPS, out_dir=tmp_path / "o" / "pf")
    assert not [p for p in outlined.warnings if p.code == "low_contrast"]


@needs_melt
def test_render_checks_frames_and_loudness_skip(tmp_path):
    from mcp_kdenlive.preview import render_video
    spec = film(tmp_path, (90, 90, 90))
    video = tmp_path / "film.mp4"
    render_video(spec, video, FPS, frame_size=SIZE, scale=1)
    r = preflight(spec, FPS, render_path=video, contrast=False, out_dir=tmp_path / "pf")
    assert r.ready, preflight_text(r)
    assert [p.code for p in r.warnings] == ["silent_render"]
    longer = film(tmp_path, (90, 90, 90))
    for c in longer["clips"]:
        c["duration"] = 100
    r = preflight(longer, FPS, render_path=video, contrast=False, out_dir=tmp_path / "pf2")
    assert "wrong_frames" in [p.code for p in r.errors] and r.summary.startswith("not ready")
    assert "fix:" in preflight_text(r)


def test_client_method_table_covers_every_call_of_the_backend():
    src = (Path(__file__).parents[1] / "mcp_kdenlive" / "edit" / "kdenlive_backend.py").read_text(encoding="utf-8")
    used = set(re.findall(r"self\.client\.([a-z_]+)\(", src))
    used |= set(re.findall(r'_(?:call|read|emit)\("([a-z_]+)"', src))
    used |= set(re.findall(r'\("((?:get|set|import)_[a-z_]+)", \[', src))  # read sets: ("method", [args])
    used |= set(re.findall(r'has\("([a-z_]+)"\)', src))
    used |= set(re.findall(r'getattr\(self\.client, "([a-z_]+)"', src))
    used |= set(re.findall(r'for m in \(([^)]*)\)', src) and
                re.findall(r'"([a-z_]+)"', " ".join(re.findall(r'for m in \(([^)]*)\)', src))))
    assert used - set(CLIENT_METHODS) == set()


def test_capabilities_lists_client_gaps_and_works_offline(tmp_path):
    class Old(FakeClient):
        set_mix_param = None
    client = Old(project_path=tmp_path / "film.kdenlive")
    gaps = missing_client_methods(client)
    assert "set_mix_param" in gaps and "wipes" in gaps["set_mix_param"]
    assert not gaps["set_mix_param"].startswith("REQUIRED") and gaps["get_clip_note"].startswith("REQUIRED")
    caps = capabilities()
    assert caps.kdenlive is None and set(caps.effects) and caps.fonts > 0
    if _melt(None).exists():
        assert caps.mlt_version and re.match(r"\d+\.\d+\.\d+$", caps.mlt_version) and caps.shaders
    assert "melt:" in caps.text() and caps.work_dir and caps.work_dir.isascii()
    assert f"work folder: {caps.work_dir}" in caps.text()


def test_text_over_the_content_box_of_a_clip_below_is_a_warning_naming_both(tmp_path):
    spec = film(tmp_path)
    spec["clips"][0]["content"] = {"w": 100, "h": 40, "anchor": [0.5, 0.5]}  # a logo in the middle of bg
    r = preflight(spec, FPS, contrast=False, out_dir=tmp_path / "a")
    [p] = [w for w in r.warnings if w.code == "text_over_content"]
    assert r.ready and p.where == "clip 't'" and "clip 'bg'" in p.message and "track V1" in p.message
    assert "frames 0-74" in p.message and "'t'" in p.fix and "'bg'" in p.fix
    spec["clips"][0]["content"]["anchor"] = [0.5, 0.15]  # above the text
    assert not [w for w in preflight(spec, FPS, contrast=False, out_dir=tmp_path / "b").warnings
                if w.code == "text_over_content"]
    spec["clips"][0]["content"]["anchor"] = [0.5, 0.5]
    spec["clips"][1]["animate"] = [{"property": "opacity", "from": 0, "to": 0, "duration": 75}]  # never shows
    assert not [w for w in preflight(spec, FPS, contrast=False, out_dir=tmp_path / "c").warnings
                if w.code == "text_over_content"]


def test_capabilities_reports_the_versions_of_a_connected_kdenlive(tmp_path):
    from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
    client = FakeClient(project_path=tmp_path / "film.kdenlive")
    caps = capabilities(KdenliveBackend(client))
    assert caps.versions["scripting"] == 3 and caps.kdenlive.startswith("26.12.0-fake (MLT 7.42.0")
    assert "Kdenlive: 26.12.0-fake" in caps.text() and "scripting 3" in caps.text()
    client.get_version = lambda: {"scripting": 1, "error": "no such method scriptGetVersion"}
    old = capabilities(KdenliveBackend(client))
    assert old.kdenlive == "connected (scripting 1)" and any("older Kdenlive build" in n for n in old.notes)


def test_still_text_outside_the_frame_gets_size_wrap_or_move_first(tmp_path):
    out = preflight(film(tmp_path, x=280, box_w=0), FPS, contrast=False, out_dir=tmp_path / "a")
    [p] = out.errors
    m = re.match(r"Make the text of 't' smaller with text\.fit_size, wrap it \(text\.wrap\), or move its box "
                 r"(\d+) px left\.$", p.fix)
    assert m and int(m.group(1)) > 0, p.fix
    moved = film(tmp_path)
    moved["clips"][1]["animate"] = [{"property": "x", "from": 0, "to": 400, "start": 0, "duration": 50}]
    [q] = preflight(moved, FPS, contrast=False, out_dir=tmp_path / "c").errors
    assert q.fix.startswith("Reduce the x/y/scale animation of 't'")
