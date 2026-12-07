"""Shader generators (task 16B): every library shader drawn by melt through the spec preview."""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate
from mcp_kdenlive.shaders.library import LIBRARY, generator_clip
from mcp_kdenlive.vector.render import _melt

FPS = 25
SIZE = (320, 180)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def spec_with(tmp_path, clip, base=None):
    tracks = [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}]
    clips = [clip]
    if base is not None:
        Image.new("RGB", SIZE, base).save(tmp_path / "base.png")
        clips.insert(0, {"id": "pic", "source": (tmp_path / "base.png").as_posix(), "track": "V1", "start": 0,
                         "duration": clip["duration"]})
    return {"frame_size": list(SIZE), "tracks": tracks, "clips": clips}


def frames(tmp_path, spec, wanted, name):
    from mcp_kdenlive.preview import render_frames
    out = render_frames(spec, wanted, tmp_path / name, FPS, frame_size=SIZE)
    return {f: np.asarray(Image.open(p).convert("RGB")).astype(int) for f, p in out.paths.items()}


def gen(tmp_path, name, track="V1", duration=51, **params):
    return generator_clip(name, name, track, 0, duration, params or None, out_dir=tmp_path / "gen", frame_size=SIZE)


def test_generator_clip_is_a_plain_spec_clip(tmp_path):
    for name in LIBRARY:
        spec = spec_with(tmp_path, gen(tmp_path, name, color_a="#ff0000") if name in ("gradient_drift", "soft_noise")
                         else gen(tmp_path, name))
        assert validate(spec, FPS) == [], name
    bad = spec_with(tmp_path, gen(tmp_path, "vignette", speed=2))
    [p] = validate(bad, FPS)
    assert p.code == "unknown_param" and "amount" in p.fix
    memory = MemoryBackend(fps=FPS, frame_size=SIZE)
    assert apply_edit(memory, spec_with(tmp_path, gen(tmp_path, "dots_grid")), FPS).ok
    with pytest.raises(ValueError, match="choose one of"):
        generator_clip("plasma", "x", "V1", 0, 10)


@needs_melt
@pytest.mark.parametrize("name", ["gradient_drift", "soft_noise", "dots_grid"])
def test_backgrounds_draw_and_loop(tmp_path, name):
    spec = spec_with(tmp_path, gen(tmp_path, name, period=2.0))
    got = frames(tmp_path, spec, [0, 20, 50], name)
    a, mid, b = got[0], got[20], got[50]
    assert a.std() > 8, "a flat picture: the shader did not draw"
    assert np.abs(a - b).max() <= 3, "frame 50 (one period) should equal frame 0"
    assert np.abs(a - mid).mean() > 1, "the picture should move inside the period"


@needs_melt
def test_gradient_uses_its_colours(tmp_path):
    spec = spec_with(tmp_path, gen(tmp_path, "gradient_drift", color_a="#ff0000", color_b="#0000ff",
                                   color_c="#00ff00", angle=0.0))
    img = frames(tmp_path, spec, [0], "g")[0]
    left, right = img[90, 5], img[90, 314]
    assert left[0] - left[2] > 150 and right[2] - right[0] > 150 and max(left[1], right[1]) > 20


@needs_melt
def test_dots_grid_covers_the_share_of_its_dots(tmp_path):
    spec = spec_with(tmp_path, gen(tmp_path, "dots_grid", background="#000000", dots="#ffffff", cells=9, size=0.5))
    img = frames(tmp_path, spec, [0], "d")[0]
    share = (img.mean(axis=2) > 128).mean()
    assert abs(share - np.pi * 0.25 ** 2) < 0.04, share


@needs_melt
def test_overlays_keep_the_picture_under_them(tmp_path):
    vig = frames(tmp_path, spec_with(tmp_path, gen(tmp_path, "vignette", "V2", amount=1.0), (255, 255, 255)),
                 [10], "v")[10]
    assert vig[90, 160].min() > 245 and vig[2, 2].max() < 60
    grain = frames(tmp_path, spec_with(tmp_path, gen(tmp_path, "film_grain", "V2", amount=0.5), (128, 128, 128)),
                   [10, 11], "fg")
    g10, g11 = grain[10], grain[11]
    assert abs(g10.mean() - 128) < 8 and g10.std() > 3 and np.abs(g10 - g11).mean() > 1
    none = frames(tmp_path, spec_with(tmp_path, gen(tmp_path, "film_grain", "V2", amount=0.0), (128, 128, 128)),
                  [10], "f0")[10]
    assert np.abs(none - 128).max() <= 2
    sweep = frames(tmp_path, spec_with(tmp_path, gen(tmp_path, "light_sweep", "V2", period=2.0, intensity=1.0,
                                                     angle=0.0), (0, 0, 0)), [0, 25], "s")
    assert sweep[0].max() <= 4, "the band is off frame at the loop point"
    assert sweep[25][90, 160].min() > 200 and sweep[25][90, 5].max() < 40
