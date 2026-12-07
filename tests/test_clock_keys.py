"""E10: keys with clock or SMPTE times (a reopened project) compare and convert as frames."""

from __future__ import annotations

import pytest

from mcp_kdenlive.edit import apply_edit, describe
from mcp_kdenlive.edit.animate import frame_keys, is_keyframed, key_frame, param_keys, same_param, shift_keyframes, \
    static_value
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend

from fake_kdenlive import FakeClientWithNotes, _clock

FPS = 25


@pytest.mark.parametrize("fps", [25, 24, 30, 50, 60, 24000 / 1001, 30000 / 1001, 60000 / 1001])
def test_a_clock_time_as_mlt_writes_it_reads_back_as_the_same_frame(fps):
    for frame in list(range(0, 400)) + [1799, 1800, 1801, 53999, 54000, 90001, 107892, 215784]:
        text = _clock(frame, fps)
        assert key_frame(text, fps) == frame, (frame, text)


def test_key_times_in_every_form():
    assert key_frame("10") == 10 and key_frame("-5") == -5
    assert key_frame("00:00:00.400", 25) == 10 and key_frame("00:00:00,400", 25) == 10
    assert key_frame("01:02.000", 25) == 1550  # MM:SS.mmm
    assert key_frame("00:00:01:05", 25) == 30 and key_frame("00:00:01;05", 30000 / 1001) == 35  # SMPTE
    assert key_frame("00:00:00.400") is None  # a time needs the frame rate
    assert is_keyframed("00:00:00.000=0;00:00:00.400~=0.5") and is_keyframed("00:00:00:10|=1")
    assert not is_keyframed("1.5=2") and not is_keyframed("00:00:01.000") and not is_keyframed("0 0 1920 1080 1")


def test_a_reopened_key_string_equals_the_frame_keys_at_the_project_fps():
    frames = "0=0;10~=0.5;75=1"
    clock = "00:00:00.000=0;00:00:00.400~=0.5;00:00:03.000=1"
    assert same_param(clock, frames, fps=FPS) and same_param(frames, clock, fps=FPS)
    assert not same_param(clock, frames)  # without fps a time is not a frame
    assert not same_param(clock, "0=0;11~=0.5;75=1", fps=FPS)  # one key a frame off
    assert not same_param(clock.replace("~", "|"), frames, fps=FPS)  # another ease
    assert param_keys(clock, FPS) == [(0, "", "0"), (10, "~", "0.5"), (75, "", "1")] and param_keys(clock) is None
    assert frame_keys(clock, FPS) == frames and frame_keys("0.5", FPS) == "0.5"
    assert static_value("00:00:00.000=0.74;00:00:02.000=0.740001") == "0.74"  # constant keys need no fps
    assert same_param("00:00:00.400=0.740104", "0.740104")
    assert shift_keyframes(clock, 5) == clock  # never shifted as if it were a frame number
    assert shift_keyframes("0=0;-1=1", 5) == "5=0;-1=1"


SPEC = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [
    {"id": "shot", "source": "C:/media/shot1.mp4", "track": "V1", "start": 0, "duration": "3s",
     "effects": [{"id": "soft", "effect": "blur", "params": {"radius": 0},
                  "animate": [{"property": "radius", "from": 8, "to": 0, "duration": "0.4s", "ease": "power2.out"}]},
                 {"id": "lens", "effect": "brightness", "params": {"level": 1.2}}]}]}


def test_after_a_reopen_describe_is_the_same_and_the_spec_applies_with_no_change(tmp_path, kd_transport):
    client = FakeClientWithNotes(project_path=tmp_path / "film.kdenlive")
    backend = KdenliveBackend(client)
    assert apply_edit(backend, SPEC, FPS).ok
    before = describe(backend)
    live = {(k, e, n): v for k, fx in client.effects.items() for e, ps in fx.items() for n, v in ps.items()
            if is_keyframed(v)}
    assert live, "the fake holds keyed params"
    client.reopen()
    reread = {(k, e, n): client.get_effect_param(k, e, n) for (k, e, n) in live}
    assert all(":" in v.split("=")[0] for v in reread.values()), reread  # clock times now
    assert all(same_param(reread[x], live[x], fps=FPS) for x in live)
    fresh = KdenliveBackend(client)
    assert describe(fresh) == before
    again = apply_edit(fresh, SPEC, FPS)
    assert again.ok and not again.operations, again.summary
