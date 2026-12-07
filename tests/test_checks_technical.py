"""Tests for mcp_kdenlive.checks.technical with short ffmpeg lavfi videos.

Needs ffmpeg and ffprobe on PATH (skipped otherwise). Videos are 160x90, 25 fps, 3 s and are
written to CHECKS_TMP
(default: a folder in the test run's own temp folder, so two runs at once never share it).
"""

import os
import shutil
import subprocess
import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.checks.technical import (check_against_spec, check_render, detect, find_gaps,  # noqa: E402
                                           probe)

TMP = Path(os.environ.get("CHECKS_TMP", r"F:\kdenlive-work\tmp\checks"))
FPS = 25
SRC = "testsrc2=s=160x90:r=25:d=1"
H264 = ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "10", "-preset", "veryfast"]
AAC = ["-c:a", "aac", "-ar", "48000", "-ac", "2"]

ffmpeg_missing = shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None
needs_ffmpeg = pytest.mark.skipif(ffmpeg_missing, reason="ffmpeg/ffprobe not on PATH")

RECIPES = {
    # 75 moving frames with a tone
    "bars.mp4": ["-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=3", "-f", "lavfi", "-i", "sine=f=440:d=3",
                 *H264, *AAC, "-shortest"],
    # frames 25-49 black
    "black.mp4": ["-filter_complex", f"{SRC}[a];color=black:s=160x90:r=25:d=1[b];{SRC}[c];"
                  "[a][b][c]concat=n=3:v=1:a=0", *H264],
    # frame 24 repeated over frames 25-49
    "frozen.mp4": ["-filter_complex", f"{SRC},tpad=stop_mode=clone:stop_duration=1[a];"
                   "testsrc2=s=160x90:r=25:d=1,hue=h=90[b];[a][b]concat=n=2:v=1:a=0", *H264],
    # audio silent from 1.0 s to 2.0 s
    "silent.mp4": ["-f", "lavfi", "-i", "testsrc2=s=160x90:r=25:d=3", "-filter_complex",
                   "sine=f=440:d=1[a];anullsrc=r=48000:cl=stereo,atrim=0:1[b];sine=f=440:d=1[c];"
                   "[a]aformat=sample_rates=48000:channel_layouts=stereo[a2];"
                   "[c]aformat=sample_rates=48000:channel_layouts=stereo[c2];[a2][b][c2]concat=n=3:v=0:a=1[out]",
                   "-map", "0:v", "-map", "[out]", *H264, *AAC],
    # half-transparent red, PNG in QuickTime keeps rgba
    "alpha.mov": ["-f", "lavfi", "-i", "color=c=red@0.5:s=160x90:r=25:d=1,format=rgba", "-c:v", "png"],
}


@pytest.fixture(scope="module")
def media():
    if ffmpeg_missing:
        pytest.skip("ffmpeg/ffprobe not on PATH")
    TMP.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, args in RECIPES.items():
        path = TMP / name
        if not path.exists():
            proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-v", "error", "-y", *args, str(path)],
                                  capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
            assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")
        out[name] = path
    return out


# -- probe and detect ------------------------------------------------------------------------

@needs_ffmpeg
def test_probe_counts_frames_and_reads_streams(media):
    info = probe(media["bars.mp4"])
    assert (info["width"], info["height"], info["fps"], info["frames"]) == (160, 90, Fraction(25), 75)
    assert info["pix_fmt"] == "yuv420p" and info["alpha"] is False
    assert info["audio"] == [{"index": 1, "codec": "aac", "sample_rate": 48000, "channels": 2}]
    assert info["duration"] == pytest.approx(3.0, abs=0.05)


@needs_ffmpeg
def test_probe_alpha(media):
    info = probe(media["alpha.mov"])
    assert info["alpha"] is True and info["pix_fmt"] == "rgba" and info["frames"] == 25 and info["audio"] == []


@needs_ffmpeg
def test_detect_black_frozen_silence(media):
    assert detect(media["bars.mp4"]) == {"black": [], "frozen": [], "silence": [], "silence_s": []}
    assert detect(media["black.mp4"])["black"] == [(25, 49)]
    frozen = detect(media["frozen.mp4"])["frozen"]
    assert len(frozen) == 1 and abs(frozen[0][0] - 25) <= 1 and frozen[0][1] == 49
    found = detect(media["silent.mp4"])
    assert len(found["silence"]) == 1
    a, b = found["silence_s"][0]
    assert a == pytest.approx(1.0, abs=0.05) and b == pytest.approx(2.0, abs=0.05)


# -- check_render ------------------------------------------------------------------------------

@needs_ffmpeg
def test_check_render_passes(media):
    expect = {"width": 160, "height": 90, "fps": 25, "frames": 75, "alpha": False, "audio": True,
              "max_black_run": 0, "max_frozen_run": 1, "max_silence": 0.5}
    assert check_render(media["bars.mp4"], expect) == []
    assert check_render(media["alpha.mov"], {"alpha": True, "audio": False, "fps": "25/1"}) == []


@needs_ffmpeg
def test_check_render_names_measured_and_expected(media):
    problems = check_render(media["bars.mp4"], {"width": 1920, "fps": "30000/1001", "frames": 76, "alpha": True,
                                                "audio": False})
    by_code = {p.code: p for p in problems}
    assert set(by_code) == {"wrong_width", "wrong_fps", "wrong_frames", "wrong_alpha", "wrong_audio"}
    assert by_code["wrong_width"].message == "width is 160, expected 1920"
    assert by_code["wrong_fps"].message == "fps is 25, expected 30000/1001"
    assert by_code["wrong_frames"].message == "frames is 75, expected 76" and "1 frames shorter" in by_code["wrong_frames"].fix
    assert all(p.fix for p in problems)


@needs_ffmpeg
def test_check_render_runs(media):
    [p] = check_render(media["black.mp4"], {"max_black_run": 10})
    assert p.code == "black_run" and p.message == "black for 25 frames (frames 25-49), limit 10"
    assert check_render(media["black.mp4"], {"max_black_run": 25}) == []
    [p] = check_render(media["frozen.mp4"], {"max_frozen_run": 5})
    assert p.code == "frozen_run" and "frames" in p.message and p.fix
    [p] = check_render(media["silent.mp4"], {"max_silence": 0.5})
    assert p.code == "silence" and "limit 0.5s" in p.message and p.fix


def test_check_render_bad_input(tmp_path):
    assert check_render(tmp_path / "none.mp4", {})[0].code == "no_file"
    p = check_render(tmp_path / "none.mp4", {"fsp": 25})[0]
    assert p.code == "unknown_field" and "fps" in p.fix


# -- spec ------------------------------------------------------------------------------------

def spec_with(*clips, tracks=None):
    return {"tracks": tracks or [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"},
                                 {"id": "A1", "kind": "audio"}],
            "clips": list(clips), "markers": []}


def clip(cid, start, duration, track="V1", **kw):
    return {"id": cid, "source": "C:/m/x.mp4", "track": track, "start": start, "duration": duration, **kw}


def test_find_gaps():
    spec = spec_with(clip("a", 0, 25), clip("b", 50, 25), clip("t", 10, 30, track="V2"), clip("m", 0, 90, track="A1"))
    gaps = find_gaps(spec, FPS)
    assert gaps == {"end": 90, "tracks": {"V1": [(25, 49), (75, 89)], "V2": [(0, 9), (40, 89)], "A1": []},
                    "no_video": [(40, 49), (75, 89)]}
    assert find_gaps(spec_with(), FPS) == {"end": 0, "tracks": {"V1": [], "V2": [], "A1": []}, "no_video": []}


@needs_ffmpeg
def test_against_spec_matching_gap(media):
    spec = spec_with(clip("a", 0, 25), clip("b", 50, 25))
    assert check_against_spec(media["black.mp4"], spec, FPS) == []


@needs_ffmpeg
def test_against_spec_black_where_clip_is(media):
    spec = spec_with(clip("a", 0, 25), clip("mid", 25, 25), clip("b", 50, 25))
    [p] = check_against_spec(media["black.mp4"], spec, FPS)
    assert p.code == "unexpected_black" and "mid" in p.message and "frames 25-49" in p.message


@needs_ffmpeg
def test_against_spec_transparent_clip_may_be_black(media):
    hidden = clip("hidden", 25, 25, animate=[{"property": "opacity", "from": 0, "to": 0, "duration": 1}])
    spec = spec_with(clip("a", 0, 25), hidden, clip("b", 50, 25))
    assert check_against_spec(media["black.mp4"], spec, FPS) == []


@needs_ffmpeg
def test_against_spec_gap_not_black_and_wrong_length(media):
    spec = spec_with(clip("a", 0, 25), clip("b", 50, 30))
    problems = check_against_spec(media["bars.mp4"], spec, FPS)
    codes = [p.code for p in problems]
    assert codes == ["wrong_frames", "gap_not_black"]
    assert "frames 26-48" in problems[1].message and problems[1].fix
