"""E9 (task 16D): speed ramps as ``remap`` keys and a ``speed`` lane."""

from __future__ import annotations

import copy
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, validate
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
from mcp_kdenlive.edit.remap import LANE_TOLERANCE, compile_remap, lane_curve, ramp, remap_state, simplify
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClientWithNotes

FPS = 25
TRACKS = [{"id": "V1", "kind": "video"}]
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def clip(**fields):
    c = {"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 50}
    c.update(fields)
    return c


def spec(*clips):
    return {"tracks": TRACKS, "clips": list(clips)}


def codes(s, **context):
    return [p.code for p in validate(s, FPS)]


DOUBLE = [{"at": 0, "source": 0}, {"at": 50, "source": 100}]


# -- checks ----------------------------------------------------------------------------------

def test_the_checks_name_the_field_and_say_what_to_do():
    assert codes(spec(clip(remap=DOUBLE))) == []
    assert "remap_in" in codes(spec(clip(remap=DOUBLE, **{"in": 10})))
    assert "remap_with_speed" in codes(spec(clip(remap=DOUBLE, speed=2)))
    lane = {"property": "speed", "from": 1, "to": 2, "duration": "1s"}
    assert "remap_twice" in codes(spec(clip(remap=DOUBLE, animate=[lane])))
    assert "remap_still" in codes(spec(clip(source="C:/media/a.png", remap=DOUBLE)))
    assert "keyframe_order" in codes(spec(clip(remap=[{"at": 10, "source": 0}, {"at": 5, "source": 9}])))
    assert "keyframe_outside" in codes(spec(clip(remap=[{"at": 0, "source": 0}, {"at": 60, "source": 9}])))
    assert "bad_remap" in codes(spec(clip(remap=[{"at": 0, "source": 0}])))
    assert "remap_before_source" in codes(spec(clip(remap=[{"at": 0, "source": -1}, {"at": 9, "source": 9}])))
    assert "pitch_without_remap" in codes(spec(clip(pitch=True)))
    for bad in (0.05, 11, -12):
        assert "bad_speed" in codes(spec(clip(animate=[dict(lane, to=bad)]))), bad
    for good in (0, 0.1, 10, -2):
        assert codes(spec(clip(animate=[dict(lane, to=good)]))) == [], good
    problems = validate(spec(clip(remap=DOUBLE, speed=2)), FPS)
    assert problems and all(p.fix and p.where.startswith("clip 'a'") for p in problems)


def test_canonical_keys_are_frames_with_named_eases():
    m = MemoryBackend(fps=FPS)
    s = spec(clip(pitch=True, remap=[{"at": 0, "source": "1s"}, {"at": "1s", "source": "3s", "ease": "power2.out"},
                                     {"at": 50, "source": 80.5}]))
    assert apply_edit(m, s, FPS).ok
    c = describe(m)["clips"][0]
    assert c["remap"] == [{"at": 0, "source": 25.0, "ease": "none"}, {"at": 25, "source": 75.0, "ease": "power2.out"},
                          {"at": 50, "source": 80.5, "ease": "none"}]
    assert c["pitch"] is True and c["in"] == 0


# -- compiling ------------------------------------------------------------------------------------

def test_keys_compile_to_a_time_map_in_clip_frames_and_source_seconds():
    state = {"keys": [{"at": 0, "source": 0.0, "ease": "none"}, {"at": 25, "source": 100.0, "ease": "power2.inOut"},
                      {"at": 50, "source": 125.0, "ease": "back.out"}]}
    got = compile_remap(state, 50, FPS)
    assert got.time_map.split(";")[0].endswith("=0") and got.time_map.endswith("50=5")  # last key at the clip end
    assert got.keys == 3  # MLT key types carry the eases (as for every animated property)
    assert got.source[0] == 0 and got.source[25] == pytest.approx(100) and got.source[50] == pytest.approx(125)
    assert {n.code for n in got.notes} >= {"remap_panel_ease", "remap_backwards"}


@pytest.mark.parametrize("lane", [
    {"property": "speed", "from": 1, "to": 4, "duration": "2s", "ease": "power2.inOut"},
    {"property": "speed", "keyframes": [{"at": 0, "value": 2}, {"at": 20, "value": 0.25, "ease": "expo.out"},
                                        {"at": 60, "value": 0, "ease": "none"}, {"at": 80, "value": -1}]},
])
def test_a_speed_lane_becomes_keys_within_a_quarter_frame(lane):
    curve = lane_curve(lane, 30, 100, FPS)
    assert curve[0] == 30
    keep = simplify(curve)
    assert keep[0] == 0 and keep[-1] == 100
    line = np.interp(range(101), keep, [curve[k] for k in keep])
    assert max(abs(line - np.array(curve))) <= LANE_TOLERANCE + 1e-9
    got = compile_remap({"speed": lane, "in": 30}, 100, FPS)
    # a few more keys than the quarter-frame line alone: one at each lane key, and where a straight
    # line in seconds would floor to the frame before the right one (E17 g)
    assert len(keep) <= got.keys <= 2 * len(keep) + len(lane.get("keyframes", [])) + 2
    assert got.notes[0].code == "speed_lane_keys" and str(got.keys) in got.notes[0].message
    keys = [(int(a), float(b) * FPS) for a, b in (k.split("=") for k in got.time_map.split(";"))]
    line = np.interp(range(101), [k for k, _ in keys], [v for _, v in keys])
    assert max(abs(line - np.array(curve))) <= LANE_TOLERANCE + 1e-6


def test_a_constant_lane_is_two_keys_and_hold_and_reverse_follow_the_speed():
    flat = compile_remap({"speed": {"property": "speed", "keyframes": [{"at": 0, "value": 2}]}, "in": 0}, 50, FPS)
    # 0=0;50=4 in theory, but 4 * (47 / 50) * 25 is 93.99999999999999 in doubles: MLT would show
    # source frame 93 at frame 47, so one more key keeps the floor right
    assert flat.time_map.startswith("0=0;") and flat.time_map.endswith(";50=4") and flat.keys <= 3
    assert _map_shows(flat.time_map, 50) == [2 * f for f in range(51)]
    hold = lane_curve({"property": "speed", "keyframes": [{"at": 0, "value": 0}]}, 12, 20, FPS)
    assert set(hold) == {12.0}
    back = lane_curve({"property": "speed", "keyframes": [{"at": 0, "value": -1}]}, 40, 20, FPS)
    assert back[-1] == pytest.approx(20)


def test_ramp_holds_each_speed_and_eases_between():
    lane = ramp([(1, "1s"), (0.25, "1s"), (2, "1s")], FPS, transition="0.4s")
    assert lane["property"] == "speed" and lane["keyframes"][0] == {"at": 0, "value": 1.0, "ease": "none"}
    curve = lane_curve(lane, 0, 75, FPS)
    slope = lambda a, b: (curve[b] - curve[a]) / (b - a)  # noqa: E731
    assert slope(2, 18) == pytest.approx(1) and slope(32, 43) == pytest.approx(0.25) and slope(57, 70) == pytest.approx(2)
    assert all(b >= a for a, b in zip(curve, curve[1:]))
    assert codes(spec(clip(duration=75, animate=[lane]))) == []


# -- planning and the memory backend ------------------------------------------------------------

def test_describe_round_trip_and_what_a_change_sends():
    m = MemoryBackend(fps=FPS)
    lane = ramp([(1, 20), (0.5, 20)], FPS)
    s = spec(clip(remap=DOUBLE, pitch=True), clip(id="b", start=50, **{"in": 12}, animate=[lane]))
    first = apply_edit(m, s, FPS)
    assert first.ok and [o.kind for o in first.operations].count("set_remap") == 2
    assert next(o for o in first.operations if o.kind == "insert_clip" and o.target == "b").args["in_point"] == 0
    assert any(n.code == "speed_lane_keys" for n in first.notes)
    again = apply_edit(m, describe(m), FPS)
    assert again.ok and not again.operations, again.summary
    moved = copy.deepcopy(s)
    moved["clips"][1]["in"] = 20  # where the lane starts: the map changes, the clip does not move
    assert [o.kind for o in apply_edit(m, moved, FPS).operations] == ["set_remap"]
    longer = copy.deepcopy(moved)
    longer["clips"][1]["duration"] = 40  # Kdenlive rewrites a map on a resize: it is sent again
    assert [o.kind for o in apply_edit(m, longer, FPS).operations] == ["trim_clip", "set_remap"]
    plain = copy.deepcopy(longer)
    del plain["clips"][1]["animate"]
    ops = [o.kind for o in apply_edit(m, plain, FPS).operations]
    assert ops == ["set_remap", "trim_clip"]  # off first (Kdenlive resizes then), then in point 20
    assert describe(m)["clips"][1]["in"] == 20 and "remap" not in describe(m)["clips"][1]


def test_the_map_must_stay_in_the_source_and_no_mix_may_run_into_it():
    m = MemoryBackend(fps=FPS)
    long_map = spec(clip(remap=[{"at": 0, "source": 0}, {"at": 50, "source": 130}]))
    r = apply_edit(m, long_map, FPS, context={"source_lengths": {"C:/media/a.mp4": 125}})
    assert [p.code for p in r.problems] == ["remap_past_source"] and "124" in r.problems[0].fix
    back = spec(clip(**{"in": 10}, animate=[{"property": "speed", "keyframes": [{"at": 0, "value": -1}]}]))
    assert [p.code for p in apply_edit(m, back, FPS).problems] == ["remap_before_source"]
    mixed = spec(clip(), clip(id="b", start=50, **{"in": 20}, remap=None, mix={"duration": 10}))
    mixed["clips"][1].pop("remap")
    mixed["clips"][1]["remap"] = DOUBLE
    mixed["clips"][1].pop("in")
    assert "remap_mix_head" in [p.code for p in apply_edit(m, mixed, FPS).problems]
    tail = spec(clip(remap=DOUBLE), clip(id="b", start=50, **{"in": 20}, mix={"duration": 10}))
    r = apply_edit(m, tail, FPS, context={"source_lengths": {"C:/media/a.mp4": 500}})
    assert r.ok and any(n.code == "remap_mix_tail" for n in r.notes)


# -- Kdenlive (fake) ------------------------------------------------------------------------------

def test_kdenlive_gets_one_enable_and_one_map_and_undo_takes_both_back(tmp_path, kd_transport):
    client = FakeClientWithNotes(project_path=tmp_path / "film.kdenlive")
    backend = KdenliveBackend(client)
    s = spec(clip(remap=[{"at": 0, "source": 0}, {"at": 25, "source": 75, "ease": "power2.out"},
                         {"at": 50, "source": 100}], pitch=True))
    assert apply_edit(backend, s, FPS).ok
    kid = backend._kid["a"]
    assert client.get_time_remap(kid) == {"enabled": True, "time_map": "0=0;25o=3;50=4", "pitch": 1,
                                          "image_mode": "nearest"} or client.get_time_remap(kid)["time_map"].startswith("0")
    state = client.get_time_remap(kid)
    assert state["enabled"] and state["pitch"] == 1 and state["time_map"].endswith("50=4")
    assert client.clips[kid]["in"] == 0 and client.clips[kid]["duration"] == 50
    fresh = KdenliveBackend(client)
    assert describe(fresh)["clips"][0]["remap"][1] == {"at": 25, "source": 75.0, "ease": "power2.out"}
    assert not apply_edit(fresh, s, FPS).operations
    client.log.clear()
    s2 = copy.deepcopy(s)
    s2["clips"][0]["remap"][1]["source"] = 60
    assert apply_edit(fresh, s2, FPS).ok
    assert [c[0] for c in client.log] == ["set_time_remap"]  # already on: no second enable
    assert fresh.undo_last_apply() == 1 and client.get_time_remap(kid)["time_map"] == state["time_map"]
    off = copy.deepcopy(s)
    del off["clips"][0]["remap"], off["clips"][0]["pitch"]
    assert apply_edit(fresh, off, FPS).ok
    assert client.get_time_remap(kid) == {"enabled": False} and client.clips[kid]["duration"] == 50


def test_a_speed_lane_reaches_kdenlive_as_the_compiled_map(tmp_path, kd_transport):
    client = FakeClientWithNotes(project_path=tmp_path / "film.kdenlive")
    backend = KdenliveBackend(client)
    lane = ramp([(1, 20), (0.5, 30)], FPS)
    s = spec(clip(**{"in": 12}, animate=[lane]))
    assert apply_edit(backend, s, FPS).ok
    kid = backend._kid["a"]
    assert client.get_time_remap(kid)["time_map"] == compile_remap(remap_state(describe(backend)["clips"][0]), 50,
                                                                   FPS).time_map
    assert client.clips[kid]["in"] == 0 and describe(KdenliveBackend(client))["clips"][0]["in"] == 12
    assert not apply_edit(KdenliveBackend(client), s, FPS).operations


# -- the preview, measured with melt --------------------------------------------------------------

def counter(folder: Path, frames: int = 150) -> str:
    """A grey video whose frame n has luma 2 * (n % 120) + 8: the frame number can be read back."""
    from mcp_kdenlive.audio_analysis.decode import tool
    out = folder / "counter.mp4"
    if not out.exists():
        folder.mkdir(parents=True, exist_ok=True)
        subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=black:s=64x36:r={FPS}:d={frames / FPS},format=gray,geq=lum='mod(N,120)*2+8':cb=128:cr=128",
                        "-pix_fmt", "yuv420p", "-c:v", "libx264", "-qp", "0", "-g", "1", str(out)],
                       check=True, stdin=subprocess.DEVNULL, timeout=120)
    return out.as_posix()


def shown(tmp_path, s, frames, name):
    from mcp_kdenlive.preview import render_frames
    got = render_frames(s, frames, tmp_path / name, FPS, frame_size=(64, 36))
    return {f: (np.asarray(Image.open(p).convert("L"), dtype=float)[8:28, 16:48].mean() - 8) / 2
            for f, p in got.paths.items()}


@needs_melt
def test_the_preview_plays_the_map_hold_and_backwards(tmp_path):
    src = counter(tmp_path / "media")
    s = {"tracks": TRACKS, "clips": [
        dict(clip(source=src, remap=[{"at": 0, "source": 0}, {"at": 20, "source": 40}]), duration=30),
        dict(clip(id="hold", source=src, start=30, **{"in": 50},
                  animate=[{"property": "speed", "keyframes": [{"at": 0, "value": 1}, {"at": 10, "value": 0,
                                                                                      "ease": "steps(1)"}]}]),
             duration=30),
        dict(clip(id="back", source=src, start=60, remap=[{"at": 0, "source": 100}, {"at": 30, "source": 70}]),
             duration=30)]}
    assert validate(s, FPS) == []
    f = shown(tmp_path, s, [0, 5, 10, 20, 25, 30, 35, 45, 55, 60, 70, 89], "frames")
    near = lambda got, want: abs(got - want) <= 1  # noqa: E731
    assert near(f[5], 10) and near(f[10], 20) and near(f[20], 40) and near(f[25], 40), f  # double, then held
    assert near(f[30], 50) and near(f[35], 55) and near(f[45], 60) and near(f[55], 60), f  # speed 0 holds cleanly
    assert near(f[60], 100) and near(f[70], 90) and near(f[89], 71), f  # backwards


@needs_melt
def test_effect_keys_stay_in_timeline_frames_under_a_remap(tmp_path):
    src = counter(tmp_path / "media")
    fade = [{"id": "in", "effect": "fade_in", "params": {"duration": 20}}]
    remapped = {"tracks": TRACKS, "clips": [clip(source=src, remap=[{"at": 0, "source": 0}, {"at": 50, "source": 100}])]}
    # the same picture at timeline frame 10 (source frame 20) without a remap: in point 10, speed 1
    plain = {"tracks": TRACKS, "clips": [dict(clip(source=src, **{"in": 10}), duration=50)]}
    unfaded = shown(tmp_path, remapped, [10], "unfaded")[10]
    for s in (remapped, plain):
        s["clips"][0]["effects"] = copy.deepcopy(fade)
    got, want = shown(tmp_path, remapped, [10], "remapped")[10], shown(tmp_path, plain, [10], "plain")[10]
    # half way through a fade counted in timeline frames, as without a remap; counted in source frames
    # (frame 20 of 20) it would be at full brightness
    assert abs(got - want) <= 1.5 and got < unfaded - 5, (got, want, unfaded)


@needs_melt
def test_a_motion_strip_shows_the_ramp(tmp_path):
    from mcp_kdenlive.checks.sheets import motion_strip
    from mcp_kdenlive.preview import render_video
    src = counter(tmp_path / "media")
    lane = ramp([(1, 25), (0.25, 25), (3, 25)], FPS, transition=6)
    s = {"tracks": TRACKS, "frame_size": [64, 36], "clips": [dict(clip(source=src, animate=[lane]), duration=75)]}
    assert apply_edit(MemoryBackend(fps=FPS, frame_size=(64, 36)), s, FPS).ok
    video = tmp_path / "ramp.mp4"
    render_video(s, video, FPS, frame_size=(64, 36), scale=1)
    sheet = motion_strip(video, 0, 74, count=16, width=1024, out_dir=tmp_path / "sheet")
    assert Path(sheet.path).is_file()
    strip = np.asarray(Image.open(sheet.path).convert("L"), dtype=float)
    cell = strip.shape[1] / 16
    lum = [strip[strip.shape[0] // 2, int(cell * (i + 0.5))] for i in range(16)]
    steps = np.diff(lum)
    slow, fast = steps[6:9], steps[12:15]  # the 0.25 stretch moves little, the 3x stretch a lot
    assert max(slow) < min(fast) and all(s >= -2 for s in steps), lum


# -- E17 (g): a speed lane shows the right source frame at every frame ---------------------------------

LEAD_LANE = ([(1, "1s"), (0.25, "2s"), (2, "1s")], "0.3s")


def _map_shows(time_map: str, frames: int) -> list[int]:
    """The source frame MLT shows at each timeline frame: floor(linear map in seconds * fps)."""
    import math
    keys = [(int(a), float(b)) for a, b in (k.split("=") for k in time_map.split(";"))]
    out = []
    for f in range(frames + 1):
        (a, va), (b, vb) = next(((p, q) for p, q in zip(keys, keys[1:]) if p[0] <= f <= q[0]), (keys[-1], keys[-1]))
        v = va if a == b else va + (vb - va) * ((f - a) / (b - a))  # mlt_property.c linear_interpolate
        out.append(math.floor(v * FPS))
    return out


def test_a_lane_map_shows_the_exact_curve_frame_at_every_frame():
    import math
    lane = ramp(LEAD_LANE[0], FPS, transition=LEAD_LANE[1])
    got = compile_remap({"speed": lane, "in": 0}, 100, FPS)
    want = [math.floor(v + 1e-6) for v in got.source]
    assert _map_shows(got.time_map, 100) == want  # the old map showed 9 at frame 10 and 20 at 21
    frames = {int(k.split("=")[0]) for k in got.time_map.split(";")}
    assert {k["at"] for k in lane["keyframes"]} <= frames  # a map key at every key of the lane


@needs_melt
def test_melt_shows_the_exact_curve_frame_at_every_frame_of_a_lane(tmp_path):
    """The probe over all frames: counter video, frame n has luma 2n + 8."""
    import math

    from mcp_kdenlive.audio_analysis.decode import tool
    from mcp_kdenlive.preview import render_video
    src = counter(tmp_path / "media")
    lane = ramp(LEAD_LANE[0], FPS, transition=LEAD_LANE[1])
    s = {"tracks": TRACKS, "frame_size": [64, 36], "clips": [dict(clip(source=src, animate=[lane]), duration=100)]}
    plain = {"tracks": TRACKS, "frame_size": [64, 36], "clips": [dict(clip(source=src), duration=100)]}

    def lumas(spec, name):
        video = tmp_path / f"{name}.mp4"
        render_video(spec, video, FPS, frame_size=(64, 36), scale=1)
        raw = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", str(video), "-f", "rawvideo", "-pix_fmt", "gray",
                              "-"], check=True, capture_output=True, timeout=120).stdout
        return [p[8:28, 16:48].mean() for p in np.frombuffer(raw, dtype=np.uint8).reshape(-1, 36, 64)[:100]]
    cal = np.array(lumas(plain, "plain"))  # luma of source frame n, through the same render
    shown_frames = [int(np.argmin(abs(cal - v))) for v in lumas(s, "lane")]
    pics = shown_frames
    exact = compile_remap({"speed": lane, "in": 0}, 100, FPS).source
    wrong = {f: (shown_frames[f], math.floor(exact[f] + 1e-6)) for f in range(len(pics))
             if shown_frames[f] != math.floor(exact[f] + 1e-6)}
    assert not wrong, wrong
