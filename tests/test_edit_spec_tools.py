"""The MCP tools in mcp_kdenlive/tools/edit_spec.py, called directly with text arguments."""

from __future__ import annotations

import json
import math
import struct
import wave

import pytest

pytest.importorskip("mcp.server.fastmcp")

from mcp_kdenlive.tools import edit_spec  # noqa: E402

from fake_kdenlive import FakeClient  # noqa: E402
from test_kdenlive_backend import CONTEXT, worked_example  # noqa: E402


class FakeMCP:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def add(fn):
            self.tools[fn.__name__] = fn
            return fn
        return add


class FakeResolve:
    def __init__(self, client):
        self._dbus = client


class FakeHelpers:
    def __init__(self, client):
        self.resolve = FakeResolve(client)

    def get_resolve(self, ctx):
        return self.resolve

    def get_fps(self, ctx):
        return 25.0


@pytest.fixture()
def tools(tmp_path):
    client = FakeClient(project_path=tmp_path / "film.kdenlive")
    mcp = FakeMCP()
    edit_spec.register(mcp, FakeHelpers(client))
    mcp.client = client
    return mcp


def test_all_tools_are_registered_with_three_sentence_descriptions(tools):
    assert sorted(tools.tools) == ["analyze_audio", "apply_edit", "capabilities", "check_motion", "check_render",
                                   "contact_sheet", "convert_shader", "describe_timeline", "fit_text", "index_sources",
                                   "preflight", "preview_edit", "preview_frame", "review_edit", "validate_edit"]
    for fn in tools.tools.values():
        lines = [line.strip() for line in fn.__doc__.strip().splitlines()]
        assert len(lines) == 3 and lines[2].startswith("Example: "), fn.__name__


def test_index_sources_lists_shots_and_answers_wrong_input(tools, tmp_path):
    import subprocess

    from mcp_kdenlive.audio_analysis.decode import tool
    src = tmp_path / "two.mp4"
    subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=64x36:r=25:d=1",
                    "-f", "lavfi", "-i", "color=c=blue:s=64x36:r=25:d=1", "-filter_complex",
                    "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-pix_fmt", "yuv420p", str(src)],
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    text = tools.tools["index_sources"](None, json.dumps([src.as_posix()]))
    assert "2 shot(s): shot:0 at 0 (00:00:00:00), shot:1 at 25 (00:00:01:00)" in text and "sheet: " in text
    assert "[bad_json] paths_json" in tools.tools["index_sources"](None, "[nope")
    assert "[bad_type] paths_json" in tools.tools["index_sources"](None, '{"a": 1}')


def test_apply_describe_and_apply_again(tools):
    spec, ctx = json.dumps(worked_example()), json.dumps(CONTEXT)
    dry = tools.tools["apply_edit"](None, spec, True, ctx)
    assert dry.startswith("Dry run, nothing changed: would apply 10 operation(s)")
    assert tools.client.clips == {}
    done = tools.tools["apply_edit"](None, spec, False, ctx)
    assert done.startswith("Applied") and "identity: sidecar" in done
    text = tools.tools["describe_timeline"](None)
    assert text.startswith("3 track(s), 5 clip(s) (5 managed), 1 marker(s), 25.0 fps, 1920x1080.")
    snap = json.loads(text.split("\n\n", 1)[1])
    assert {c["id"] for c in snap["clips"]} == {"song", "shot1", "shot2", "shot3", "title"}
    before = len(tools.client.log)
    again = tools.tools["apply_edit"](None, json.dumps(snap), False, ctx)
    assert again.startswith("No changes: the timeline already matches the spec."), again
    assert len(tools.client.log) == before


def test_bad_json_is_a_problem_with_a_fix(tools):
    text = tools.tools["apply_edit"](None, "{nope", False, "")
    assert text.startswith("Not run: 1 problem in the input.") and "[bad_json] spec_json" in text and "Fix: " in text


def test_validate_and_check_motion(tools):
    spec = worked_example()
    assert tools.tools["validate_edit"](None, json.dumps(spec), json.dumps(CONTEXT)) == "Valid."
    spec["clips"][1]["track"] = "V9"
    text = tools.tools["validate_edit"](None, json.dumps(spec), json.dumps(CONTEXT))
    assert text.startswith("1 problem(s).") and "Fix: " in text
    ok = tools.tools["check_motion"](None, json.dumps(worked_example()),
                                     json.dumps([{"kind": "appearsBy", "clip": "title", "by": "1.5s"}]),
                                     json.dumps(CONTEXT))
    assert ok == "All 1 assertion(s) hold."
    bad = tools.tools["check_motion"](None, json.dumps(worked_example()),
                                      json.dumps([{"kind": "appearsBy", "clip": "title", "by": "0.5s"}]),
                                      json.dumps(CONTEXT))
    assert bad.startswith("1 problem(s) in 1 assertion(s).") and "Fix: " in bad


def test_fit_text_and_missing_font(tools):
    assert tools.tools["fit_text"](None, "Nova", "Arial", 400).startswith("size_px ")
    text = tools.tools["fit_text"](None, "Nova", "No Such Family 123", 400)
    assert "font_missing" in text and "Fix: " in text


def test_convert_shader(tools, tmp_path):
    src = "void mainImage(out vec4 c, in vec2 p) { c = vec4(p.x / iResolution.x, 0.0, 0.0, 1.0); }"
    text = tools.tools["convert_shader"](None, src, "ramp", str(tmp_path))
    assert text.startswith("Converted 'ramp':") and "hook: " in text
    broken = tools.tools["convert_shader"](None, "void main() {}", "bad")
    assert "problem(s)" in broken.splitlines()[0] and "Fix: " in broken


def _click_wav(path, bpm=120, seconds=20, rate=22050):
    frames = bytearray()
    period = 60.0 / bpm
    for i in range(int(seconds * rate)):
        t = i / rate
        phase = t % period
        v = math.sin(2 * math.pi * 60 * t) * math.exp(-phase * 30) if phase < 0.1 else 0.0
        frames += struct.pack("<h", int(v * 20000))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))


def test_analyze_audio_and_check_render(tools, tmp_path):
    wav = tmp_path / "click.wav"
    _click_wav(wav)
    text = tools.tools["analyze_audio"](None, str(wav), False)
    assert " bpm, " in text.splitlines()[0] and "context: " in text
    missing = tools.tools["check_render"](None, str(tmp_path / "none.mp4"), json.dumps({"fps": 25}))
    assert "problem(s) in the render" in missing.splitlines()[0] and "Fix: " in missing


def test_preview_frame_without_kdenlive(tools, tmp_path):
    from mcp_kdenlive.vector.render import _melt
    if not _melt(None).exists():
        pytest.skip("needs melt")
    spec = json.dumps({"tracks": [{"id": "V1", "kind": "video"}],
                       "clips": [{"id": "a", "source": "C:/not/here.mp4", "track": "V1", "start": 0, "duration": 50}]})
    out = tools.tools["preview_frame"](None, spec, 10, "", str(tmp_path))
    assert out.splitlines()[0].endswith("frame_00010.png") and "cards" in out and tools.client.clips == {}
    bad = tools.tools["preview_frame"](None, '{"tracks": [], "clips": [{"id": "x"}]}', 0, "", str(tmp_path))
    assert bad.startswith("No preview")
