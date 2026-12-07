"""The source index (E19): streams, length, shots, the contact sheet, the cache, and "in": "shot:n"."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from mcp_kdenlive import sources
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, validate

FPS = 25
TRACKS = [{"id": "V1", "kind": "video"}]


def _make(out: Path, parts: list[str], rate: int = 25) -> str:
    from mcp_kdenlive.audio_analysis.decode import tool
    args = [tool("ffmpeg"), "-v", "error", "-y"]
    for p in parts:
        args += ["-f", "lavfi", "-i", p]
    args += ["-filter_complex", "".join(f"[{i}:v]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=1[v]",
             "-map", "[v]", "-r", str(rate), "-pix_fmt", "yuv420p", str(out)]
    subprocess.run(args, check=True, stdin=subprocess.DEVNULL, timeout=120)
    return out.as_posix()


@pytest.fixture(scope="module")
def four_shots(tmp_path_factory):
    """Red 1 s, green 1 s, grey 1 s, a grey 10 levels lighter 1 s (no cut: too small), a test picture 1 s:
    cuts at frames 25, 50 and 100."""
    return _make(tmp_path_factory.mktemp("media") / "shots.mp4",
                 ["color=c=#c03030:s=320x180:r=25:d=1", "color=c=#30c030:s=320x180:r=25:d=1",
                  "color=c=#808080:s=320x180:r=25:d=1", "color=c=#8a8a8a:s=320x180:r=25:d=1",
                  "testsrc2=s=320x180:r=25:d=1"])


def clip(src, **fields):
    return {"id": "a", "source": src, "track": "V1", "start": 0, "duration": 10, **fields}


def test_a_cut_is_a_big_change_against_the_frames_around_it():
    flat = [0.0] * 10 + [40.0] + [0.0] * 10
    assert sources.find_cuts(flat) == [10]
    pan = [0.0] + [30.0] * 20  # every frame changes as much: a pan, no cut
    assert sources.find_cuts(pan) == []
    assert sources.find_cuts([0.0] * 5 + [10.0] + [0.0] * 5) == []  # under CUT_LEVEL


def test_the_index_gives_streams_length_shots_and_a_sheet_in_the_cache(four_shots):
    ix = sources.index([four_shots], FPS)
    info = ix.files[four_shots]
    assert info.video["width"] == 320 and info.video["fps"] == "25/1" and info.frames == 125
    assert [s["start"] for s in info.shots] == [0, 25, 50, 100] and info.shots[-1]["end"] == 125
    assert Path(info.sheet).is_file() and Path(info.sheet).parent.parent == sources.cache_dir()
    assert not (Path(four_shots).parent / "sheets").exists()  # nothing is written beside the media
    text = sources.index_text(ix)
    assert "4 shot(s): shot:0 at 0 (00:00:00:00), shot:1 at 25" in text and "125 frames at 25 fps" in text


def test_the_index_is_read_from_its_cache_until_the_file_changes(tmp_path, monkeypatch):
    monkeypatch.setenv("MCP_KDENLIVE_SOURCE_CACHE", str(tmp_path / "cache"))
    src = _make(tmp_path / "two.mp4", ["color=c=red:s=64x36:r=25:d=1", "color=c=blue:s=64x36:r=25:d=1"])
    sources._CACHE.clear()
    assert [s["start"] for s in sources.index([src], FPS).files[src].shots] == [0, 25]
    calls = []
    real = subprocess.run
    monkeypatch.setattr(sources.subprocess, "run", lambda *a, **k: calls.append(a) or real(*a, **k))
    sources._CACHE.clear()  # a new session: only the files in the cache folder are left
    assert [s["start"] for s in sources.index([src], FPS, sheet=False).files[src].shots] == [0, 25]
    assert calls == []
    _make(tmp_path / "two.mp4", ["color=c=red:s=64x36:r=25:d=2", "color=c=blue:s=64x36:r=25:d=1"])
    assert [s["start"] for s in sources.index([src], FPS, sheet=False).files[src].shots] == [0, 50]


def test_a_missing_file_and_a_folder(tmp_path, four_shots):
    folder = tmp_path / "media"
    folder.mkdir()
    shutil.copy(four_shots, folder / "b.mp4")
    (folder / "notes.txt").write_text("not media", encoding="utf-8")
    ix = sources.index([str(folder), str(tmp_path / "gone.mp4")], FPS, sheet=False)
    assert list(ix.files) == [str(folder / "b.mp4"), str(tmp_path / "gone.mp4")]
    [p] = ix.problems
    assert p.code == "no_file" and p.fix


def test_a_path_that_is_not_ascii(tmp_path, four_shots):
    folder = tmp_path / "zdjęcia żółwia"
    folder.mkdir()
    src = shutil.copy(four_shots, folder / "ujęcie.mp4")
    info = sources.index([str(src)], FPS).files[str(src)]
    assert [s["start"] for s in info.shots] == [0, 25, 50, 100] and Path(info.sheet).is_file()


def test_in_shot_starts_the_clip_on_the_shot(four_shots):
    spec = {"tracks": TRACKS, "clips": [clip(four_shots, **{"in": "shot:2"})]}
    assert validate(spec, FPS) == []
    m = MemoryBackend(fps=FPS)
    assert apply_edit(m, spec, FPS).ok and describe(m)["clips"][0]["in"] == 50
    assert apply_edit(m, spec, FPS).operations == []
    m30 = MemoryBackend(fps=30)
    assert apply_edit(m30, spec, 30).ok and describe(m30)["clips"][0]["in"] == 60  # 2 s at 30 fps


def test_a_cut_between_project_frames_rounds_up(tmp_path):
    """A 30 fps source cut at its frame 31 (1.033 s): at 25 fps frame 25 (1.0 s) still shows the shot
    before, frame 26 (1.04 s) the new one."""
    src = _make(tmp_path / "thirty.mp4", ["color=c=red:s=64x36:r=30,trim=end_frame=31",
                                          "color=c=blue:s=64x36:r=30:d=1"], rate=30)
    assert [s["start"] for s in sources.shots(src)] == [0, 31]
    assert [s["start"] for s in sources.shots(src, 25)] == [0, 26]


@pytest.mark.parametrize("value, code", [("shot:4", "unknown_shot"), ("shot:x", "bad_shot"), ("shot:", "bad_shot"),
                                         ("shot:-1", "bad_shot")])
def test_a_wrong_shot_is_a_problem(four_shots, value, code):
    [p] = validate({"tracks": TRACKS, "clips": [clip(four_shots, **{"in": value})]}, FPS)
    assert p.code == code and p.where.endswith(".in") and p.fix
    if code == "unknown_shot":
        assert "shot:0 to shot:3" in p.fix


@pytest.mark.parametrize("source, code", [("color:#000000", "shot_needs_video"), ("C:/media/still.png", "shot_needs_video"),
                                          ("C:/media/song.wav", "shot_needs_video"),
                                          ("C:/no/such/file.mp4", "shot_unreadable")])
def test_shot_on_a_source_without_shots_is_a_problem(source, code):
    found = validate({"tracks": TRACKS, "clips": [clip(source, **{"in": "shot:1"})]}, FPS)
    [p] = [p for p in found if p.where.endswith(".in")]  # a sound file on V1 is also wrong_track_kind
    assert p.code == code and p.fix


def test_shot_inside_a_component(four_shots):
    component = {"id": "c", "variables": [{"id": "src", "type": "path"}], "tracks": ["v"],
                 "clips": [{"id": "a", "source": "${src}", "track": "v", "start": 0, "duration": 10, "in": "shot:1"}]}
    spec = {"tracks": TRACKS, "components": [component],
            "clips": [{"component": "c", "id": "m", "start": 0, "tracks": {"v": "V1"}, "values": {"src": four_shots}}]}
    assert validate(spec, FPS) == []
    m = MemoryBackend(fps=FPS)
    assert apply_edit(m, spec, FPS).ok and describe(m)["clips"][0]["in"] == 25
