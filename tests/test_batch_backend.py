"""KdenliveBackend over scriptBatch (task 17): round trips, failures mapped to operations, rollback."""

from __future__ import annotations

import copy

from mcp_kdenlive.edit import apply_edit, describe
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend

from fake_kdenlive import FakeClient, FakeClientWithUndoGroup

FPS = 25


def many_clips(n: int = 20) -> dict:
    """n clips, each an insert, an animation and an effect: 3 * n operations, n source files."""
    blur = {"id": "soft", "effect": "blur", "params": {"radius": 2}}
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": f"c{i}", "source": f"C:/media/c{i}.mp4", "track": "V1", "start": i * 30, "duration": 25,
                       "in": i, "effects": [dict(blur)],
                       "animate": [{"property": "x", "from": 0, "to": 50, "duration": 10, "ease": "none"}]}
                      for i in range(n)],
            "markers": []}


def fresh(tmp_path, cls=FakeClientWithUndoGroup, **kwargs):
    client = cls(project_path=tmp_path / "film.kdenlive", **kwargs)
    client.add_track("V1", False)
    client.undo_stack.clear()
    backend = KdenliveBackend(client, has_audio=lambda s: s in client.audio_sources)
    return client, backend


def state(client):
    return copy.deepcopy((client.tracks, client.clips, client.effects, client.guides, client.undo_stack))


def test_sixty_operations_in_three_round_trips_and_describe_in_two(tmp_path, kd_transport):
    client, backend = fresh(tmp_path)
    start = client.round_trips
    result = apply_edit(backend, many_clips(20), FPS)
    assert result.ok and len(result.operations) == 60, result.problems
    trips = client.round_trips - start
    start = client.round_trips
    described = describe(backend)
    reads = client.round_trips - start
    if kd_transport == "batch":
        assert trips <= 3, trips  # snapshot (2, the files imported with the first) + the apply batch
        assert reads <= 2, reads
        assert len(client.undo_stack) == 1 and backend.last_undo_steps == 1
    else:
        assert trips > 60 and reads > 20  # one call at a time
    assert [c["id"] for c in described["clips"]] == [f"c{i}" for i in range(20)]
    assert all(c["in"] == int(c["id"][1:]) and c["duration"] == 25 for c in described["clips"])


def test_a_failure_gives_the_same_problem_on_both_paths(tmp_path, kd_transport):
    """The problem text, its fix line and the operation it names do not depend on the transport."""
    client, backend = fresh(tmp_path)
    client.fail["add_clip_effect"] = lambda kid, eff, params: kid == max(client.clips) and eff != "qtblend"
    before = state(client)
    result = apply_edit(backend, many_clips(5), FPS)
    assert not result.ok and result.summary.endswith("nothing changed.")
    [problem] = result.problems
    assert problem.where.startswith("operation 15 of 15: add_effect('c4'"), problem.where
    assert "add_clip_effect" in problem.message and "D-Bus call failed" in problem.message
    assert problem.message.endswith("the 14 operation(s) before it were undone")
    assert state(client) == before


def test_both_paths_report_identical_problems(tmp_path, kd_transport):
    if kd_transport == "single":  # the test runs both transports itself
        return
    out = []
    for transport in ("batch", "single"):
        client = FakeClientWithUndoGroup(project_path=tmp_path / transport / "film.kdenlive")
        client.add_track("V1", False)
        backend = KdenliveBackend(client, transport=transport)
        apply_edit(backend, many_clips(3), FPS)
        real = client.move_clip
        client.move_clip = lambda kid, tid, pos: True if pos == 61 else real(kid, tid, pos)  # says yes, does nothing
        spec = many_clips(3)
        spec["clips"][2]["start"] = 61
        result = apply_edit(KdenliveBackend(client, transport=transport), spec, FPS)
        out.append([(p.code, p.where, p.message, p.fix) for p in result.problems])
    assert out[0] == out[1] and "did not take effect" in out[0][0][2]


def test_a_batch_without_an_answer_is_partly_changed(tmp_path, kd_transport):
    """The batch ran but its reply was lost (a timeout): what changed is not known."""
    if kd_transport == "single":
        return
    client, backend = fresh(tmp_path)
    real = client.batch

    def lost(calls, label=None, stop_on_error=True):
        reply = real(calls, label=label, stop_on_error=stop_on_error)
        if label or any(c.get("method") == "scriptEndUndoGroup" for c in calls if isinstance(c, dict)):
            raise RuntimeError("scriptBatch failed (exit 1): timeout")
        return reply
    client.batch = lost
    result = apply_edit(backend, many_clips(3), FPS)
    [problem] = result.problems
    assert "PARTLY CHANGED" in result.summary and "rollback failed" in problem.message
    assert "timeout" in problem.message and "Edit > Undo" in problem.fix


def test_sound_on_a_new_clip_waits_for_its_sound_part_inside_one_undo_group(tmp_path, kd_transport):
    client, backend = fresh(tmp_path, audio_sources={"C:/media/talk.mp4"})
    client.add_track("A1", True)
    client.undo_stack.clear()
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": "talk", "source": "C:/media/talk.mp4", "track": "V1", "start": 0, "duration": 50,
                       "volume": -6, "fade_in": 5}]}
    start = client.round_trips
    result = apply_edit(backend, spec, FPS)
    assert result.ok, result.problems
    [sound] = backend.partners["talk"]
    assert client.effects[sound]["volume"]["level"] == "-6.0" and client.effects[sound]["fadein"]["out"] == 5
    assert len(client.undo_stack) == 1  # still one undo step
    if kd_transport == "batch":
        # 1 read (an empty timeline), the imports in the apply's undo group (E24), the insert batch, the sound batch
        assert client.round_trips - start == 4
        assert client.groups == [("begin", "apply_edit"), ("end", "")]
    talk = next(c for c in describe(KdenliveBackend(client))["clips"] if c["id"] == "talk")
    assert talk["volume"] == -6 and talk["fade_in"] == 5


def test_tracks_made_in_the_same_batch_are_referenced(tmp_path, kd_transport):
    client = FakeClientWithUndoGroup(project_path=tmp_path / "film.kdenlive")
    backend = KdenliveBackend(client)
    spec = many_clips(2)
    spec["tracks"].append({"id": "V2", "kind": "video"})
    spec["clips"][1]["track"] = "V2"
    start = client.round_trips
    assert apply_edit(backend, spec, FPS).ok
    if kd_transport == "batch":
        assert client.round_trips - start == 3  # 1 read (an empty timeline), the imports (E24), the apply batch
    assert {c["id"]: c["track"] for c in describe(backend)["clips"]} == {"c0": "V1", "c1": "V2"}


def test_volume_changes_one_volume_effect_and_undo_brings_it_back(tmp_path, kd_transport):
    """Live row 31: set_clip_volume appended a volume effect per call and get_clip_volume read the first,
    so after undo_last_apply the reading stayed at an older -6 dB."""
    client, backend = fresh(tmp_path, audio_sources={"C:/media/talk.mp4"})
    client.add_track("A1", True)
    clip = {"id": "talk", "source": "C:/media/talk.mp4", "track": "V1", "start": 0, "duration": 50}
    spec = lambda **sound: {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],  # noqa: E731
                            "clips": [dict(clip, **sound)]}
    assert apply_edit(backend, spec(volume=-6), FPS).ok
    [sound] = backend.partners["talk"]
    assert apply_edit(KdenliveBackend(client), spec(volume=0), FPS).ok
    assert client.get_clip_volume(sound) == 0
    backend = KdenliveBackend(client)
    assert apply_edit(backend, spec(volume=-6), FPS).ok and client.get_clip_volume(sound) == -6
    backend.undo_last_apply()
    assert client.get_clip_volume(sound) == 0
    assert client.get_clip_effect_ids(sound).count("volume") == 1


def test_connect_answers_dialogs_first_and_save_falls_back_to_save_as(tmp_path):
    from mcp_kdenlive.edit.backend import BackendError
    from mcp_kdenlive.edit.kdenlive_backend import save
    order = []
    client = FakeClient(project_path="")
    real = client.get_version
    client.get_version = lambda: order.append("version") or real()
    backend = KdenliveBackend.connect(client, dismiss=lambda: order.append("dismiss") or [{"title": "File Recovery",
                                                                                          "pressed": "No"}])
    assert order[0] == "dismiss" and backend.dismissed[0]["pressed"] == "No"
    assert KdenliveBackend.connect(client).dismissed == []  # the default (replaced in tests by conftest)

    client.save_project = lambda: bool(client.project_path)  # the real client: False when untitled
    client.save_project_as = lambda path: setattr(client, "project_path", path) or True
    try:
        save(client)
        raise AssertionError("an untitled project without a path must not pass")
    except BackendError as exc:
        assert "untitled" in str(exc)
    target = tmp_path / "smoke" / "film.kdenlive"
    assert save(client, target) == str(target) and client.get_project_path() == str(target)
    assert save(client) == str(target)


SAME_PARAM = [  # a, b, same  (live rows 26 and 44)
    ("0.740104", "10=0.740104", True), ("0.5", "0=0.5;10=0.5", True), ("0.5", "0=0.5;10=0.6", False),
    ("0g=0.0001;10=1.500926", "0g=0.0001;10=1.50093", True), ("0g=0;10=1", "0=0;10=1", False),
    ("0=0;10=1", "0=0;12=1", False), ("1.500926", "1.50093", True), ("1.5", "1.51", False),
    ("0 0 1920 1080 1", "0=0 0 1920 1080 1", True), ("#00000000", "#00000000", True), ("a", "b", False),
    ("0", "0.0000001", True), (None, "0", False), (None, None, True),
]


def test_same_param_reads_constant_keys_as_the_value_and_six_digits_as_equal():
    from mcp_kdenlive.edit.animate import same_param
    for a, b, same in SAME_PARAM:
        assert same_param(a, b) is same and same_param(b, a) is same, (a, b)


def test_the_fake_writes_effect_parameters_as_kdenlive_does_and_same_param_accepts_them(tmp_path, kd_transport):
    """Rows 26 and 44: with one keyed parameter, Kdenlive keys every parameter and keeps 6 digits."""
    from mcp_kdenlive.edit.animate import same_param
    from mcp_kdenlive.edit.effects import canonical_effects
    client, backend = fresh(tmp_path)
    iris = [{"id": "iris", "effect": "mask", "params": {"shape": "circle", "cx": 1421, "cy": 302, "r": 2881},
             "animate": [{"property": "r", "from": 0, "to": 2881, "duration": 10, "ease": "power2.in"}]}]
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 100,
                       "effects": iris}]}
    assert apply_edit(backend, spec, FPS).ok
    kid = backend._kid["a"]
    [entry], _ = canonical_effects(iris, FPS, 100, (1920, 1080))
    live = client.effects[kid][entry["mlt"]["kdenlive"]]
    want = entry["mlt"]["properties"]
    assert any(live[k] != v for k, v in want.items())  # the strings differ, as live
    assert all(same_param(live[k], v) for k, v in want.items()), {k: (live[k], v) for k, v in want.items()}
    moved = copy.deepcopy(spec)
    moved["clips"][0]["effects"][0]["params"]["cx"] = 960
    again = KdenliveBackend(client)
    assert apply_edit(again, moved, FPS).ok
    assert [c[1][1:3] for c in again.calls if c[0] == "set_effect_param"] == [(entry["mlt"]["kdenlive"], "Position X")]


def _two(**b):
    clip_b = {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 100, "duration": 50, "in": 0, **b}
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 100}, clip_b]}


def test_an_in_point_that_changes_with_a_move_or_a_mix_is_slipped_and_keeps_hand_made_effects(tmp_path,
                                                                                         kd_transport):
    """E3: slip plus read-back (fork 1ba160fad1 keeps a slipped in point); the clip is never deleted and
    inserted again, so an effect a person added by hand stays."""
    for n, change in enumerate(({"in": 20, "start": 120}, {"in": 40, "mix": {"duration": 12, "type": "dissolve"}})):
        client, backend = fresh(tmp_path / str(n))
        assert apply_edit(backend, _two(), FPS).ok
        kid = backend._kid["b"]
        client.add_clip_effect(kid, "sepia", {})  # by hand in Kdenlive
        result = apply_edit(KdenliveBackend(client), _two(**change), FPS)
        assert result.ok, result.problems
        kinds = [op.kind for op in result.operations]
        assert "delete_clip" not in kinds and "insert_clip" not in kinds and "trim_clip" in kinds, kinds
        assert kid in client.clips and "sepia" in client.effects[kid]
        b = next(c for c in describe(KdenliveBackend(client))["clips"] if c["id"] == "b")
        assert b["in"] == change["in"] and b["start"] == change.get("start", 100), b


def test_an_in_point_alone_is_slipped_and_read_back(tmp_path, kd_transport):
    client, backend = fresh(tmp_path)
    assert apply_edit(backend, _two(), FPS).ok
    result = apply_edit(KdenliveBackend(client), _two(**{"in": 20}), FPS)
    assert [op.kind for op in result.operations] == ["trim_clip"] and not result.notes
    assert next(c for c in describe(KdenliveBackend(client))["clips"] if c["id"] == "b")["in"] == 20


def test_an_old_build_that_loses_the_in_point_is_caught_and_rolled_back(tmp_path, kd_transport):
    """A build before fork 1ba160fad1 lost a slipped in point on a move: the move's check reads the in point
    back, so the apply fails and rolls back instead of passing silently."""
    client, backend = fresh(tmp_path)
    client.lose_slipped_in = True
    assert apply_edit(backend, _two(), FPS).ok
    before = state(client)
    result = apply_edit(KdenliveBackend(client), _two(**{"in": 20, "start": 120}), FPS)
    assert not result.ok and "move_clip" in result.problems[0].message
    assert "'in': 20" in result.problems[0].message and "'in': 0" in result.problems[0].message
    assert state(client) == before


def _six(volume_of_c2=-6):
    return {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": f"c{i}", "source": f"C:/media/c{i}.mp4", "track": "V1", "start": i * 30, "duration": 25,
                       "volume": volume_of_c2 if i == 2 else -6} for i in range(6)]}


def test_an_apply_that_pushed_no_undo_step_says_so_and_undo_refuses(tmp_path, kd_transport):
    """E1 repro: a change Kdenlive records nothing for must not make undo_last_apply undo the apply before it."""
    from mcp_kdenlive.edit.backend import BackendError
    client, backend = fresh(tmp_path)
    assert apply_edit(backend, _six(), FPS).ok
    stack = dict(client.effects)

    def silent(clip_id, dB):  # as set_clip_volume on an existing effect before fork a7fa090d86: no undo step
        client.effects[clip_id]["volume"]["level"] = str(dB)
        return True
    client.set_clip_volume = silent
    backend = KdenliveBackend(client)
    result = apply_edit(backend, _six(-12), FPS)
    assert result.ok and backend.last_undo_steps == 0
    assert "NO undo step" in result.summary and "set_sound" in result.summary and "one undo step" not in result.summary
    try:
        backend.undo_last_apply()
        raise AssertionError("undo_last_apply undid a step that was not its own")
    except BackendError as exc:
        assert exc.problem.code == "undo_refused" and "made no undo step" in exc.problem.message
        assert exc.problem.fix == "Undo in Kdenlive by hand (Edit > Undo), or apply the earlier spec again."
    assert len(client.clips) == 6 and set(client.effects) == set(stack)


def test_undo_refuses_after_a_change_made_by_the_person(tmp_path, kd_transport):
    from mcp_kdenlive.edit.backend import BackendError
    client, backend = fresh(tmp_path)
    assert apply_edit(backend, many_clips(3), FPS).ok and backend.last_undo_steps == 1
    client.add_clip_effect(max(client.clips), "sepia", {})  # in Kdenlive, by hand: one undo step
    try:
        backend.undo_last_apply()
        raise AssertionError("undo_last_apply undid the person's change")
    except BackendError as exc:
        assert "not 1 as right after the last apply" in exc.problem.message
    assert len(client.clips) == 3 and "sepia" in client.effects[max(client.clips)]
    client.undo(len(client.undo_stack) - 1)  # the person undoes their own change: the apply is on top again
    assert backend.undo_last_apply() == 1 and not client.clips


def test_the_imports_are_in_the_apply_undo_group(tmp_path, kd_transport):
    """E24, LIVE_TEST row 1: Kdenlive makes an undo step per imported file. The apply opens its undo
    group before the imports, so one undo takes back the clips and the new bin clips together."""
    client, backend = fresh(tmp_path)
    client.import_undo_steps = 1
    start = len(client.undo_stack)
    result = apply_edit(backend, many_clips(3), FPS)
    assert result.ok and len(client.undo_stack) - start == 1 and client.groups == [("begin", "apply_edit"), ("end", "")]
    assert backend.last_undo_steps == 1 and backend.last_import_steps == 0 and "one undo step" in result.summary
    assert backend.undo_last_apply() == 1 and not client.clips and not client.bin and len(client.undo_stack) == start
    assert apply_edit(backend, many_clips(3), FPS).ok and len(client.bin) == 3  # imported again, not stale ids
    moved = dict(many_clips(3), clips=[dict(c, start=c["start"] + 100) for c in many_clips(3)["clips"]])
    before = len(client.groups)
    assert apply_edit(KdenliveBackend(client), moved, FPS).ok and len(client.groups) == before + 2  # one group
    assert len(client.bin) == 3  # files on the timeline are not imported again


def test_an_apply_that_stops_before_it_begins_closes_the_import_group(tmp_path, kd_transport):
    client, backend = fresh(tmp_path)
    client.import_undo_steps = 1
    spec = many_clips(2)
    spec["clips"][1]["start"] = 0  # overlaps c0: refused by validate, after the read that imported
    result = apply_edit(backend, spec, FPS)
    assert not result.ok and client.groups == [("begin", "apply_edit"), ("end", "")]
    assert len(client.undo_stack) == 1 and len(client.bin) == 2 and backend._held_group is None


def test_a_rollback_takes_the_imports_back_too(tmp_path, kd_transport):
    client, backend = fresh(tmp_path)
    client.import_undo_steps = 1
    start = len(client.undo_stack)
    client.fail["add_clip_effect"] = lambda *a: True
    assert not apply_edit(backend, many_clips(2), FPS).ok
    assert not client.clips and not client.bin and len(client.undo_stack) == start
    del client.fail["add_clip_effect"]
    assert apply_edit(backend, many_clips(2), FPS).ok and len(client.clips) == 2


def test_without_an_undo_group_the_import_steps_are_counted_and_undone(tmp_path, kd_transport):
    """A client without begin_undo_group: the summary counts the import steps truthfully and
    undo_last_apply takes them back with the apply."""
    client, backend = fresh(tmp_path, cls=FakeClient)
    client.import_undo_steps = 1
    start = len(client.undo_stack)
    result = apply_edit(backend, many_clips(3), FPS)
    steps = len(client.undo_stack) - start
    assert result.ok and backend.last_import_steps == 3 and backend.last_undo_steps == steps
    assert "made 3 more undo step(s)" in result.summary
    assert backend.undo_last_apply() == steps and not client.clips and not client.bin
    assert len(client.undo_stack) == start


def test_the_batch_reads_the_undo_index_around_its_group_without_a_round_trip(tmp_path, kd_transport):
    if kd_transport == "single":
        return
    client, backend = fresh(tmp_path)
    start = client.round_trips
    assert apply_edit(backend, many_clips(20), FPS).ok
    assert client.round_trips - start <= 3 and backend._last_apply["after"] == 1 and backend.last_undo_steps == 1
    assert client.groups == [("begin", "apply_edit"), ("end", "")]


def test_no_undo_group_for_an_apply_without_undoable_changes(tmp_path, kd_transport):
    """Opening a group drops the person's redo history even when it stays empty (contract 4)."""
    client, backend = fresh(tmp_path)
    assert apply_edit(backend, many_clips(2), FPS).ok
    groups = len(client.groups)
    spec = many_clips(2)
    spec["clips"][0]["from"] = {"kind": "shot", "ref": "a1"}
    again = KdenliveBackend(client)
    result = apply_edit(again, spec, FPS)
    assert result.ok and [op.kind for op in result.operations] == ["set_note"]
    if kd_transport == "batch":
        assert len(client.groups) == groups  # no group opened
    assert "NO undo step" in result.summary


def test_without_get_undo_state_the_counted_steps_are_used(tmp_path, kd_transport):
    client, backend = fresh(tmp_path)
    client.get_undo_state = None
    assert apply_edit(backend, many_clips(2), FPS).ok and backend.last_undo_steps == 1
    assert backend.undo_last_apply() == 1 and not client.clips


def test_describe_lists_sound_parts_and_applies_back_to_no_changes(tmp_path, kd_transport):
    """Question a: 20 clips with sound describe as 40 (each sound part as <clip>.audio with partner_of),
    and that output applied again is "No changes" (the planner skips partner_of clips)."""
    sources = {f"C:/media/s{i}.mp4" for i in range(20)}
    client, backend = fresh(tmp_path, audio_sources=sources)
    client.add_track("A1", True)
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": f"s{i}", "source": f"C:/media/s{i}.mp4", "track": "V1", "start": i * 30,
                       "duration": 25, "volume": -3} for i in range(20)]}
    assert apply_edit(backend, spec, FPS).ok
    out = describe(KdenliveBackend(client))
    assert len(out["clips"]) == 40 and sum(1 for c in out["clips"] if c.get("partner_of")) == 20
    again = apply_edit(KdenliveBackend(client), out, FPS)
    assert again.ok and again.operations == [] and again.summary.startswith("No changes")
