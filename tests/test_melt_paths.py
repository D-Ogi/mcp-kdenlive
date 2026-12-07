"""Files in a folder named "Zażółć gęślą" (a source clip, a title, a vector file, a shader hook,
subtitles and the output) draw through melt, and the toolset leaves nothing in the user's folders
(melt_paths)."""

from __future__ import annotations

import os
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.melt_paths import melt_output, run_folder, shader_text, work_dir
from mcp_kdenlive.vector.render import _melt

FPS = 25
SIZE = (320, 180)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")
# Each melt run of the Polish-folder test may take this long. The time depends on the load of the
# machine (a full suite, a build, a render), so it is a floor: MCP_KDENLIVE_TEST_TIMEOUT can raise it.
TIMEOUT_FLOOR = 600.0
TIMEOUT = max(TIMEOUT_FLOOR, float(os.environ.get("MCP_KDENLIVE_TEST_TIMEOUT") or 0))


@contextmanager
def step(name: str):
    """Fail with the step name, the seconds it took and the melt error (exit code and stderr)."""
    t0 = time.perf_counter()
    try:
        yield
    except Exception as exc:  # noqa: BLE001 - the failure text is the point
        pytest.fail(f"{name} failed after {time.perf_counter() - t0:.1f} s (timeout {TIMEOUT:g} s per melt run): "
                    f"{type(exc).__name__}: {exc}", pytrace=False)


def polish(tmp_path) -> Path:
    d = tmp_path.resolve() / "Zażółć gęślą"
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_work_folder_output_and_shader_text(tmp_path, monkeypatch):
    d = polish(tmp_path)
    monkeypatch.setenv("MCP_KDENLIVE_WORK_DIR", str(tmp_path / "work"))
    assert work_dir(d) == tmp_path / "work"  # a non-ASCII out_dir is not used for melt's files
    assert work_dir(tmp_path / "plain") == tmp_path / "plain"
    with run_folder() as run:
        assert run.parent == tmp_path / "work" and run.is_dir()
    assert not run.exists()
    with melt_output(d / "out" / "wynik.png") as target:
        assert target.isascii() and not target.startswith(str(d))
        Path(target).write_bytes(b"done")
    assert (d / "out" / "wynik.png").read_bytes() == b"done"
    assert list((tmp_path / "work").iterdir()) == []  # the run folder is gone
    hook = d / "a.hook"
    hook.write_text("//!HOOK MAIN\n", encoding="utf-8")
    assert shader_text(hook) == "base64:Ly8hSE9PSyBNQUlOCg=="


@needs_melt
def test_melt_draws_every_kind_of_file_from_a_polish_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_KDENLIVE_WORK_DIR", str(tmp_path / "work"))
    from mcp_kdenlive import vector as V
    from mcp_kdenlive.checks.technical import probe
    from mcp_kdenlive.preview import render_frames, render_video
    from mcp_kdenlive.shaders import convert_shadertoy
    from mcp_kdenlive.text import kinetic_text, pieces_title, split_layout
    d = polish(tmp_path)
    red = d / "czerwień.png"
    Image.new("RGB", SIZE, (255, 0, 0)).save(red)
    layout = split_layout("Hej", "Arial", 60, (0, 0, *SIZE), by="line")
    title = d / "tytuł.kdenlivetitle"
    title.write_text(pieces_title(layout.pieces, "Arial", 60, SIZE, 10), encoding="utf-8")
    vec = V.write(V.underline(200, x=60, y=90, size=SIZE, thickness=40, color="#00ff00", duration=2, ease="none",
                              hold=8), d / "podkreślenie.json")
    green = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) "
                              "{ fragColor = vec4(0.0, 0.0, 1.0, 1.0); }", "niebieski", alpha="opaque")
    hook, _ = green.write(d)
    kt = kinetic_text("raz dwa trzy cztery pięć", "Arial", 30, (0, 130, 320, 50), d, FPS, frame_size=SIZE,
                      start=0, exit=None, mode="ass")
    before = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")}
    spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [
        {"id": "pic", "source": str(red), "track": "V1", "start": 0, "duration": 10},
        {"id": "shader", "source": str(red), "track": "V1", "start": 10, "duration": 10,
         "effects": [{"id": "blue", "effect": "placebo.shader", "shader": str(hook)}]},
        {"id": "title", "source": str(title), "track": "V1", "start": 20, "duration": 10},
        {"id": "vector", "source": vec.path, "track": "V1", "start": 30, "duration": 10}]}
    with step("render_frames"):
        got = render_frames(spec, [5, 15, 25, 38], d / "klatki", FPS, frame_size=SIZE, subtitles=[kt.ass_path],
                            timeout=TIMEOUT)
    assert all(Path(p).parent == d / "klatki" for p in got.paths.values())
    f = {k: np.asarray(Image.open(p).convert("RGB")).astype(int) for k, p in got.paths.items()}
    took = f"(render_frames took {got.seconds:.1f} s)"
    assert f[5][40, 160][0] > 240 and f[5][40, 160][2] < 10, f"picture {took}"
    assert f[15][40, 160][2] > 240 and f[15][40, 160][0] < 10, f"shader hook {took}"
    assert (f[25][:120].sum(2) > 700).sum() > 300, f"title {took}"
    assert (f[38][:, :, 1] > 200).sum() > 2000, f"vector {took}"
    assert (f[5][130:].sum(2) > 600).sum() > 100, f"subtitles {took}"
    video = d / "wideo" / "podgląd.mp4"
    with step("render_video"):
        render_video(spec, video, FPS, frame_size=SIZE, scale=0.5, timeout=TIMEOUT)
    with step("ffprobe"):
        frames = probe(video)["frames"]
    assert frames == 40  # ffprobe on a Polish path
    with step("render_check"):
        check = V.render_check(vec.path, [5], timeout=TIMEOUT)
    assert not check.problems, [p.message for p in check.problems]  # exit code, seconds and melt output
    assert check.images[5][90, 160][1] > 200, "vector render check"
    made = {p.relative_to(tmp_path) for p in tmp_path.rglob("*")} - before
    outputs = {Path("Zażółć gęślą") / "klatki", Path("Zażółć gęślą") / "wideo", Path("work")}
    assert {m for m in made if not any(m == o or o in m.parents for o in outputs)} == set(), made
    assert not [p for p in (tmp_path / "work").rglob("*")], "the work folder is cleaned up"
    assert not list(tmp_path.rglob(".mcp_kdenlive_ascii"))


def test_a_melt_failure_or_timeout_keeps_exit_code_seconds_and_stderr():
    import sys
    from mcp_kdenlive.preview.render import _run
    py = Path(sys.executable)
    with pytest.raises(RuntimeError) as failed:
        _run(["-c", "import sys; sys.stderr.write('no such producer'); sys.exit(3)"], py, 60)
    assert "exit code 3" in str(failed.value) and "no such producer" in str(failed.value)
    assert " s)" in str(failed.value)
    with pytest.raises(RuntimeError) as slow:
        _run(["-c", "import sys, time; sys.stderr.write('frame 1'); sys.stderr.flush(); time.sleep(30)"], py, 1)
    text = str(slow.value)
    assert "timed out after" in text and "limit 1 s" in text and "no exit code" in text, text


def test_a_melt_run_is_logged_with_its_command_exit_code_stderr_and_mlt(tmp_path, monkeypatch):
    """E29 c: a result that is wrong only now and then needs the run that drew it."""
    import json
    import sys

    from mcp_kdenlive.preview.render import _run
    log = tmp_path / "melt-log.jsonl"
    monkeypatch.setenv("MCP_KDENLIVE_MELT_LOG", str(log))
    mlt = tmp_path / "preview.mlt"
    mlt.write_text("<mlt>NOVA</mlt>", encoding="utf-8")
    with pytest.raises(RuntimeError, match="exit code 3"):
        _run(["-c", "import sys; sys.stderr.write('NIGHT DRIVE'); sys.exit(3)", mlt.as_posix()],
             Path(sys.executable), 60)
    _run(["-c", "pass"], Path(sys.executable), 60)
    first, second = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert first["exit"] == 3 and first["stderr"] == "NIGHT DRIVE" and first["mlt"] == "<mlt>NOVA</mlt>"
    assert first["cmd"][0] == sys.executable and len(first["time"]) == 19 and first["seconds"] >= 0
    assert second["exit"] == 0 and "mlt" not in second
    monkeypatch.delenv("MCP_KDENLIVE_MELT_LOG")
    _run(["-c", "pass"], Path(sys.executable), 60)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 2  # no variable, no log


def test_parallel_melt_runs_write_whole_log_lines(tmp_path):
    """Test workers run melt at once; a long line (the MLT file) was cut by another worker's line."""
    import json
    import subprocess
    import sys
    log, mlt = tmp_path / "melt-log.jsonl", tmp_path / "big.mlt"
    mlt.write_text("<mlt>" + "NOVA " * 9000 + "</mlt>", encoding="utf-8")
    code = ("import sys; from mcp_kdenlive.melt_paths import log_run\n"
            "for i in range(40): log_run(['melt', sys.argv[1]], 0, 'NIGHT DRIVE ' * 150, 0.1)")
    env = dict(os.environ, MCP_KDENLIVE_MELT_LOG=str(log), PYTHONPATH=str(Path(__file__).resolve().parents[1]))
    procs = [subprocess.Popen([sys.executable, "-c", code, str(mlt)], env=env) for _ in range(6)]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 240 and all(json.loads(line)["mlt"].startswith("<mlt>NOVA") for line in lines)


@needs_melt
def test_every_preview_render_names_its_image_format(tmp_path, monkeypatch):
    """E33: without ``mlt_image_format`` the format a frame was rendered in depended on which of two
    melt threads came first (on a loaded machine a fade at half drew luma 24 in place of 14)."""
    import json

    from mcp_kdenlive.preview import render_frames, render_video
    from mcp_kdenlive.preview.render import IMAGE_FORMAT
    log = tmp_path / "melt-log.jsonl"
    monkeypatch.setenv("MCP_KDENLIVE_MELT_LOG", str(log))
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "c", "source": "color:#808080", "track": "V1", "start": 0, "duration": 5}]}
    render_frames(spec, [0, 3], tmp_path / "frames", FPS, frame_size=SIZE)
    render_video(spec, tmp_path / "v.mp4", FPS, frame_size=SIZE)
    runs = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    assert len(runs) == 3 and all(IMAGE_FORMAT in r["cmd"] and r["exit"] == 0 for r in runs), runs


def test_a_whole_render_with_a_shader_uses_one_render_thread(tmp_path):
    """E33: real_time=-2 crashed melt now and then on a spec with a placebo shader under load."""
    from types import SimpleNamespace

    from mcp_kdenlive.preview.render import _threads
    plain, shader = tmp_path / "plain.mlt", tmp_path / "shader.mlt"
    plain.write_text('<mlt><filter mlt_service="qtblend"/></mlt>', encoding="utf-8")
    shader.write_text('<mlt><filter><property name="mlt_service">placebo.shader</property></filter></mlt>',
                      encoding="utf-8")
    assert _threads(SimpleNamespace(path=str(plain))) == "real_time=-2"
    assert _threads(SimpleNamespace(path=str(shader))) == "real_time=-1"


def test_the_media_folders_of_the_tests_belong_to_this_run(tmp_path_factory):
    """E33: a fixed folder shared by every run let two suites at once overwrite each other's frames."""
    import conftest
    base = tmp_path_factory.getbasetemp()
    for name in conftest.RUN_FOLDERS:
        assert Path(os.environ[name]).is_relative_to(base), (name, os.environ[name], base)
