"""A thin picture shrunk by the transform is drawn faded, short or not at all (E17 i), and the guide answers the
places where a trial run found the guide not enough (E17 f)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.preview import render_frames, spec_sheet, thin_pictures
from mcp_kdenlive.preview.pictures import asked_size
from mcp_kdenlive.vector.render import _melt

FPS = 25
S = (480, 270)
GUIDE = Path(__file__).resolve().parents[1] / "docs" / "agent-guide"
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def rule_spec(tmp_path, w, h, scale):
    src = tmp_path / f"rule_{w}x{h}.png"
    Image.new("RGBA", (w, h), (255, 255, 255, 255)).save(src)
    return {"frame_size": list(S), "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": [{"id": "bg", "source": "color:#000000", "track": "V1", "start": 0, "duration": 10},
                      {"id": "rule", "source": src.as_posix(), "track": "V2", "start": 0, "duration": 10,
                       "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": scale}]}]}]}


def test_the_copy_qtblend_asks_for():
    assert asked_size((300, 6), S, 0.5) == (255, 5)  # 0.8 of its size: one 0.85 step
    assert asked_size((300, 10), S, 0.5) == (255, 9)  # qRound(8.5) is 9
    assert asked_size((150, 3), S, 0.5) == (150, 3)  # drawn larger than it is: not shrunk
    assert asked_size((300, 6), (1920, 1080), 0.1) == (217, 4)


def test_thin_pictures_names_the_clip_with_a_fix(tmp_path):
    found = thin_pictures(rule_spec(tmp_path, 300, 6, 0.5), FPS)
    assert [p.code for p in found] == ["thin_picture"] and found[0].where == "clip 'rule'"
    assert "255 x 5" in found[0].message and "vector.underline" in found[0].fix
    assert thin_pictures(rule_spec(tmp_path, 300, 10, 0.5), FPS) == []
    assert thin_pictures(rule_spec(tmp_path, 150, 3, 0.5), FPS) == []


@needs_melt
@pytest.mark.parametrize("w, h, scale, flagged", [(300, 6, 0.5, True), (300, 8, 0.5, True), (300, 12, 0.3, True),
                                                  (300, 10, 0.5, False), (150, 3, 0.5, False)])
def test_what_is_flagged_is_what_melt_draws_faded_or_short(tmp_path, w, h, scale, flagged):
    """Rows drawn bright (over 128) against the rows the picture should cover at its size."""
    spec = rule_spec(tmp_path, w, h, scale)
    shown = render_frames(spec, [5], tmp_path / "f", FPS, frame_size=S, scale=1.0)
    bright = int((np.asarray(Image.open(shown.paths[5]).convert("L")).max(axis=1) > 128).sum())
    expected = h * min(S[0] / w, S[1] / h) * scale  # the producer fits the picture to the frame
    assert bool(thin_pictures(spec, FPS)) == flagged
    assert (bright < 0.75 * expected) == flagged, (bright, expected)


@needs_melt
def test_spec_sheet_says_so(tmp_path):
    sheet = spec_sheet(rule_spec(tmp_path, 300, 6, 0.5), tmp_path / "sheet", FPS, count=2)
    assert "thin_picture" in [p.code for p in sheet.problems] and "thin picture" in sheet.summary


def test_the_guide_answers_goal_test_a2():
    preview = (GUIDE / "reference" / "preview.md").read_text(encoding="utf-8")
    not_yet = preview.split("Not measured yet:")[1].split("\n\n")[0]
    assert "vector" not in not_yet and "glaxnimate producer" in preview
    skill = (GUIDE / "SKILL.md").read_text(encoding="utf-8")
    assert "PreflightResult" in skill and "`skipped`" in skill and "`warnings`" in skill
    assert "text_too_small_on_phone" in skill and "phone version" in skill
    assert "frame_of" in skill and "land_at" in skill and '"1beat"' in skill
