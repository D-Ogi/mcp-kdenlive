"""Tests for mcp_kdenlive.shaders: Shadertoy code to placebo.shader hook and descriptor.

Text tests need nothing. Render tests need melt with the placebo.shader filter and Pillow
(MELT_BIN, default F:/CraftRoot/bin/melt.exe) and are skipped otherwise. Renders are small
(320x180, at most 5 frames) because the GPU is shared; output goes to SHADER_TMP
(default: a folder in the test run's own temp folder, so two runs at once never share it).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.shaders import (check_source, compile_check, convert_shadertoy, frame_animation, melt_args,  # noqa: E402
                                  param_properties, time_animation)

MELT = Path(os.environ.get("MELT_BIN", r"F:\CraftRoot\bin\melt.exe"))
TMP = Path(os.environ.get("SHADER_TMP", r"F:\kdenlive-work\tmp\shaders"))
W, H, FPS = 320, 180, 25

CONST = """
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    fragColor = vec4(0.5, 0.25, 0.75, 0.6);
}
"""

PARAMS_SRC = """
uniform float level;
void mainImage(out vec4 fragColor, in vec2 fragCoord) {
    vec2 uv = fragCoord / iResolution.xy;
    vec3 c = enabled ? tint : vec3(level);
    fragColor = vec4(c * (0.5 + 0.5 * sin(iTime)), 1.0);
}
"""
PARAMS = [{"name": "level", "type": "float", "min": 0, "max": 2, "default": 0.25, "label": "Level"},
          {"name": "tint", "type": "color", "default": [255, 128, 0]},
          {"name": "enabled", "type": "bool", "default": False, "label": "Use tint"}]


# -- text level ---------------------------------------------------------------------------

def test_hook_text_and_descriptor_field_by_field():
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS, description="Test wave.")
    assert effect.ok, effect.problems
    hook = effect.hook_text
    head, body = hook.split("//!HOOK MAIN\n", 1)
    assert head.startswith("//!PARAM iTime\n//!DESC Time in seconds (iTime)\n//!TYPE DYNAMIC float\n"
                           "//!MINIMUM 0.0\n//!MAXIMUM 1000000.0\n0.0\n")
    assert "//!PARAM level\n//!DESC Level\n//!TYPE DYNAMIC float\n//!MINIMUM 0.0\n//!MAXIMUM 2.0\n0.25\n" in head
    for ch, v in zip("rgb", (255, 128, 0)):
        assert f"//!PARAM tint_{ch}\n//!DESC Tint {ch.upper()}\n//!TYPE DYNAMIC float\n" \
               f"//!MINIMUM 0.0\n//!MAXIMUM 255.0\n{v}.0\n" in head
    assert "//!PARAM enabled\n//!DESC Use tint\n//!TYPE DYNAMIC float\n//!MINIMUM 0.0\n//!MAXIMUM 1.0\n0.0\n" in head
    assert "//!PARAM iFrame_f" not in head
    assert body.startswith("//!BIND HOOKED\n//!DESC Tinted Wave\n")
    assert "uniform float level" not in body
    assert "\n#line 1 7\n" in body and "\n#line 1 8\n" in body  # glslang reports source lines as string 7
    assert "vec3(HOOKED_size, 1.0).xy" in body
    assert "(enabled > 0.5) ? (vec3(tint_r, tint_g, tint_b) / 255.0) : vec3(level)" in body
    assert "vec2 fragCoord = vec2(HOOKED_pos.x, 1.0 - HOOKED_pos.y) * HOOKED_size;" in body
    assert "float a = HOOKED_texOff(vec2(0.0)).a;" in body
    assert body.rstrip().endswith("return vec4(clamp(fragColor.rgb, 0.0, 1.0) * a, a);\n}")

    d = effect.descriptor
    assert list(d) == ["matchName", "effectId", "displayName", "description", "author", "category", "status",
                       "shader", "params"]
    assert d["effectId"] == "gen.tinted_wave" and d["status"] == "implemented" and d["shader"] == hook
    assert d["displayName"] == "Tinted Wave" and d["description"] == "Test wave." and d["category"] == "Generate"
    assert d["params"] == [  # no iTime control: its default 0 would freeze time
        {"name": "level", "displayName": "Level", "type": "animated", "min": 0.0, "max": 2.0, "default": 0.25,
         "decimals": 3, "suffix": ""},
        {"name": "tint", "displayName": "Tint", "type": "color", "default": [255, 128, 0]},
        {"name": "enabled", "displayName": "Use tint", "type": "list", "default": "0", "paramlist": "0;1",
         "paramlistdisplay": "Off,On"},
    ]


def test_every_declared_param_is_in_hook_and_descriptor():
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS)
    hook_params = {line.split()[1] for line in effect.hook_text.splitlines() if line.startswith("//!PARAM ")}
    desc_params = {p["name"] for p in effect.descriptor["params"]}
    for p in PARAMS:
        assert p["name"] in desc_params
        names = [f"{p['name']}_{c}" for c in "rgb"] if p["type"] == "color" else [p["name"]]
        assert set(names) <= hook_params
    assert "iTime" in hook_params and "iTime" not in desc_params


def test_descriptor_matches_ae_format_keys():
    sample = Path(r"F:\kdenlive-work\kdenlive-fork\data\effects\placebo\ae_fill.json")
    if not sample.exists():
        pytest.skip("fork descriptors not available")
    ae = json.loads(sample.read_text(encoding="utf-8"))
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS)
    assert set(effect.descriptor) == set(ae)
    ae_color = next(p for p in ae["params"] if p["type"] == "color")
    ours_color = next(p for p in effect.descriptor["params"] if p["type"] == "color")
    assert set(ours_color) == set(ae_color)


def test_iframe_and_channel_mapping():
    src = """void mainImage(out vec4 fragColor, in vec2 fragCoord) {
        vec2 uv = fragCoord / iChannelResolution[0].xy;
        vec4 c = texture( iChannel0 , uv);
        fragColor = (iFrame % 2 == 0) ? c : 1.0 - c;
    }"""
    effect = convert_shadertoy(src, "blink")
    assert effect.ok and effect.uses_frame and not effect.uses_time
    assert "_st_channel0( uv)" in effect.hook_text
    assert "int(iFrame_f + 0.5) % 2" in effect.hook_text
    assert "vec3(HOOKED_size, 1.0).xy" in effect.hook_text
    assert "//!PARAM iFrame_f" in effect.hook_text


@pytest.mark.parametrize("name", ["iMouse", "iChannel1", "iChannel2", "iChannel3", "iSampleRate", "iChannelTime",
                                  "iTimeDelta", "iFrameRate"])
def test_unsupported_uniforms_are_problems_with_fix(name):
    src = f"void mainImage(out vec4 fragColor, in vec2 fragCoord) {{\n    float v = float({name}.x);\n" \
          "    fragColor = vec4(v);\n}"
    [p] = check_source(src)
    assert p.code == "unsupported_uniform" and p.where == "source line 2"
    assert p.fix.startswith("In the source, ") and name in p.fix


def test_non_repeatable_and_glsl_main_and_missing_main_image():
    [p] = check_source("void mainImage(out vec4 c, in vec2 f) { c = vec4(fract(iDate.w)); }")
    assert p.code == "non_repeatable" and "iTime" in p.fix
    codes = [p.code for p in check_source("void main() { gl_FragColor = vec4(gl_FragCoord.x); }")]
    assert codes == ["glsl_main", "gl_builtin", "gl_builtin"]
    [p] = check_source("vec4 f(vec2 x) { return vec4(1.0); }")
    assert p.code == "missing_main_image" and "fragColor" in p.fix
    assert check_source("")[0].code == "empty_source"


def test_comments_are_not_checked_and_other_channel_uses_are():
    src = """// iMouse is mentioned here only
    /* iChannel1 too */
    void mainImage(out vec4 fragColor, in vec2 fragCoord) {
        fragColor = texelFetch(iChannel0, ivec2(fragCoord), 0) + textureLod(iChannel0, vec2(0.5), 1.0);
    }"""
    problems = check_source(src)
    assert [p.code for p in problems] == ["unsupported_channel_use", "unsupported_channel_use"]
    assert "texelFetch(iChannel0, ...)" in problems[0].message and "textureLod" in problems[1].message
    assert all(p.fix and p.where == "source line 4" for p in problems)


@pytest.mark.parametrize("params, code", [
    ([{"name": "iTime", "type": "float"}], "bad_param"),
    ([{"name": "2x", "type": "float"}], "bad_param"),
    ([{"name": "k", "type": "vec2"}], "bad_param"),
    ([{"name": "k", "type": "float", "min": 1, "max": 0}], "bad_param"),
    ([{"name": "k", "type": "float", "min": 0, "max": 1, "default": 3}], "bad_param"),
    ([{"name": "k", "type": "color", "default": [300, 0, 0]}], "bad_param"),
    ([{"name": "k", "type": "color", "default": "#00ff0"}], "bad_param"),
    ([{"name": "k", "type": "color", "default": "green"}], "bad_param"),
    ([{"name": "k"}, {"name": "k"}], "bad_param"),
    ([{"name": "unused_knob", "type": "float"}], "unused_param"),
])
def test_param_problems(params, code):
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) { fragColor = vec4(k); }"
    effect = convert_shadertoy(src, "p", params)
    assert code in [p.code for p in effect.problems]
    assert all(p.fix for p in effect.problems)


def test_a_colour_default_may_be_hex_as_the_colour_values_are():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) { fragColor = vec4(tint, 1.0); }"
    for default in ("#00ff00", "#00FF0080", [0, 255, 0]):
        effect = convert_shadertoy(src, "hexdefault", [{"name": "tint", "type": "color", "default": default}])
        assert not effect.problems, effect.problems
        assert next(p for p in effect.descriptor["params"] if p["name"] == "tint")["default"] == [0, 255, 0]
        assert "//!PARAM tint_g" in effect.hook_text


def test_bad_name_and_alpha():
    effect = convert_shadertoy(CONST, "Bad Name", alpha="premul")
    assert {p.code for p in effect.problems} == {"bad_name", "bad_alpha"}


def test_alpha_mode_lines():
    assert "float a = 1.0;" in convert_shadertoy(CONST, "c", alpha="opaque").hook_text
    assert "float a = clamp(fragColor.a, 0.0, 1.0);" in convert_shadertoy(CONST, "c", alpha="shader").hook_text


def test_time_and_frame_animation_strings():
    assert time_animation(5, 25) == "0=0;5=0.2"
    assert time_animation(100, 29.97) == "0=0;100=3.33667"
    assert frame_animation(48) == "0=0;48=48"


def test_param_properties_and_melt_args(tmp_path):
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS)
    props = param_properties(effect, 10, 25, {"level": 0.5, "tint": [0, 64, 255], "enabled": True})
    assert props == {"shader_param.level": "0.5",
                     "shader_param.tint_r": "0", "shader_param.tint_g": "64", "shader_param.tint_b": "255",
                     "shader_param.enabled": "1"}
    assert param_properties(effect, 10, 25, {"level": "0=0;9=2"})["shader_param.level"] == "0=0;9=2"
    with pytest.raises(ValueError, match="unknown param"):
        param_properties(effect, 10, 25, {"nope": 1})
    inline = melt_args(effect, 10, 25)
    assert inline[:2] == ["-filter", "placebo.shader"] and inline[2].startswith("shader_text=base64:")
    hook, desc = effect.write(tmp_path)
    assert hook.read_text(encoding="utf-8") == effect.hook_text
    assert json.loads(desc.read_text(encoding="utf-8")) == effect.descriptor
    args = melt_args(effect, 10, 25, shader_path=hook)  # the file's text, never its path (melt_paths)
    assert args == inline and len(args) == 3  # time comes from the filter
    remap = melt_args(effect, time=time_animation(10, 50))
    assert remap[3:] == ["shader_param.iTime=0=0;10=0.2"]


def test_colour_values_constant_hex_and_keyframes():
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS)
    assert param_properties(effect, values={"tint": "#00ff80"}) == {
        "shader_param.tint_r": "0", "shader_param.tint_g": "255", "shader_param.tint_b": "128"}
    assert param_properties(effect, values={"tint": "#00ff80cc"})["shader_param.tint_b"] == "128"
    animated = param_properties(effect, values={"tint": [{"at": 50, "value": [0, 0, 255]},
                                                         {"at": 0, "value": "#ff0000"}]})
    assert animated == {"shader_param.tint_r": "0=255;50=0", "shader_param.tint_g": "0=0;50=0",
                        "shader_param.tint_b": "0=0;50=255"}
    for bad in ("red", [0, 300, 0]):
        with pytest.raises(ValueError):
            param_properties(effect, values={"tint": bad})


def test_colour_keyframe_times_take_seconds_and_timecode_with_fps():
    effect = convert_shadertoy(PARAMS_SRC, "tinted_wave", PARAMS)
    args = melt_args(effect, 50, 25, values={"tint": [{"at": 0, "value": "#ff0000"}, {"at": "1s", "value": [0, 0, 255]}]})
    assert args.problems == []
    assert "shader_param.tint_r=0=255;25=0" in args and "shader_param.tint_b=0=0;25=255" in args
    tc = param_properties(effect, fps=25, values={"tint": [{"at": "00:00:02:00", "value": "#000000"}]})
    assert tc["shader_param.tint_r"] == "50=0"
    no_fps = param_properties(effect, values={"tint": [{"at": "1s", "value": "#000000"}]})
    assert [p.code for p in no_fps.problems] == ["no_fps"] and "fps=" in no_fps.problems[0].fix
    bad = melt_args(effect, values={"tint": [{"at": 0, "value": "#000000"}, {"at": "soon", "value": "#ffffff"}]},
                    fps=25)
    assert [p.code for p in bad.problems] == ["bad_time"] and "shader_param.tint_r=0=0" in bad


def test_compile_check_without_melt():
    [p] = compile_check(convert_shadertoy(CONST, "c"), melt=r"F:\no\melt.exe")
    assert p.code == "melt_missing" and "MELT_BIN" in p.fix


# -- render level ---------------------------------------------------------------------------

def _melt_has_filter() -> bool:
    if not MELT.exists():
        return False
    env = dict(os.environ, PATH=str(MELT.parent) + os.pathsep + os.environ.get("PATH", ""))
    try:
        out = subprocess.run([str(MELT), "-query", "filters"], env=env, capture_output=True, timeout=60,
                             stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return b"placebo.shader" in out.stdout


render = pytest.mark.skipif(not _melt_has_filter(), reason="melt with placebo.shader not available")
WORST = {"error": 0}


def render_frames(case: str, producer: str, effects: list, frames: int = 1, values=None, time=None) -> list:
    """Render ``frames`` frames of ``producer`` with the effects applied in order; return RGBA images."""
    image = pytest.importorskip("PIL.Image")
    out = TMP / case
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    profile = out / "profile.txt"
    profile.write_text(f"description=test\nframe_rate_num={FPS}\nframe_rate_den=1\nwidth={W}\nheight={H}\n"
                       "progressive=1\nsample_aspect_num=1\nsample_aspect_den=1\ndisplay_aspect_num=16\n"
                       "display_aspect_den=9\ncolorspace=709\n", encoding="utf-8")
    cmd = [str(MELT), "-profile", str(profile), producer, f"out={frames - 1}"]
    for i, effect in enumerate(effects):
        effect.write(out / f"fx{i}")
        last = i == len(effects) - 1
        cmd += melt_args(effect, values=values if last else None, time=time if last else None)
    cmd += ["-consumer", f"avformat:{out / 'f%03d.png'}", "vcodec=png", "pix_fmt=rgba", "mlt_image_format=rgba"]
    env = dict(os.environ, PATH=str(MELT.parent) + os.pathsep + os.environ.get("PATH", ""))
    import time

    from mcp_kdenlive.melt_paths import log_run
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=180, stdin=subprocess.DEVNULL)
    (out / "melt.log").write_bytes(proc.stdout + proc.stderr)
    log_run(cmd, proc.returncode, proc.stdout + proc.stderr, time.perf_counter() - t0)  # kept past a rerun
    files = sorted(out.glob("f*.png"))
    assert len(files) == frames, f"melt wrote {len(files)} frames, see {out / 'melt.log'}"
    return [image.open(f).convert("RGBA") for f in files]


def assert_pixel(img, xy, expected, tol=2):
    got = img.getpixel(xy)
    err = max(abs(g - e) for g, e in zip(got, expected) if e is not None)
    WORST["error"] = max(WORST["error"], err)
    assert err <= tol, f"pixel {xy}: got {got}, expected {expected}"


def px(v: float) -> int:
    return round(v * 255)


WHITE, HALF_WHITE = "color:0xffffffff", "color:0xffffff80"


@render
@pytest.mark.parametrize("alpha, input_color, expected_a", [
    ("keep", WHITE, 255), ("keep", HALF_WHITE, 128),
    ("opaque", WHITE, 255), ("opaque", HALF_WHITE, 255),
    ("shader", WHITE, px(0.6)), ("shader", HALF_WHITE, px(0.6)),
])
def test_render_constant_colour_per_alpha_mode(alpha, input_color, expected_a):
    effect = convert_shadertoy(CONST, f"const_{alpha}", alpha=alpha)
    [img] = render_frames(f"const_{alpha}_{input_color[-2:]}", input_color, [effect])
    for xy in ((0, 0), (W // 2, H // 2), (W - 1, H - 1)):
        assert_pixel(img, xy, (px(0.5), px(0.25), px(0.75), expected_a))


@render
def test_render_uv_gradient_orientation():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    vec2 uv = fragCoord / iResolution.xy;\n    fragColor = vec4(uv, 0.0, 1.0);\n}"
    [img] = render_frames("uv_gradient", WHITE, [convert_shadertoy(src, "uv_gradient", alpha="opaque")])
    for x, y in ((0, 0), (W - 1, 0), (0, H - 1), (W - 1, H - 1), (W // 2, H // 4)):
        u = (x + 0.5) / W
        v = (H - y - 0.5) / H  # Shadertoy: y up, so the top row has v near 1
        assert_pixel(img, (x, y), (px(u), px(v), 0, 255))


@render
def test_render_time_follows_frames():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    fragColor = vec4(vec3(fract(iTime)), 1.0);\n}"
    imgs = render_frames("time", WHITE, [convert_shadertoy(src, "time_grey", alpha="opaque")], frames=5)
    for n, img in enumerate(imgs):
        g = px((n / FPS) % 1.0)
        assert_pixel(img, (W // 2, H // 2), (g, g, g, 255))


@render
def test_render_time_remap_half_speed():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    fragColor = vec4(vec3(fract(iTime)), 1.0);\n}"
    effect = convert_shadertoy(src, "time_half", alpha="opaque")
    imgs = render_frames("time_half", WHITE, [effect], frames=5, time=time_animation(4, FPS * 2))
    for n, img in enumerate(imgs):
        g = px((n / (2 * FPS)) % 1.0)
        assert_pixel(img, (W // 2, H // 2), (g, g, g, 255))


@render
def test_compile_check_maps_lines_to_the_source():
    src = "uniform float level;\nvoid mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    vec2 uv = fragCoord / iResolution.xy;\n    fragColor = vec4(uv, nope * level, 1.0);\n}\n"
    effect = convert_shadertoy(src, "bad", [{"name": "level"}])
    [p] = compile_check(effect, MELT)
    assert p.code == "glsl_error" and p.where == "source line 4" and "'nope'" in p.message
    assert p.fix.startswith("On source line 4, declare 'nope'")
    assert compile_check(convert_shadertoy(src.replace("nope", "iTime"), "good", [{"name": "level"}]), MELT) == []


@render
def test_render_frame_counter():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    fragColor = vec4(vec3(float(iFrame) / 8.0), 1.0);\n}"
    imgs = render_frames("frame", WHITE, [convert_shadertoy(src, "frame_grey", alpha="opaque")], frames=5)
    for n, img in enumerate(imgs):
        assert_pixel(img, (W // 2, H // 2), (px(n / 8), px(n / 8), px(n / 8), 255))


PASS = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
       "    fragColor = texture(iChannel0, fragCoord / iResolution.xy);\n}"
INVERT = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
         "    vec4 c = texture(iChannel0, fragCoord / iResolution.xy);\n    fragColor = vec4(1.0 - c.rgb, c.a);\n}"


@render
@pytest.mark.parametrize("input_color, rgba", [("color:0x336699ff", (0x33, 0x66, 0x99, 255)),
                                                ("color:0x33669980", (0x33, 0x66, 0x99, 128))])
def test_render_passthrough_and_invert(input_color, rgba):
    # MLT's colour producer path is itself lossy (0x336699 renders as about 49,103,150 with no
    # filter), so the reference is the same input rendered without any effect.
    [ref] = render_frames(f"reference_{rgba[3]}", input_color, [])
    r, g, b, a = ref.getpixel((W // 2, H // 2))
    assert max(abs(r - rgba[0]), abs(g - rgba[1]), abs(b - rgba[2])) <= 6 and abs(a - rgba[3]) <= 1
    [img] = render_frames(f"pass_{rgba[3]}", input_color, [convert_shadertoy(PASS, "passthrough")])
    assert_pixel(img, (W // 2, H // 2), (r, g, b, a))
    [img] = render_frames(f"invert_{rgba[3]}", input_color, [convert_shadertoy(INVERT, "invert")])
    assert_pixel(img, (W // 2, H // 2), (255 - r, 255 - g, 255 - b, a))


@render
def test_render_channel_sampling_orientation():
    grad = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
           "    fragColor = vec4(fragCoord / iResolution.xy, 0.0, 1.0);\n}"
    mirror = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
             "    vec2 uv = fragCoord / iResolution.xy;\n" \
             "    fragColor = texture(iChannel0, vec2(1.0 - uv.x, uv.y));\n}"
    [img] = render_frames("mirror", WHITE, [convert_shadertoy(grad, "grad", alpha="opaque"),
                                            convert_shadertoy(mirror, "mirror")])
    # Mirrored in x only: the top-left pixel shows the gradient's top-right value.
    assert_pixel(img, (0, 0), (px((W - 0.5) / W), px((H - 0.5) / H), 0, 255))
    assert_pixel(img, (W - 1, H - 1), (px(0.5 / W), px(0.5 / H), 0, 255))


@render
def test_render_params_through_values():
    src = "void mainImage(out vec4 fragColor, in vec2 fragCoord) {\n" \
          "    vec3 c = enabled ? tint : vec3(level);\n    fragColor = vec4(c, 1.0);\n}"
    params = [{"name": "level", "type": "float", "min": 0, "max": 1, "default": 0.2},
              {"name": "tint", "type": "color", "default": [255, 0, 0]},
              {"name": "enabled", "type": "bool", "default": False}]
    effect = convert_shadertoy(src, "level", params, alpha="opaque")
    [img] = render_frames("param_default", WHITE, [effect])
    assert_pixel(img, (W // 2, H // 2), (px(0.2), px(0.2), px(0.2), 255))
    [img] = render_frames("param_value", WHITE, [effect], values={"level": 0.7})
    assert_pixel(img, (W // 2, H // 2), (px(0.7), px(0.7), px(0.7), 255))
    imgs = render_frames("param_animated", WHITE, [effect], frames=5, values={"level": "0=0;4=1"})
    for n, img in enumerate(imgs):
        assert_pixel(img, (W // 2, H // 2), (px(n / 4), px(n / 4), px(n / 4), 255))
    [img] = render_frames("param_colour", WHITE, [effect], values={"enabled": True, "tint": [0, 128, 255]})
    assert_pixel(img, (W // 2, H // 2), (0, 128, 255, 255))


def test_zz_report_worst_pixel_error():
    print(f"worst render pixel error: {WORST['error']}/255")
