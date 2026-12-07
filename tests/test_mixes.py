"""Same-track mixes: checks, handles, planner, backends, and a luma wipe through melt."""

from __future__ import annotations

import copy
import os
import subprocess

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, validate
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
from mcp_kdenlive.edit.mixes import LUMA_WIPES, MIX_TYPES, luma_file, split
from mcp_kdenlive.preview.render import IMAGE_FORMAT  # an explicit image format (E33)
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClient, FakeClientOldMixes

FPS = 25


def pair(mix=None, b_in=20, a_duration=50):
    b = {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": "after:a", "duration": 50, "in": b_in}
    if mix is not None:
        b["mix"] = mix
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": a_duration}, b]}


def test_split_matches_kdenlive_centred_mix():
    assert split(13) == (7, 6) and split(10) == (5, 5)


def test_static_problems_list_the_types():
    problems = validate(pair({"duration": 0, "type": "star"}), FPS)
    assert [p.code for p in problems] == ["bad_time", "unknown_mix_type"]
    assert "dissolve, bi-linear_x" in problems[1].fix and len(MIX_TYPES) == 19


def test_handles_and_neighbour_with_fix_lines():
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, pair({"duration": 13}, b_in=3), FPS, {"source_lengths": {"C:/media/a.mp4": 55}})
    assert [p.code for p in result.problems] == ["mix_handle", "mix_handle"]
    assert "at least 7" in result.problems[0].fix and "at most 11 frames" in result.problems[1].fix
    lonely = pair({"duration": 10})
    lonely["clips"][1]["start"] = 60
    [p] = apply_edit(b, lonely, FPS).problems
    assert p.code == "mix_no_neighbour"
    [p] = apply_edit(b, pair({"duration": 120}), FPS).problems
    assert p.code == "mix_too_long"
    [p] = apply_edit(b, pair({"duration": 6}, b_in=0), FPS).problems
    assert p.code == "mix_handle" and p.fix.endswith("or remove the mix.")


def test_planner_adds_changes_and_remakes_mixes():
    b = MemoryBackend(fps=FPS)
    ops = apply_edit(b, pair({"duration": "0.5s"}), FPS).operations
    assert str(ops[-1]) == "add_mix('b', previous_id='a', duration=13, type='dissolve')"
    assert apply_edit(b, describe(b), FPS, dry_run=True).operations == []
    assert [o.kind for o in apply_edit(b, pair({"duration": 10, "type": "clock"}), FPS).operations] == ["set_mix"]
    ops = apply_edit(b, pair({"duration": 10, "type": "clock"}, a_duration=40), FPS).operations
    assert [o.kind for o in ops] == ["remove_mix", "trim_clip", "move_clip", "add_mix"]
    assert [o.kind for o in apply_edit(b, pair(a_duration=40), FPS).operations] == ["remove_mix"]
    apply_edit(b, pair({"duration": 10}), FPS)
    only_a = pair()
    only_a["clips"] = only_a["clips"][:1]
    assert [o.kind for o in apply_edit(b, only_a, FPS).operations] == ["delete_clip"]  # the mix goes with b


def kdenlive(tmp_path, cls=FakeClient):
    client = cls(project_path=tmp_path / "film.kdenlive")
    lumas = tmp_path / "lumas"
    lumas.mkdir(exist_ok=True)
    for name in LUMA_WIPES:
        (lumas / f"{name}.pgm").write_bytes(b"P5 1 1 255 ")
    return client, lambda: KdenliveBackend(client, has_audio=lambda s: False, lumas_dir=lumas)


def test_kdenlive_mix_describes_the_cut(tmp_path):
    client, backend = kdenlive(tmp_path)
    assert apply_edit(backend(), pair({"duration": 13}), FPS).ok
    a, b = client.clips.values()
    assert (a["duration"], b["position"], b["in"]) == (56, 43, 13)  # Kdenlive's own positions
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, pair({"duration": 13}), FPS)
    assert describe(backend())["clips"] == describe(memory)["clips"]
    assert apply_edit(backend(), describe(backend()), FPS, dry_run=True).operations == []
    assert apply_edit(backend(), pair({"duration": 8}), FPS).ok
    assert describe(backend())["clips"][1]["mix"] == {"duration": 8, "type": "dissolve"}


def test_kdenlive_wipe_type_change_and_removal(tmp_path):
    client, backend = kdenlive(tmp_path)
    assert apply_edit(backend(), pair({"duration": 13, "type": "linear_x"}), FPS).ok
    kb = max(client.mixes)
    assert client.mix_params[kb]["resource"].endswith("lumas/linear_x.pgm")
    assert describe(backend())["clips"][1]["mix"] == {"duration": 13, "type": "linear_x"}
    result = apply_edit(backend(), pair({"duration": 13, "type": "clock"}), FPS)
    assert [o.kind for o in result.operations] == ["set_mix"] and client.mix_params[kb]["resource"].endswith("clock.pgm")
    assert apply_edit(backend(), pair({"duration": 13}), FPS).ok and client.mix_params[kb]["resource"] == ""
    result = apply_edit(backend(), pair(), FPS)
    assert result.ok and [o.kind for o in result.operations] == ["remove_mix"] and not client.mixes
    a, b = client.clips.values()
    assert (a["duration"], b["position"], b["in"]) == (50, 50, 20)  # both clips get their lengths back


def test_older_kdenlive_refuses_wipes_and_a_remove_mix_that_deletes(tmp_path):
    client, backend = kdenlive(tmp_path, FakeClientOldMixes)
    result = apply_edit(backend(), pair({"duration": 13, "type": "linear_x"}), FPS)
    assert not result.ok and "only dissolves" in result.problems[0].message
    assert apply_edit(backend(), pair({"duration": 13}), FPS).ok
    result = apply_edit(backend(), pair(), FPS)
    assert not result.ok and "delete the mix by hand" in result.problems[0].message
    assert len(client.clips) == 2  # the deletion was undone


def test_keys_count_from_the_cut_in_source_frames_and_survive_mix_changes(tmp_path):
    """Kdenlive reads clip keys as source frames and moves the key at a resized edge; the backend
    writes keys at cut_in + frame and writes them again after every mix change."""
    client, backend = kdenlive(tmp_path)
    spec = pair({"duration": 13})
    spec["clips"][1]["animate"] = [{"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "none"}]
    spec["clips"][0]["animate"] = [{"property": "x", "from": 0, "to": 50, "duration": 49, "ease": "none"}]
    assert apply_edit(backend(), spec, FPS).ok
    kb, ka = max(client.clips), min(client.clips)

    def keys(kid):
        return [int(p.split("=")[0].rstrip("~|abcdefghijklmnopqrstuvwxyz")) for p in
                client.effects[kid]["qtblend"]["rect"].split(";")]
    assert keys(kb)[0] == 20 and keys(kb)[-1] == 30  # b's in 20: its cut, not the head 13 frames
    assert keys(ka)[0] == 0 and keys(ka)[-1] == 49
    want_a, want_b = keys(ka), keys(kb)
    for mix in ({"duration": 7}, None, {"duration": 13}):  # resize, remove, add again
        b = {k: v for k, v in spec["clips"][1].items() if k != "mix"}
        if mix:
            b["mix"] = mix
        assert apply_edit(backend(), {**spec, "clips": [spec["clips"][0], b]}, FPS).ok
        assert (keys(ka), keys(kb)) == (want_a, want_b), mix
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, spec, FPS)
    assert describe(backend())["clips"] == describe(memory)["clips"]  # describe: keys from the cut


def test_kdenlive_mix_goes_with_a_deleted_neighbour(tmp_path):
    client, backend = kdenlive(tmp_path)
    apply_edit(backend(), pair({"duration": 10}), FPS)
    only_b = pair()
    only_b["clips"] = [dict(only_b["clips"][1], start=50)]
    result = apply_edit(backend(), only_b, FPS)
    assert result.ok and [o.kind for o in result.operations] == ["delete_clip", "remove_mix"]


# -- melt ------------------------------------------------------------------------------------------

LUMAS = _melt(None).parent / "data" / "kdenlive" / "lumas" / "HD"
needs_lumas = pytest.mark.skipif(not (LUMAS / "linear_x.pgm").exists(), reason="needs melt and Kdenlive's lumas")


@needs_lumas
def test_every_wipe_name_has_a_luma_file():
    assert all(luma_file(name, LUMAS).exists() for name in LUMA_WIPES)


@needs_lumas
@pytest.mark.parametrize("wipe", ["dissolve", "linear_x"])
def test_melt_mix_halfway(tmp_path, wipe):
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        Image.new("RGB", (160, 90), colour).save(tmp_path / f"{name}.png")
    (tmp_path / "p.profile").write_text("width=160\nheight=90\nframe_rate_num=25\nframe_rate_den=1\nprogressive=1\n"
                                        "sample_aspect_num=1\nsample_aspect_den=1\ndisplay_aspect_num=16\n"
                                        "display_aspect_den=9\ncolorspace=709\n")
    melt = _melt(None)
    mixer = ["-mixer", "luma"] + ([f"resource={luma_file(wipe, LUMAS)}"] if wipe != "dissolve" else [])
    subprocess.run([str(melt), "-profile", str(tmp_path / "p.profile"), str(tmp_path / "red.png"), "out=24",
                    str(tmp_path / "blue.png"), "out=24", "-mix", "10", *mixer, "-consumer",
                    f"avformat:{tmp_path / 'f_%03d.png'}", "vcodec=png", IMAGE_FORMAT],
                   env=dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"]),
                   capture_output=True, timeout=120, check=True)
    mid = np.asarray(Image.open(tmp_path / "f_021.png").convert("RGB")).astype(int)  # frame 20 of the 10-frame mix
    left, right = mid[45, 10], mid[45, 150]
    if wipe == "dissolve":
        assert abs(left[0] - right[0]) < 10 and 60 < left[0] < 200 and 60 < left[2] < 200
    else:
        assert abs(left[0] - right[0]) > 150  # one side already blue, the other still red


def test_wipe_options_validate_plan_and_describe(tmp_path):
    bad = validate(pair({"duration": 13, "type": "linear_x", "softness": 2, "invert": "yes"}), FPS)
    assert [p.code for p in bad] == ["bad_value", "bad_type"]
    [p] = validate(pair({"duration": 13, "softness": 0.2}), FPS)
    assert p.code == "wipe_option_on_dissolve" and "linear_x" in p.fix
    assert validate(pair({"duration": 13, "type": "linear_x", "reverse": True}), FPS)[0].code == "unknown_field"
    wipe = {"duration": 13, "type": "linear_x", "softness": 0.25, "invert": True}
    client, backend = kdenlive(tmp_path)
    assert apply_edit(backend(), pair(wipe), FPS).ok
    kb = max(client.mixes)
    assert (client.mix_params[kb]["softness"], client.mix_params[kb]["invert"]) == ("0.25", "1")
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, pair(wipe), FPS)
    assert describe(backend())["clips"] == describe(memory)["clips"]
    assert apply_edit(backend(), describe(backend()), FPS, dry_run=True).operations == []
    result = apply_edit(backend(), pair({"duration": 13, "type": "linear_x"}), FPS)
    assert [o.kind for o in result.operations] == ["set_mix"]
    assert (client.mix_params[kb]["softness"], client.mix_params[kb]["invert"]) == ("0", "0")


@pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")
def test_melt_preview_invert_runs_the_wipe_the_other_way(tmp_path):
    from mcp_kdenlive.preview import render_frames
    for name, colour in (("red", (255, 0, 0)), ("blue", (0, 0, 255))):
        Image.new("RGB", (160, 90), colour).save(tmp_path / f"{name}.png")
    sides = {}
    for invert in (False, True):
        spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [
            {"id": "a", "source": (tmp_path / "red.png").as_posix(), "track": "V1", "start": 0, "duration": 50},
            {"id": "b", "source": (tmp_path / "blue.png").as_posix(), "track": "V1", "start": "after:a",
             "duration": 50, "in": 20, "mix": {"duration": 12, "type": "linear_x", "invert": invert}}]}
        f = render_frames(spec, [50], tmp_path / f"i{invert}", FPS, frame_size=(160, 90)).paths[50]
        img = np.asarray(Image.open(f).convert("RGB")).astype(int)
        sides[invert] = (img[45, 10][2] > img[45, 10][0], img[45, 150][2] > img[45, 150][0])
    assert sides[False][0] != sides[False][1] and sides[True] == (sides[False][1], sides[False][0])


def test_keys_of_a_sped_up_clip_count_sped_up_frames_everywhere(tmp_path):
    """Live 26.12: Kdenlive's in point counts sped-up frames (source 20 at 50 % reads 40); the head of
    a mix is timeline frames, which are sped-up frames too. Live backend and preview key from the same frame."""
    from mcp_kdenlive.preview import spec_to_mlt
    client, backend = kdenlive(tmp_path)
    spec = pair({"duration": 13})
    spec["clips"][1].update(speed=0.5, animate=[{"property": "x", "from": 0, "to": 100, "duration": 10,
                                                  "ease": "none"}])
    assert apply_edit(backend(), spec, FPS).ok
    kb = max(client.clips)
    keys = [int(p.split("=")[0].rstrip("~|abcdefghijklmnopqrstuvwxyz"))
            for p in client.effects[kb]["qtblend"]["rect"].split(";")]
    assert (keys[0], keys[-1]) == (40, 50)
    assert describe(backend())["clips"][1]["in"] == 20
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, spec, FPS)
    assert describe(backend())["clips"] == describe(memory)["clips"]
    xml = open(spec_to_mlt(spec, FPS, path=tmp_path / "p.mlt").path, encoding="utf-8").read()
    assert '<property name="rect">40=' in xml and "50=" in xml


def sound_pair(mix=None, a_duration=50):
    s = pair(mix, a_duration=a_duration)
    s["tracks"].append({"id": "A1", "kind": "audio"})
    return s


def with_sound(tmp_path):
    client, _ = kdenlive(tmp_path)
    client.audio_sources = {"C:/media/a.mp4", "C:/media/b.mp4"}
    return client, lambda: KdenliveBackend(client, has_audio=lambda s: s in client.audio_sources)


def test_a_mix_of_clips_with_sound_changes_and_goes_with_its_sound_mix(tmp_path, kd_transport):
    """E30: Kdenlive's add_mix mixes the sound parts too, but set_mix_duration and remove_mix on the
    clip change only the clip's mix (fork's entry of 2026-12-07 10:55); the plan does the sound part."""
    client, backend = with_sound(tmp_path)
    memory = MemoryBackend(fps=FPS, audio_sources=set(client.audio_sources))
    for mix, frames in (({"duration": 20}, 20), ({"duration": 16}, 16), (None, 0)):
        spec = sound_pair(mix)
        result = apply_edit(backend(), spec, FPS)
        assert result.ok and (kd_transport == "single" or "as one undo step" in result.summary), result.summary
        apply_edit(memory, spec, FPS)
        assert describe(backend())["clips"] == describe(memory)["clips"], frames
        assert sorted(d for _, d in client.mixes.values()) == ([frames, frames] if frames else [])
        assert [c.get("mix") for c in describe(backend())["clips"]].count(None) == 3 if frames else 4  # one mix
        assert apply_edit(backend(), spec, FPS, dry_run=True).operations == []


class FakeClientTrueResize(FakeClient):
    """Kdenlive before the fork's F27: set_mix_duration answers True for a size it refused."""

    def set_mix_duration(self, clip_id, new_duration):
        super().set_mix_duration(clip_id, new_duration)
        return True


@pytest.mark.parametrize("cls, said", [(FakeClient, "failed"), (FakeClientTrueResize, "did not take effect")])
def test_a_mix_resize_kdenlive_refuses_is_a_failed_apply(tmp_path, cls, said):
    """A size that does not fit changes nothing. Kdenlive answers False (the call failed); older builds
    answered True, so the apply also reads the mix back. The source length is unknown to the plan, so it
    cannot refuse first."""
    client, backend = kdenlive(tmp_path, cls)
    client.default_length = 80  # clip a plays 0 to 69: 10 frames after the cut; b 20 frames before it
    assert apply_edit(backend(), pair({"duration": 16}, a_duration=70), FPS).ok
    result = apply_edit(backend(), pair({"duration": 30}, a_duration=70), FPS)
    assert not result.ok and said in result.summary + str(result.problems)
    assert [d for _, d in client.mixes.values()] == [16]


def test_deleting_the_earlier_clip_of_a_mixed_sound_pair(tmp_path):
    """The mix and the sound mix go with clip a and its sound part: the apply removes no mix that is gone.
    Clip b keeps its mix head on the fake until the next apply trims it (as without sound; not E30)."""
    client, backend = with_sound(tmp_path)
    assert apply_edit(backend(), sound_pair({"duration": 20}), FPS).ok
    only_b = sound_pair()
    only_b["clips"] = [dict(only_b["clips"][1], start=50)]
    result = apply_edit(backend(), only_b, FPS)
    assert result.ok and not client.mixes, result.summary
    assert apply_edit(backend(), only_b, FPS).ok
    memory = MemoryBackend(fps=FPS, audio_sources=set(client.audio_sources))
    apply_edit(memory, only_b, FPS)
    assert describe(backend())["clips"] == describe(memory)["clips"]
    assert apply_edit(backend(), only_b, FPS, dry_run=True).operations == []
