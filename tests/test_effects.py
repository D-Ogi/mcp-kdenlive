"""Clip effects: table, checks, compile to MLT strings, planner, backends, and pixels through melt."""

from __future__ import annotations

import copy
import os
import subprocess

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, validate
from mcp_kdenlive.edit.effects import EFFECTS, canonical_effects, check_effects, compile_effect
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClient

FPS = 25
SIZE = (160, 90)


def clip_spec(effects, duration=50):
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": duration,
                       "effects": effects}]}


def compiled(effect, duration=50):
    entries, notes = canonical_effects([effect], FPS, duration, SIZE)
    return entries[0]["mlt"], notes


# -- checks ---------------------------------------------------------------------------------------

def test_unknown_effect_lists_the_names():
    [p] = check_effects([{"id": "g", "effect": "glow"}], FPS, "clip")
    assert p.code == "unknown_effect" and "blur, brightness, saturation" in p.fix and "'raw': true" in p.fix


def test_unknown_param_and_out_of_range_name_the_valid_ones():
    problems = check_effects([{"id": "b", "effect": "blur", "params": {"size": 2}},
                              {"id": "s", "effect": "saturation", "params": {"amount": 9}}], FPS, "clip")
    assert [p.code for p in problems] == ["unknown_param", "out_of_range"]
    assert "radius" in problems[0].fix and "0 to 8" in problems[1].fix


def test_animate_on_a_parameter_that_cannot_animate():
    problems = check_effects([{"id": "t", "effect": "tint", "animate": [
        {"property": "black", "from": 0, "to": 1, "duration": 10}]}], FPS, "clip", 50)
    assert problems and "amount" in problems[0].fix


def test_two_effects_with_one_kdenlive_id_and_duplicate_ids():
    codes = [p.code for p in check_effects([{"id": "c", "effect": "crop", "params": {"left": 10}},
                                            {"id": "c", "effect": "mask", "params": {"x": 0, "y": 0, "w": 9, "h": 9}}],
                                           FPS, "clip")]
    assert codes == ["duplicate_id", "duplicate_effect_id"]


def test_circle_mask_needs_its_own_fields():
    problems = check_effects([{"id": "m", "effect": "mask", "params": {"shape": "circle", "w": 4}}], FPS, "clip")
    assert {p.code for p in problems} == {"missing_field", "unknown_param"}
    problems = check_effects([{"id": "m", "effect": "mask", "params": {"shape": "ellipse", "cx": 1, "cy": 1, "r": 4,
                                                                       "rotation": 10}}], FPS, "clip")
    assert sorted((p.code, p.where.rsplit(".", 1)[1]) for p in problems) == [
        ("missing_field", "rx"), ("missing_field", "ry"), ("unknown_param", "r")]


def test_rect_mask_and_circle_mask_are_different_kdenlive_effects():
    assert check_effects([{"id": "c", "effect": "crop", "params": {"left": 10}},
                          {"id": "o", "effect": "mask", "params": {"shape": "circle", "cx": 9, "cy": 9, "r": 4}}],
                         FPS, "clip") == []


def test_validate_reports_effect_problems_in_the_spec():
    problems = validate(clip_spec([{"id": "x", "effect": "glow"}]), FPS)
    assert [p.code for p in problems] == ["unknown_effect"]


# -- compile -------------------------------------------------------------------------------------

def test_parameter_units_compile_to_mlt_values():
    assert compiled({"id": "s", "effect": "saturation", "params": {"amount": 2}})[0]["properties"] == {"Saturation": "0.25"}
    mlt, _ = compiled({"id": "c", "effect": "crop", "params": {"left": 10, "top": 5, "bottom": 5}})
    assert mlt["properties"]["rect"] == "10 5 150 80" and mlt["properties"]["color"] == "#00000000"
    mlt, _ = compiled({"id": "m", "effect": "mask", "params": {"shape": "circle", "cx": 40, "cy": 45, "r": 18,
                                                                "feather": 9}})
    assert mlt["service"] == mlt["kdenlive"] == "frei0r.alpha0ps_alphaspot"
    assert mlt["properties"] == {"Shape": "0.38", "Position X": "0.25", "Position Y": "0.5", "Size X": "0.1125",
                                 "Size Y": "0.2", "Tilt": "0.5", "Transition width": "0.5", "Min": "0", "Max": "1",
                                 "Operation": "0.5"}
    mlt, _ = compiled({"id": "m", "effect": "mask", "params": {"shape": "ellipse", "cx": 80, "cy": 45, "rx": 40,
                                                                "ry": 10, "rotation": 90}})
    assert mlt["properties"]["Tilt"] == "0.75" and mlt["properties"]["Size Y"] == str(10 / 90)[:len(mlt["properties"]["Size Y"])]
    mlt, _ = compiled({"id": "f", "effect": "fade_out", "params": {"duration": "0.4s", "to": "transparent"}})
    assert mlt == {"service": "brightness", "kdenlive": "fade_to_black", "properties": {"alpha": "39=1;49=0"}}


def test_native_ease_on_a_parameter_and_a_box():
    mlt, notes = compiled({"id": "b", "effect": "blur", "params": {"radius": 8}, "animate": [
        {"property": "radius", "from": 8, "to": 0, "duration": 12, "ease": "power2.out"}]})
    assert mlt["properties"]["av.sigma"] == "0h=8;12=0" and notes == []
    mlt, notes = compiled({"id": "m", "effect": "mask", "params": {"x": 40, "y": 20, "w": 80, "h": 50}, "animate": [
        {"property": "w", "from": 0, "to": 80, "duration": 10, "ease": "power3.out"},
        {"property": "x", "from": 80, "to": 40, "duration": 10, "ease": "power3.out"}]})
    assert mlt["properties"]["rect"].startswith("0") and ";10=40 20 80 50" in mlt["properties"]["rect"] and notes == []


def test_box_with_mixed_eases_is_baked_with_a_note():
    mlt, notes = compiled({"id": "m", "effect": "mask", "params": {"x": 40, "y": 20, "w": 80, "h": 50}, "animate": [
        {"property": "w", "from": 0, "to": 80, "duration": 10, "ease": "power3.out"},
        {"property": "x", "from": 80, "to": 40, "duration": 10, "ease": "sine.in"}]})
    assert [n.code for n in notes] == ["baked"] and mlt["properties"]["rect"].count(";") == 10


def test_disabled_effect_keeps_its_place():
    mlt, _ = compiled({"id": "b", "effect": "blur", "enabled": False})
    assert mlt["properties"]["disable"] == "1"


# -- planner and backends ------------------------------------------------------------------------

BLUR = {"id": "soft", "effect": "blur", "params": {"radius": 3}}
GREY = {"id": "grey", "effect": "saturation", "params": {"amount": 0}}


def test_describe_round_trip_and_operations():
    b = MemoryBackend(fps=FPS)
    assert apply_edit(b, clip_spec([BLUR, GREY]), FPS).ok
    assert apply_edit(b, describe(b), FPS, dry_run=True).operations == []
    changed = clip_spec([GREY, dict(BLUR, params={"radius": 5}), {"id": "in", "effect": "fade_in"}])
    ops = apply_edit(b, changed, FPS).operations
    assert [o.kind for o in ops] == ["move_effect", "set_effect", "add_effect"]
    assert [e["id"] for e in describe(b)["clips"][0]["effects"]] == ["grey", "soft", "in"]
    ops = apply_edit(b, clip_spec([]), FPS).operations
    assert [o.kind for o in ops] == ["remove_effect"] * 3 and "effects" not in describe(b)["clips"][0]


def test_hand_made_effect_is_listed_and_never_touched():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, clip_spec([BLUR]), FPS)
    b.begin("hand")
    b.add_manual_effect("a", "kdenlive:fx1", "frei0r.glow")
    b.commit()
    ops = apply_edit(b, clip_spec([]), FPS).operations
    assert [o.kind for o in ops] == ["remove_effect"]
    [left] = describe(b)["clips"][0]["effects"]
    assert left["managed"] is False and left["effect"] == "frei0r.glow"
    assert apply_edit(b, describe(b), FPS, dry_run=True).operations == []


def kdenlive(tmp_path):
    client = FakeClient(project_path=tmp_path / "film.kdenlive")
    return client, KdenliveBackend(client)


def test_kdenlive_backend_matches_memory_and_keeps_order(tmp_path):
    client, backend = kdenlive(tmp_path)
    assert apply_edit(backend, clip_spec([BLUR, GREY]), FPS).ok
    kid = next(iter(client.clips))
    assert list(client.effects[kid]) == ["avfilter.gblur", "frei0r.saturat0r"]
    assert client.effects[kid]["frei0r.saturat0r"] == {"Saturation": "0"}
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, clip_spec([BLUR, GREY]), FPS)
    assert describe(KdenliveBackend(client))["clips"][0]["effects"] == describe(memory)["clips"][0]["effects"]
    assert apply_edit(KdenliveBackend(client), clip_spec([GREY, dict(BLUR, params={"radius": 5})]), FPS).ok
    assert list(client.effects[kid]) == ["frei0r.saturat0r", "avfilter.gblur"]
    assert client.effects[kid]["avfilter.gblur"]["av.sigma"] == "5"
    assert apply_edit(KdenliveBackend(client), describe(KdenliveBackend(client)), FPS, dry_run=True).operations == []


def test_kdenlive_param_change_uses_set_effect_param(tmp_path):
    client, backend = kdenlive(tmp_path)
    apply_edit(backend, clip_spec([BLUR, GREY]), FPS)
    client.calls.clear() if hasattr(client, "calls") else None
    backend = KdenliveBackend(client)
    apply_edit(backend, clip_spec([dict(BLUR, params={"radius": 7}), GREY]), FPS)
    assert [(c[0], c[1][2]) for c in backend.calls] == [("set_effect_param", "av.sigma"),
                                                        ("set_effect_param", "av.sigmaV")]


def test_kdenlive_hand_made_effect_is_unmanaged_and_kept(tmp_path):
    client, backend = kdenlive(tmp_path)
    apply_edit(backend, clip_spec([BLUR]), FPS)
    kid = next(iter(client.clips))
    client.effects[kid]["frei0r.glow"] = {}
    fx = describe(KdenliveBackend(client))["clips"][0]["effects"]
    assert [(e["effect"], e["managed"]) for e in fx] == [("frei0r.glow", False), ("blur", True)]
    assert apply_edit(KdenliveBackend(client), clip_spec([]), FPS).ok
    assert list(client.effects[kid]) == ["frei0r.glow"]


def test_kdenlive_refuses_a_second_effect_with_a_hand_made_id(tmp_path):
    client, backend = kdenlive(tmp_path)
    apply_edit(backend, clip_spec([]), FPS)
    kid = next(iter(client.clips))
    client.effects[kid] = {"avfilter.gblur": {}}
    result = apply_edit(KdenliveBackend(client), clip_spec([BLUR]), FPS)
    assert not result.ok and "cannot be told apart" in result.problems[0].message


# -- pixels through melt ---------------------------------------------------------------------------

needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def render(tmp_path, effects, frames, length=25, alpha=None):
    """Attach the compiled effects to a picture (left half red, right half grey 128); RGBA frames.

    ``alpha`` (an 90x160 array) gives the picture its own alpha channel."""
    img = np.zeros((SIZE[1], SIZE[0], 4), np.uint8)
    img[:, :80] = (255, 0, 0, 255)
    img[:, 80:] = (128, 128, 128, 255)
    if alpha is not None:
        img[:, :, 3] = alpha
    Image.fromarray(img, "RGBA").save(tmp_path / "src.png")
    (tmp_path / "p.profile").write_text(
        "width=160\nheight=90\nframe_rate_num=25\nframe_rate_den=1\nprogressive=1\nsample_aspect_num=1\n"
        "sample_aspect_den=1\ndisplay_aspect_num=16\ndisplay_aspect_den=9\ncolorspace=709\n")
    entries, _ = canonical_effects(effects, FPS, length, SIZE)
    args = []
    for e in entries:
        args += ["-attach", e["mlt"]["service"]] + [f"{k}={v}" for k, v in e["mlt"]["properties"].items()]
    melt = _melt(None)
    env = dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"])
    subprocess.run([str(melt), "-profile", str(tmp_path / "p.profile"), str(tmp_path / "src.png"),
                    f"out={length - 1}", *args, "-consumer", f"avformat:{tmp_path / 'f_%03d.png'}", "vcodec=png",
                    "pix_fmt=rgba", "mlt_image_format=rgba"], env=env, capture_output=True, timeout=120, check=True)
    return {f: np.asarray(Image.open(tmp_path / f"f_{f + 1:03d}.png").convert("RGBA")).astype(int) for f in frames}


def near(pixel, want, tol=6):
    return all(abs(int(a) - b) <= tol for a, b in zip(pixel, want))


@needs_melt
def test_melt_blur_brightness_saturation_tint(tmp_path):
    (tmp_path / "b").mkdir()
    f = render(tmp_path / "b", [dict(BLUR, params={"radius": 4})], [0])[0]
    assert 140 < f[45, 78][0] < 250 and f[45, 78][1] > 20  # the edge is mixed
    (tmp_path / "l").mkdir()
    assert near(render(tmp_path / "l", [{"id": "l", "effect": "brightness", "params": {"level": 0.5}}], [0])[0][45, 20],
                (128, 0, 0, 255), 8)
    (tmp_path / "s").mkdir()
    grey = render(tmp_path / "s", [GREY], [0])[0][45, 20]
    assert abs(grey[0] - grey[1]) < 6 and abs(grey[1] - grey[2]) < 6
    (tmp_path / "t").mkdir()
    tint = render(tmp_path / "t", [{"id": "t", "effect": "tint", "params": {"black": "#000000", "white": "#ff8000",
                                                                           "amount": 1}}], [0])[0][45, 140]
    assert tint[0] > tint[1] > tint[2]


@needs_melt
def test_melt_animated_blur_and_fade(tmp_path):
    f = render(tmp_path, [{"id": "b", "effect": "blur", "params": {"radius": 0}, "animate": [
        {"property": "radius", "from": 0, "to": 8, "duration": 24}]},
                          {"id": "in", "effect": "fade_in", "params": {"duration": 24}}], [0, 12, 24])
    assert near(f[0][45, 20], (0, 0, 0, 255))
    assert near(f[12][45, 20], (128, 0, 0, 255), 12)
    assert near(f[24][45, 20], (255, 0, 0, 255)) and f[24][45, 79][1] > 20  # sharp at 0, blurred at 24


@needs_melt
def test_melt_crop_and_masks(tmp_path):
    (tmp_path / "c").mkdir()
    f = render(tmp_path / "c", [{"id": "c", "effect": "crop", "params": {"left": 20}}], [0])[0]
    assert f[45, 10][3] == 0 and f[45, 30][3] == 255
    (tmp_path / "r").mkdir()
    f = render(tmp_path / "r", [{"id": "m", "effect": "mask", "params": {"x": 40, "y": 20, "w": 80, "h": 50,
                                                                         "radius": 25}}], [0])[0]
    assert f[45, 30][3] == 0 and f[45, 60][3] == 255 and f[21, 41][3] == 0  # rounded corner is cut
    (tmp_path / "o").mkdir()  # off centre: a quarter of the frame
    f = render(tmp_path / "o", [{"id": "m", "effect": "mask", "params": {"shape": "circle", "cx": 40, "cy": 22,
                                                                         "r": 15}}], [0])[0]
    a = f[:, :, 3]
    ys, xs = np.nonzero(a > 127)
    assert abs(xs.mean() - 40) < 0.6 and abs(ys.mean() - 22) < 0.6
    assert xs.max() - xs.min() in (29, 30, 31) and ys.max() - ys.min() in (29, 30, 31)
    assert abs(len(xs) - np.pi * 15 ** 2) < 30 and a[22, 80] == 0 and a[45, 80] == 0
    (tmp_path / "e").mkdir()  # an ellipse turned 90 degrees clockwise: tall, not wide
    f = render(tmp_path / "e", [{"id": "m", "effect": "mask", "params": {
        "shape": "ellipse", "cx": 120, "cy": 60, "rx": 25, "ry": 8, "rotation": 90}}], [0])[0]
    ys, xs = np.nonzero(f[:, :, 3] > 127)
    assert abs(xs.mean() - 120) < 0.6 and abs(ys.mean() - 60) < 0.6
    assert 14 <= xs.max() - xs.min() <= 17 and 48 <= ys.max() - ys.min() <= 51
    (tmp_path / "d").mkdir()  # rotation 45 is clockwise on screen: down right is inside, up right is not
    a = render(tmp_path / "d", [{"id": "m", "effect": "mask", "params": {
        "shape": "ellipse", "cx": 80, "cy": 45, "rx": 30, "ry": 4, "rotation": 45}}], [0])[0][:, :, 3]
    assert a[60, 95] == 255 and a[30, 95] == 0
    (tmp_path / "s").mkdir()  # feather: a ramp inside the edge, opaque again at r - feather
    a = render(tmp_path / "s", [{"id": "m", "effect": "mask", "params": {
        "shape": "circle", "cx": 80, "cy": 45, "r": 30, "feather": 10}}], [0])[0][:, :, 3]
    assert a[45, 80 + 31] == 0 and 0 < a[45, 80 + 25] < 255 and a[45, 80 + 19] == 255
    (tmp_path / "k").mkdir()  # the clip's own alpha stays: the mask takes the smaller of the two
    own = np.full((90, 160), 255, np.uint8)
    own[:, 70:90] = 0
    a = render(tmp_path / "k", [{"id": "m", "effect": "mask", "params": {"shape": "circle", "cx": 80, "cy": 45,
                                                                         "r": 30}}], [0], alpha=own)[0][:, :, 3]
    assert a[45, 80] == 0 and a[45, 60] == 255 and a[45, 5] == 0
    (tmp_path / "i").mkdir()  # an animated iris from a point: radius 0 to 200 over 20 frames
    f = render(tmp_path / "i", [{"id": "m", "effect": "mask", "params": {"shape": "circle", "cx": 30, "cy": 70,
                                                                         "r": 0},
                                 "animate": [{"property": "r", "from": 0, "to": 200, "duration": 20,
                                              "ease": "none"}]}], [0, 10, 20])
    assert f[0][:, :, 3].sum() <= 255 and f[10][70, 30][3] == 255 and f[10][70, 135][3] == 0  # r 0: one pixel
    assert f[20][0, 159][3] == 255
    (tmp_path / "a").mkdir()
    f = render(tmp_path / "a", [{"id": "m", "effect": "mask", "params": {"x": 0, "y": 0, "w": 160, "h": 90},
                                 "animate": [{"property": "w", "from": 0, "to": 160, "duration": 20, "ease": "none"}]}], [10])[10]
    assert f[45, 70][3] == 255 and f[45, 90][3] == 0  # half the width at the middle


def test_shader_effect_uses_the_descriptor_names_and_splits_colours(tmp_path):
    from mcp_kdenlive.shaders import convert_shadertoy
    code = "void mainImage(out vec4 o, in vec2 f) { o = vec4(glow * ink, 1.0); }"
    shader = convert_shadertoy(code, "glowy", params=[
        {"name": "glow", "type": "float", "min": 0, "max": 2, "default": 1},
        {"name": "ink", "type": "color", "default": [255, 255, 255]}])
    assert shader.ok
    hook, _ = shader.write(tmp_path)
    effect = {"id": "g", "effect": "placebo.shader", "shader": str(hook), "params": {"glow": 1.5, "ink": "#ff0000"},
              "animate": [{"property": "glow", "from": 0, "to": 1.5, "duration": 10}]}
    assert check_effects([effect], FPS, "clip", 50) == []
    props = compiled(effect)[0]["properties"]
    assert props["shader_param.ink_r"] == "255" and props["shader_param.ink_g"] == "0"
    assert props["shader_param.glow"].endswith("10=1.5") and props["shader_path"].endswith("glowy.hook")
    [p] = check_effects([dict(effect, params={"glo": 1}, animate=[])], FPS, "clip", 50)
    assert p.code == "unknown_param" and "glow, ink" in p.fix


def test_blur_direction_sets_both_sigmas_for_kdenlive():
    props = compiled({"id": "b", "effect": "blur", "params": {"radius": 5}})[0]["properties"]
    assert props == {"av.sigma": "5", "av.sigmaV": "5", "av.planes": "15"}
    props = compiled({"id": "b", "effect": "blur", "params": {"radius": 5, "direction": "horizontal"}})[0]["properties"]
    assert (props["av.sigma"], props["av.sigmaV"]) == ("5", "0")


@needs_melt
def test_melt_horizontal_blur_leaves_rows_sharp(tmp_path):
    f = render(tmp_path, [{"id": "b", "effect": "blur", "params": {"radius": 6, "direction": "horizontal"}}], [0])[0]
    assert 20 < f[45, 79][1] < 120  # the red and grey edge (vertical) is smeared across
    assert near(f[2, 20], (255, 0, 0, 255)) and near(f[87, 20], (255, 0, 0, 255))  # top and bottom rows stay
