"""The fake follows the fork on keys and mixes (live_keys.py).

- ``set_effect_param`` keeps the keyed parameters of an effect at the same frames: the other parameters first
  lose the keys that only repeat their value, then every frame any parameter has gets a key in all of them.
- ``set_mix_duration`` refuses a duration the footage does not allow and changes nothing.
"""

from __future__ import annotations

from mcp_kdenlive.edit.animate import param_keys

from fake_kdenlive import FakeClient


def frames(value: str) -> list[int]:
    return [f for f, _, _ in param_keys(value)]


def keyed_clip(rect: str, rotation: str) -> tuple[FakeClient, int]:
    client = FakeClient()
    tid = client.add_track("V1", False)
    bid = client.import_media(["clip.mp4"])[0]
    cid = client.insert_clip(bid, tid, 0)
    assert client.add_clip_effect(cid, "qtblend", {"rect": rect, "rotation": rotation})
    return client, cid


def test_a_new_motion_drops_the_repeated_keys_of_the_other_parameters():
    # first apply: motion keys at 0 and 30, rotation keyed there to match (a constant value)
    client, cid = keyed_clip("0=0 0 1920 1080 1;30=400 0 1920 1080 1", "0=0;30=0")
    # second apply: motion keys at 0 and 99
    assert client.set_effect_param(cid, "qtblend", "rect", "0=0 0 1920 1080 1;99=400 0 1920 1080 1")
    fx = client.effects[cid]["qtblend"]
    assert frames(fx["rect"]) == [0, 99]
    assert frames(fx["rotation"]) == [0, 99]


def test_keys_that_carry_motion_stay_and_every_parameter_gets_their_frames():
    client, cid = keyed_clip("0=0 0 1920 1080 1;30=400 0 1920 1080 1", "0=0;30=90")
    assert client.set_effect_param(cid, "qtblend", "rect", "0=0 0 1920 1080 1;99=400 0 1920 1080 1")
    fx = client.effects[cid]["qtblend"]
    assert frames(fx["rotation"]) == [0, 30, 99]
    assert frames(fx["rect"]) == [0, 30, 99]
    at30 = dict((f, t) for f, _, t in param_keys(fx["rect"]))[30]
    assert abs(float(at30.split()[0]) - 400 * 30 / 99) < 1e-3  # the motion's own value at frame 30
    assert dict((f, t) for f, _, t in param_keys(fx["rotation"]))[99] == "90"  # held after its last key


def test_a_mix_duration_the_footage_does_not_allow_is_refused_and_changes_nothing():
    client = FakeClient(default_length=200)
    tid = client.add_track("V1", False)
    bid = client.import_media(["clip.mp4"])[0]
    a = client.insert_clip(bid, tid, 0, 0, 149)      # 50 spare frames after its out point
    b = client.insert_clip(bid, tid, 150, 10, 159)   # 10 spare frames before its in point
    assert client.add_mix(a, b, 20)
    undo = len(client.undo_stack)
    assert client.set_mix_duration(b, 30) is False   # asks 15 before the cut, where 10 are spare
    assert client.get_mix_params(b)["duration"] == 20 and len(client.undo_stack) == undo
    assert client.set_mix_duration(b, 16) is True
    assert client.get_mix_params(b)["duration"] == 16 and len(client.undo_stack) > undo
