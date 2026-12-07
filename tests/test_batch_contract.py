"""The scriptBatch contract (scripting 3) as a table: the shared matcher and the fake's ``batch``
must give what the fork's ``scriptapi_batch.cpp`` gives, so the batch path and the fake cannot drift."""

from __future__ import annotations

import pytest

from fake_kdenlive import FakeClient, FakeClientWithUndoGroup
from mcp_kdenlive.edit import kdenlive_calls as K

MATCHES = [  # got, want, match
    (25, "25", True), ("25", 25, True), (25.0, 25, True), ("25.0", 25, True), ("x", 25, False),
    (True, "true", True), ("true", True, True), (False, "false", True), (True, 1, False), (1, True, False),
    ("", False, False), ("abc", "abc", True), (None, None, True), (None, "", False),
    ({"a": 1, "b": 2}, {"a": "1"}, True), ({"a": 1}, {"a": 1, "b": 2}, False), ({"a": {"x": 1, "y": 2}}, {"a": {"x": 1}}, True),
    ([1, 2], ["1", "2"], True), ([1, 2], [1], False), (K.MISSING, None, False), (K.MISSING, "", False),
    (-1, "-1", True), (1.5, "1.5", True), (1.500926, "1.50093", False),
]


@pytest.mark.parametrize("got,want,ok", MATCHES)
def test_loose_equality_and_subset_match(got, want, ok):
    assert K.matches(got, want) is ok


EXPECTS = [  # expect, value, error or None
    ({"not": [-1, False, ""]}, 12, None),
    ({"not": [-1, False, ""]}, "-1", "expect failed: got \"-1\""),
    ({"not": [-1, False, ""]}, "false", "expect failed: got \"false\""),
    ({"equals": True}, "true", None),
    ({"equals": 0.7}, "0.5", "expect failed: wanted 0.7, got \"0.5\""),
    ({"equals": {"position": 10}}, {"position": "10", "duration": 5}, None),
    ({"key": "duration", "equals": 13}, {"duration": 13, "clipId": 4}, None),
    ({"key": "duration", "not": [0]}, {"clipId": 4}, None),  # a missing key is null: matches nothing
    ({"index": 1, "equals": "b"}, ["a", "b"], None),
    ({"index": -1, "equals": "b"}, ["a", "b"], "expect failed: wanted \"b\", got null"),  # no negative index here
    ({"not": [1], "equals": 2}, 1, "expect failed: got 1"),  # not is checked first
]


@pytest.mark.parametrize("expect,value,error", EXPECTS)
def test_expect(expect, value, error):
    assert K.expect_error(expect, value) == error


def test_references_index_before_key_last_item_and_inside_lists():
    results = [{"method": "m", "ok": True, "value": [{"id": 5}, {"id": "7"}]},
               {"method": "n", "ok": False, "error": "boom"}]
    assert K.resolve(K.ref(0, key="id", item=-1), results, 2) == "7"
    assert K.resolve([K.ref(0, key="id", item=0), 3], results, 2) == [5, 3]
    for bad, why in ((K.ref(0, item=2), "index 2 is not in the result"), (K.ref(0, key="x"), 'no key "x"'),
                     (K.ref(1), r"call 1 \(n\) failed: boom"), (K.ref(2), "does not name an earlier call")):
        with pytest.raises(K.RefError, match=why):
            K.resolve(bad, results, 2)


def test_conversion_text_forms_and_reference_values():
    assert K.convert("5", "int", False) == 5 and K.convert("true", "bool", False) is True
    assert K.convert(5, "str", True) == "5" and K.convert("12", "int", True) == 12
    with pytest.raises(ValueError, match="expected an integer"):
        K.convert(2.5, "int", False)
    with pytest.raises(ValueError, match="expected true or false"):
        K.convert("yes", "bool", False)


def client(tmp_path, cls=FakeClient):
    c = cls(project_path=tmp_path / "p.kdenlive", audio_sources=())
    c.add_track("V1", False)
    bid = c.import_media(["C:/m/a.mp4"])[0]
    c.undo_stack.clear()
    return c, c.get_all_tracks_info()[0]["id"], bid


def test_fake_batch_runs_references_and_one_undo_step(tmp_path):
    c, tid, bid = client(tmp_path)
    before = c.round_trips
    r = c.batch([("scriptInsertClip", [f"{bid}/10/29", tid, 0], {"not": [-1]}),
                 ("scriptAddClipEffect", [K.ref(0), "brightness", ["level"], ["0.5"]], {"equals": True}),
                 ("scriptGetTimelineClipInfo", [K.ref(0)], {"equals": {"in": 10, "duration": 20}}),
                 ("scriptGetEffectParam", [K.ref(0), "brightness", "level"], {"equals": 0.5})], label="probe")
    assert r.ok and not r.rolled_back and c.round_trips == before + 1
    kid = r.values()[0]
    assert c.clips[kid]["in"] == 10 and len(c.undo_stack) == 1
    c.undo(1)
    assert kid not in c.clips


def test_fake_batch_wrong_expect_rolls_back_and_refuses_undo_in_a_group(tmp_path):
    c, tid, bid = client(tmp_path)
    r = c.batch([("scriptInsertClip", [bid, tid, 0], {"not": [-1]}),
                 ("scriptGetTimelineClipInfo", [K.ref(0)], {"key": "position", "equals": 99})], label="probe")
    assert not r.ok and r.rolled_back and not c.clips and not c.undo_stack
    assert r[1]["error"] == "expect failed: wanted 99, got 0" and r[1]["value"]["position"] == 0
    r = c.batch([("scriptUndo", [1])], label="x")
    assert r[0]["error"] == "not allowed inside an undo group"
    r = c.batch([("scriptGetTimelineClipInfo", [-5]), ("scriptGetTimelineClipInfo", [K.ref(0, key="id")]),
                 ("scriptNoSuch", []), ("scriptMoveClip", [1, 2]), ("scriptMoveClip", ["x", 1, 1])],
                stop_on_error=False)
    assert [x["ok"] for x in r] == [True, False, False, False, False] and not r.ok
    assert 'no key "id"' in r[1]["error"] and r[2]["error"] == "no such method"
    assert r[3]["error"] == "wrong number of arguments (2)" and r[4]["arg"] == 0


def test_fake_batch_keeps_a_caller_group_open(tmp_path):
    c, tid, bid = client(tmp_path, FakeClientWithUndoGroup)
    r = c.batch([("scriptBeginUndoGroup", ["apply"]), ("scriptInsertClip", [bid, tid, 0])])
    assert r.ok and c._group_start is not None
    c.batch([("scriptInsertClip", [bid, tid, 3000]), ("scriptEndUndoGroup", [])])
    assert len(c.undo_stack) == 1 and len(c.clips) == 2
