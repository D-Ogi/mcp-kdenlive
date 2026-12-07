"""Contact sheets: the right frames land in the right tiles (read back from pixel colours)."""

from __future__ import annotations

import shutil
import subprocess

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.audio_analysis.decode import tool
from mcp_kdenlive.checks import (SheetError, beat_sheet, compare_sheet, contact_sheet, cut_sheet, motion_strip)
from mcp_kdenlive.checks.sheets import CHECKER, MAX_SIDE, timecode
from mcp_kdenlive.tools.edit_spec import run_contact_sheet

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None and not tool("ffmpeg"), reason="needs ffmpeg")

FPS = 25
STEP = 6  # red rises by STEP per frame, green falls by STEP: the colour is the frame number


def _video(path, r_expr="N*6", seconds=1.6, alpha=None):
    a = f":a='{alpha}'" if alpha else ""
    fmt, codec = ("rgba", ["-c:v", "png", "-pix_fmt", "rgba"]) if alpha else ("rgb24", ["-c:v", "qtrle", "-pix_fmt", "rgb24"])
    vf = f"format={fmt},geq=r='{r_expr}':g='255-N*6':b='0'{a}"
    subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                    f"color=c=black:s=64x36:r={FPS}:d={seconds}", "-vf", vf, *codec, str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    return _video(tmp_path_factory.mktemp("sheets") / "ramp.mov")


def _rgb(sheet, cell, dx=0.5, dy=0.5):
    img = np.asarray(Image.open(sheet.path).convert("RGB"))
    x, y, w, h = cell["box"]
    return img[int(y + h * dy), int(x + w * dx)]


def _frame_of(rgb):
    return round(int(rgb[0]) / STEP)


def test_contact_sheet_samples_evenly_and_labels_with_timecode(video, tmp_path):
    sheet = contact_sheet(video, count=5, out_dir=tmp_path)
    assert sheet.frames == [0, 10, 20, 29, 39]
    assert [_frame_of(_rgb(sheet, c)) for c in sheet.cells] == sheet.frames
    assert sheet.cells[1]["label"] == "10  00:00:00:10"
    assert max(Image.open(sheet.path).size) <= MAX_SIDE
    assert sheet.path.endswith("ramp.contact.png") and "5 frame(s) of 40" in sheet.summary


def test_contact_sheet_given_frames_leaves_out_frames_past_the_end(video, tmp_path):
    sheet = contact_sheet(video, frames=[3, 33, 100], columns=2, out_dir=tmp_path)
    assert sheet.frames == [3, 33] and sheet.skipped == [100]
    assert [_frame_of(_rgb(sheet, c)) for c in sheet.cells] == [3, 33]
    assert "past the end" in sheet.summary
    with pytest.raises(SheetError) as exc:
        contact_sheet(video, frames=[500], out_dir=tmp_path)
    assert exc.value.problem.code == "no_frames"


def test_cut_sheet_shows_both_sides_of_every_cut(video, tmp_path):
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": 0, "duration": 15},
                      {"id": "b", "source": "b.mp4", "track": "V1", "start": 15, "duration": 25},
                      {"id": "logo", "source": "t.kdenlivetitle", "track": "V2", "start": 30, "duration": 5}]}
    sheet = cut_sheet(video, spec, FPS, out_dir=tmp_path)
    assert sheet.frames == [14, 15, 29, 30, 34, 35]
    assert [_frame_of(_rgb(sheet, c)) for c in sheet.cells] == sheet.frames
    labels = [c["label"] for c in sheet.cells]
    assert labels[:2] == ["14 before: a", "15 after: b"]
    assert labels[2:] == ["29 before: b", "30 after: logo", "34 before: logo", "35 after: b"]


def test_motion_strip_crops_to_a_content_box(tmp_path):
    clip = _video(tmp_path / "half.mov", r_expr="if(lt(X,32),250,N*6)")
    sheet = motion_strip(clip, 0, "1s", count=6, crop={"w": 20, "h": 20, "anchor": [0.75, 0.5]}, out_dir=tmp_path)
    assert sheet.frames == [0, 5, 10, 15, 20, 25]
    assert [_frame_of(_rgb(sheet, c, 0.05)) for c in sheet.cells] == sheet.frames  # left half (red 250) cut off
    x, y, w, h = sheet.cells[0]["box"]
    assert abs(w / h - 1.0) < 0.05 and "crop (38, 8, 20, 20)" in sheet.summary


def test_beat_sheet_measures_the_change_at_each_beat(video, tmp_path):
    sheet = beat_sheet(video, {"bpm": 150, "beat_offset": 0}, FPS, [1, 2, 3], out_dir=tmp_path)
    assert sheet.frames == [9, 10, 19, 20, 29, 30]
    assert [_frame_of(_rgb(sheet, c)) for c in sheet.cells] == sheet.frames
    assert sheet.values == [4.0, 4.0, 4.0]  # red +6, green -6, blue 0 per frame
    assert sheet.cells[1]["label"] == "10 beat 1 change 4.0"


def test_compare_sheet_shows_the_amplified_difference(video, tmp_path):
    other = _video(tmp_path / "brighter.mov", r_expr="N*6+10")
    sheet = compare_sheet(video, other, [0, 20], amplify=4, out_dir=tmp_path)
    assert sheet.values == [3.33, 3.33]
    assert [c["source"] for c in sheet.cells] == ["a", "b", "diff"] * 2
    assert list(_rgb(sheet, sheet.cells[2])) == [40, 0, 0]
    assert _frame_of(_rgb(sheet, sheet.cells[3])) == 20
    assert "largest 3.33" in sheet.summary


def test_alpha_is_drawn_over_a_checkerboard(tmp_path):
    clip = _video(tmp_path / "alpha.mov", alpha="if(lt(X,32),0,255)")
    sheet = contact_sheet(clip, frames=[12], out_dir=tmp_path)
    img = np.asarray(Image.open(sheet.path).convert("RGB"))
    x, y, w, h = sheet.cells[0]["box"]
    left = {tuple(p) for p in img[y + 2:y + h // 2, x + 2:x + w // 4].reshape(-1, 3)}
    assert left == {CHECKER[0], CHECKER[1]}
    assert _frame_of(_rgb(sheet, sheet.cells[0], 0.75)) == 12


def test_missing_file_is_a_problem_and_the_tool_returns_path_and_summary(video, tmp_path):
    with pytest.raises(SheetError) as exc:
        contact_sheet(tmp_path / "nope.mp4")
    assert exc.value.problem.code == "no_file" and exc.value.problem.fix
    text = run_contact_sheet(str(video), "[1, 2]", out_dir=str(tmp_path))
    path, summary = text.split("\n")
    assert path.endswith(".png") and summary.startswith("2 frame(s) of 40")
    assert "bad_frames" in run_contact_sheet(str(video), '["a"]')


def test_timecode():
    assert timecode(0, 25) == "00:00:00:00" and timecode(3601 * 25 + 7, 25) == "01:00:01:07"
