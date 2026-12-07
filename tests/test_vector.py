"""Vector clips: Lottie structure, eases as bezier handles, SVG import, and renders through melt."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from mcp_kdenlive import vector as V
from mcp_kdenlive.vector.geometry import parse_color, parse_path
from mcp_kdenlive.vector.render import _melt

S = (320, 180)


def _keys(prop):
    return prop["k"] if prop["a"] else None


# -- structure -------------------------------------------------------------------------------

def test_scene_compiles_to_lottie_layers_top_first():
    scene = {"size": [320, 180], "fps": 25, "duration": "2s", "layers": [
        {"type": "rect", "id": "back", "x": 0, "y": 0, "w": 320, "h": 180, "fill": "#102030"},
        {"type": "ellipse", "id": "dot", "x": 140, "y": 70, "w": 40, "h": 40, "fill": "#ff000080",
         "stroke": "white", "stroke_width": 4}]}
    doc = V.to_lottie(scene)
    assert (doc["fr"], doc["op"], doc["w"], doc["h"]) == (25, 50, 320, 180)
    assert [layer["nm"] for layer in doc["layers"]] == ["dot", "back"]  # Lottie lists the top layer first
    dot = doc["layers"][0]["shapes"]
    assert [i["ty"] for i in dot] == ["el", "st", "fl"]
    assert dot[0]["p"]["k"] == [160.0, 90.0] and dot[0]["s"]["k"] == [40.0, 40.0]
    assert dot[2]["c"]["k"] == [1.0, 0.0, 0.0, 1] and dot[2]["o"]["k"] == pytest.approx(50.2, abs=0.1)
    assert doc["layers"][0]["ks"]["a"]["k"] == [160.0, 90.0, 0]  # pivot at the centre of the box


def test_eases_become_bezier_handles_hold_keys_or_baked_frames():
    def track(ease, prop="x", to=100):
        scene = {"size": [320, 180], "fps": 25, "duration": 30, "layers": [
            {"type": "rect", "w": 10, "h": 10, "fill": "red",
             "animate": [{"property": prop, "from": 0, "to": to, "duration": 20, "ease": ease}]}]}
        notes = []
        ks = V.to_lottie(scene, notes)["layers"][0]["ks"]
        return ks, notes

    ks, notes = track("cubic-bezier(0.2,0,0.1,1)")
    first = _keys(ks["p"])[0]
    assert first["o"] == {"x": [0.2] * 3, "y": [0.0] * 3} and first["i"] == {"x": [0.1] * 3, "y": [1.0] * 3}
    assert _keys(ks["p"])[1]["s"] == [105.0, 5.0, 0.0] and notes == []  # pivot 5 + offset 100
    ks, _ = track("power2.out")
    assert _keys(ks["p"])[0]["i"]["y"] == [1.0] * 3 and _keys(ks["p"])[0]["o"]["y"] == [1.0] * 3
    ks, _ = track("steps(4)")
    assert [k.get("h") for k in _keys(ks["p"])] == [1, 1, 1, 1, None]
    assert [k["t"] for k in _keys(ks["p"])] == [0, 5, 10, 15, 20]
    ks, notes = track("spring(0.3,2)")
    assert len(_keys(ks["p"])) == 21 and [n.code for n in notes] == ["baked"] and notes[0].fix
    ks, notes = track("power2.out", prop="opacity", to=1)
    assert _keys(ks["o"])[-1]["s"] == [100.0] and notes == []


def test_values_that_change_together_with_different_eases_are_baked():
    scene = {"size": [320, 180], "fps": 25, "duration": 30, "layers": [
        {"type": "rect", "w": 10, "h": 10, "fill": "red", "animate": [
            {"property": "x", "from": 0, "to": 100, "duration": 20, "ease": "power2.out"},
            {"property": "y", "from": 0, "to": 50, "duration": 20, "ease": "power2.in"}]}]}
    notes = []
    p = V.to_lottie(scene, notes)["layers"][0]["ks"]["p"]
    assert len(p["k"]) == 21 and "different eases" in notes[0].message
    scene["layers"][0]["animate"][1]["ease"] = "power2.out"
    notes = []
    p = V.to_lottie(scene, notes)["layers"][0]["ks"]["p"]
    assert len(p["k"]) == 2 and notes == []


def test_check_vector_reports_each_problem_with_a_fix():
    scene = {"size": [320, 180], "fps": 25, "duration": "1s", "colour": 1, "layers": [
        {"type": "star"},
        {"type": "rect", "w": 10, "h": 10},
        {"type": "path", "d": "M 0 0 Q", "stroke": "#zzz"},
        {"type": "ellipse", "w": 5, "h": 5, "fill": "red",
         "animate": [{"property": "scale", "from": 0, "to": 1, "duration": "2s"},
                     {"property": "scale_x", "from": 0, "to": 1, "duration": 5}]},
        {"type": "line", "points": [[0, 0]], "stroke": "white", "trim": [0, 2]}]}
    problems = V.check_vector(scene)
    codes = sorted(p.code for p in problems)
    assert codes == sorted(["unknown_field", "bad_layer_type", "invisible", "bad_path", "bad_color",
                            "keyframe_outside", "scale_conflict", "bad_points", "bad_trim"])
    assert all(p.fix.endswith(".") for p in problems)
    with pytest.raises(V.VectorError):
        V.to_lottie(scene)


def test_svg_path_data_reader():
    [sub] = parse_path("m10 10 h20 v20 H10 z")
    assert sub["v"] == [[10, 10], [30, 10], [30, 30], [10, 30]] and sub["c"]
    [arc] = parse_path("M0 0 a10 10 0 0120 0")  # packed arc flags: large 0, sweep 1, then x 20
    assert arc["v"][-1] == pytest.approx([20, 0]) and len(arc["v"]) == 3  # half circle in two quarter arcs
    mid = arc["v"][1]
    assert mid == pytest.approx([10, -10], abs=1e-6) or mid == pytest.approx([10, 10], abs=1e-6)
    [q] = parse_path("M0 0 Q 50 100 100 0 T 200 0")
    assert q["v"] == [[0, 0], [100, 0], [200, 0]] and q["o"][1] == pytest.approx([100 / 3, -200 / 3])  # T reflects
    two = parse_path("M0 0 L10 0 M20 0 L30 0")
    assert len(two) == 2
    assert parse_color("#f00") == (1.0, 0.0, 0.0, 1.0) and parse_color("none") is None
    assert parse_color([0, 128, 255, 0.5])[3] == 0.5


def test_from_svg_keeps_shapes_and_names_what_it_skips():
    svg = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 100">
      <g transform="translate(10 5)" stroke-width="2">
        <rect id="r" x="0" y="0" width="40" height="20" rx="4" fill="#336699"/>
        <rect x="0" y="0" width="40" height="20" fill="red" transform="rotate(45)"/>
        <circle cx="100" cy="50" r="10" fill="none" stroke="black"/>
        <polyline points="0,90 50,60 100,90" stroke="white" fill="red"/>
        <text x="0" y="0">Hej</text>
        <path d="M0 0 L5 5 L0 5 Z" stroke="url(#grad)"/>
      </g>
      <g transform="scale(2)"><line x1="0" y1="0" x2="10" y2="0" stroke="#fff" stroke-width="3"/></g>
    </svg>"""
    scene = V.from_svg(svg, fps=25, duration=10)
    assert scene["size"] == [200.0, 100.0]
    group, scaled = scene["layers"]
    rect, rotated, circle, poly, path = group["layers"]
    assert path["fill"] == "#000000" and "stroke" not in path  # SVG default fill; the gradient stroke is dropped
    assert rect == {"type": "rect", "x": 10.0, "y": 5.0, "w": 40.0, "h": 20.0, "radius": 4.0, "fill": "#336699",
                    "id": "r"}
    assert rotated["type"] == "path" and rotated["fill"] == "#ff0000"
    assert circle["type"] == "ellipse" and (circle["x"], circle["w"], circle["stroke_width"]) == (100.0, 20.0, 2.0)
    assert "fill" not in poly and poly["stroke"] == "#ffffff"
    assert scaled["layers"][0]["stroke_width"] == 6.0  # stroke scales with the transform
    assert scene["notes"] == ["skipped: text (use a Kdenlive title)",
                              "skipped: gradient or pattern paint (drawn as no paint)"]
    assert V.check_vector(scene) == []


def test_vector_clip_writes_the_file_and_gives_duration_and_content(tmp_path):
    scene = V.underline(200, size=(1920, 1080), fps=25, duration=10, hold=40)
    clip = V.vector_clip(scene, "ul", "V3", "beat:4", tmp_path, fps=50, x=10)
    assert clip["source"].endswith("/ul.json") and Path(clip["source"]).is_file()
    assert clip["duration"] == 100 and clip["x"] == 10 and clip["start"] == "beat:4"
    assert clip["content"] == {"w": 200.0, "h": 8.0, "anchor": [0.5, 0.62]}
    doc = json.loads(Path(clip["source"]).read_text(encoding="utf-8"))
    assert doc["op"] == 50 and V.is_vector_source(clip["source"]) and not V.is_vector_source("a.mp4")
    small = V.vector_clip(scene, "ul2", "V3", 0, tmp_path, frame_size=(1280, 720))
    assert small["content"] == {"w": 133.3, "h": 5.3, "anchor": [0.5, 0.62]}  # the producer scales to fit
    with pytest.raises(V.VectorError) as exc:
        V.write(scene, tmp_path / "x.svg")
    assert exc.value.problems[0].code == "bad_extension"


def test_bar_chart_gives_label_boxes_and_staggers_the_bars():
    scene = V.bar_chart([2, 4], labels=["A", "B"], size=S, fps=25, grow=10, stagger=5, hold=5)
    assert scene["duration"] == 5 + 10 + 5 and [b["text"] for b in scene["label_boxes"]] == ["A", "B"]
    bars = [l for l in scene["layers"] if l["id"].startswith("bar")]
    assert [b["animate"][0]["start"] for b in bars] == [0, 5]
    assert bars[0]["h"] == pytest.approx(bars[1]["h"] / 2)
    assert V.check_vector(scene) == []


# -- renders through melt ----------------------------------------------------------------------

needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt with the glaxnimate producer")


def _render(scene, tmp_path, frames, name="clip"):
    vf = V.write(scene, tmp_path / f"{name}.json")
    rc = V.render_check(vf.path, frames, work_dir=tmp_path / "work")
    assert rc.problems == []
    return vf, rc


def _close(got, want, tol=2):
    return all(abs(a - b) <= tol for a, b in zip(got, want)) and len(got) == len(want)


def _pad(box, p):
    x, y, w, h = box
    return (x - p, y - p, w + 2 * p, h + 2 * p)


@needs_melt
def test_render_line_draw(tmp_path):
    scene = V.line_draw("M40 90 L280 90", duration=20, ease="none", size=S, stroke="#ffcc00", stroke_width=8,
                        hold=5)
    vf, rc = _render(scene, tmp_path, [0, 10, 24])
    assert rc.box(0) is None
    assert rc.sample(10, 150, 90)[3] == 255 and rc.sample(10, 200, 90)[3] == 0  # half drawn: 40..160
    assert _close(rc.sample(24, 270, 90), (255, 204, 0, 255))
    assert rc.alpha_outside(24, _pad((40, 90, 240, 0), 5)) == 0


@needs_melt
def test_render_bar_chart(tmp_path):
    scene = V.bar_chart([1, 2], size=S, box=(40, 30, 240, 120), grow=10, stagger=5, hold=5, baseline=None,
                        colors=["#ff0000", "#0000ff"], ease="none")
    vf, rc = _render(scene, tmp_path, [0, 5, 19])
    assert rc.box(0) is None
    assert _close(rc.sample(19, 100, 140), (255, 0, 0, 255)) and rc.sample(19, 100, 80)[3] == 0  # half-height bar
    assert _close(rc.sample(19, 220, 40), (0, 0, 255, 255))  # full-height bar
    assert rc.sample(5, 100, 145)[3] == 255 and rc.sample(5, 100, 100)[3] == 0  # grows from the baseline
    assert rc.alpha_outside(19, _pad((40, 30, 240, 120), 1)) == 0


@needs_melt
def test_render_progress_ring(tmp_path):
    scene = V.progress_ring(0.5, size=S, radius=60, stroke_width=10, color="#00ff00", track_color=None,
                            duration=10, ease="none", hold=5)
    vf, rc = _render(scene, tmp_path, [14])
    assert _close(rc.sample(14, 220, 90), (0, 255, 0, 255))  # right side drawn (clockwise from the top)
    assert rc.sample(14, 100, 90)[3] == 0  # left side not
    assert rc.alpha_outside(14, _pad((100, 30, 120, 120), 6)) == 0


@needs_melt
def test_render_underline_grows_from_the_left(tmp_path):
    scene = V.underline(200, x=60, y=90, size=S, thickness=10, color="#ffffff", duration=10, ease="none", hold=5)
    vf, rc = _render(scene, tmp_path, [5, 14])
    assert rc.sample(5, 100, 90)[3] == 255 and rc.sample(5, 220, 90)[3] == 0
    assert _close(rc.sample(14, 250, 90), (255, 255, 255, 255))
    assert rc.alpha_outside(14, _pad((60, 85, 200, 10), 1)) == 0


@needs_melt
def test_render_box_reveal_covers_then_leaves(tmp_path):
    scene = V.box_reveal(200, 60, size=S, color="#ff3366", duration=6, cover=4, ease="none", hold=3)
    vf, rc = _render(scene, tmp_path, [0, 8, 18])
    assert vf.duration == 6 + 4 + 6 + 3
    assert rc.box(0) is None
    assert rc.box(8) == (60, 60, 200, 60) and _close(rc.sample(8, 160, 90), (255, 51, 102, 255))
    assert rc.alpha_outside(8, _pad((60, 60, 200, 60), 1)) == 0
    assert rc.box(18) is None


@needs_melt
def test_render_arrow_head_at_the_tip(tmp_path):
    scene = V.arrow((40, 140), (280, 40), size=S, color="#ffffff", stroke_width=6, head=20, duration=10, hold=5)
    vf, rc = _render(scene, tmp_path, [0, 14])
    assert rc.box(0) is None
    assert rc.sample(14, 278, 41)[3] == 255
    left, top, w, h = rc.box(14)
    assert (left, top) == pytest.approx((37, 37), abs=2) and left + w == pytest.approx(284, abs=2)
    assert rc.alpha_outside(14, _pad((40, 40, 240, 100), 25)) == 0


@needs_melt
def test_render_svg_import(tmp_path):
    scene = V.from_svg('<svg viewBox="0 0 320 180"><rect x="20" y="20" width="100" height="50" fill="#e15759"/>'
                       '<circle cx="220" cy="100" r="40" fill="#4e79a7"/></svg>', duration=5)
    vf, rc = _render(scene, tmp_path, [0])
    assert _close(rc.sample(0, 70, 45), (225, 87, 89, 255)) and _close(rc.sample(0, 220, 100), (78, 121, 167, 255))
    assert rc.sample(0, 170, 45)[3] == 0
    assert rc.alpha_outside(0, _pad((20, 20, 240, 120), 1)) == 0
    assert vf.content == {"w": 240.0, "h": 120.0, "anchor": [0.4375, 0.4444]}  # x 20..260, y 20..140
    assert math.isclose(rc.box(0)[0], 20, abs_tol=1)


def test_a_vector_clip_is_a_normal_clip_in_the_edit_spec(tmp_path):
    from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate
    from mcp_kdenlive.edit.kdenlive_backend import source_has_audio

    clip = V.vector_clip(V.progress_ring(0.6, fps=25), "ring", "V2", "1s", tmp_path)
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [clip]}
    assert validate(spec, 25) == [] and not source_has_audio(clip["source"])
    result = apply_edit(MemoryBackend(fps=25), spec, 25)
    assert result.ok and [op.kind for op in result.operations][-1] == "insert_clip"
    spec["clips"][0] = dict(clip, track="A1")
    assert [p.code for p in validate(spec, 25)] == ["wrong_track_kind"]


@needs_melt
@pytest.mark.parametrize("ease", ["back.out", "power2.inOut"])
def test_render_follows_fitted_eases_mid_segment(tmp_path, ease):
    """Fitted handles reach outside 0..1 (back.out overshoots); the producer must honour them."""
    from mcp_kdenlive.edit.animate import ease_value

    scene = {"size": [320, 180], "fps": 25, "duration": 30, "layers": [
        {"type": "rect", "x": 20, "y": 80, "w": 20, "h": 20, "fill": "red",
         "animate": [{"property": "x", "from": 0, "to": 200, "duration": 20, "ease": ease}]}]}
    frames = [3, 6, 10, 14, 17]
    vf, rc = _render(scene, tmp_path, frames)
    assert vf.notes == []  # native handles, not baked
    for f in frames:
        x, _y, w, _h = rc.box(f)
        assert x + w / 2 == pytest.approx(30 + 200 * ease_value(ease, f / 20), abs=1.2), f


@needs_melt
@pytest.mark.parametrize("name", ["underline", "arrow"])
def test_the_preview_draws_a_vector_clip_as_the_glaxnimate_producer(tmp_path, name):
    """E17 f (measured 2026-12-07): melt's loader picks the glaxnimate producer for a .json clip in the
    preview, as for a clip Kdenlive imports. Inside and outside the shapes the frames agree within 2
    levels; only anti-aliased edge pixels differ, so the drawn box is the same within 1 px."""
    import numpy as np
    from PIL import Image

    from mcp_kdenlive.preview import render_frames
    size, bg = (480, 270), np.array([0x20, 0x30, 0x40])
    scene = {"underline": lambda: V.underline(200, x=60, y=90, size=size, thickness=10, color="#d01020",
                                              duration=10, ease="none", hold=20),
             "arrow": lambda: V.arrow((100, 200), (380, 80), size=size, fps=25)}[name]()
    clip = V.vector_clip(scene, name, "V2", 0, tmp_path / "clip", fps=25, frame_size=size)
    f = clip["duration"] - 1
    rc = V.render_check(clip["source"], [f], work_dir=tmp_path / "work")
    spec = {"frame_size": list(size), "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": [{"id": "bg", "source": "color:#203040", "track": "V1", "start": 0,
                       "duration": clip["duration"]}, clip]}
    shown = render_frames(spec, [f], tmp_path / "pv", 25, frame_size=size, scale=1.0)
    pv = np.asarray(Image.open(shown.paths[f]).convert("RGB")).astype(float)
    rgba = rc.images[f].astype(float)
    alpha = rgba[..., 3:4] / 255
    want = rgba[..., :3] * alpha + bg * (1 - alpha)
    diff = np.abs(pv - want).max(axis=2)

    def eroded(mask):
        out = mask.copy()
        out[1:-1, 1:-1] = mask[1:-1, 1:-1] & mask[:-2, 1:-1] & mask[2:, 1:-1] & mask[1:-1, :-2] & mask[1:-1, 2:]
        return out
    inside, outside = eroded(rgba[..., 3] == 255), eroded(rgba[..., 3] == 0)
    assert inside.any() and diff[inside].max() <= 3 and diff[outside].max() <= 3
    ink = np.abs(pv - bg).max(axis=2) > np.abs(want - bg).max(axis=2).max() / 2
    ys, xs = np.nonzero(ink)
    gx, gy, gw, gh = rc.box(f)
    assert max(abs(xs.min() - gx), abs(ys.min() - gy), abs(xs.max() + 1 - gx - gw), abs(ys.max() + 1 - gy - gh)) <= 1
