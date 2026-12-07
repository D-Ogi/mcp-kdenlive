"""KdenliveBackend against FakeClient: same results as MemoryBackend, identity, undo, errors."""

from __future__ import annotations

import copy
import json

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend

from fake_kdenlive import FakeClient, FakeClientWithNotes, FakeClientWithUndoGroup

FPS = 25
CONTEXT = {"bpm": 120, "beat_offset": "0s"}


def worked_example() -> dict:
    """The SKILL.md worked example."""
    return {
        "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
        "clips": [
            {"id": "song", "source": "C:/media/song.wav", "track": "A1", "start": 0, "duration": "10s"},
            {"id": "shot1", "source": "C:/media/shot1.mp4", "track": "V1", "start": "beat:0", "duration": "4s"},
            {"id": "shot2", "source": "C:/media/shot2.mp4", "track": "V1", "start": "beat:8", "duration": "3s"},
            {"id": "shot3", "source": "C:/media/shot3.mp4", "track": "V1", "start": "beat:14", "duration": "3s"},
            {"id": "title", "source": "C:/media/title.kdenlivetitle", "track": "V2", "start": "beat:2",
             "duration": "3s", "animate": [
                 {"property": "opacity", "keyframes": [
                     {"at": 0, "value": 0}, {"at": "0.4s", "value": 1, "ease": "power2.out"},
                     {"at": "2.6s", "value": 1}, {"at": "3s", "value": 0, "ease": "power2.in"}]},
                 {"property": "y", "from": 80, "to": 0, "duration": "0.4s", "ease": "power2.out"}]},
        ],
        "markers": [{"at": "beat:8", "label": "drop", "color": "Red"}],
    }


def live(tmp_path, client_cls=FakeClient, **kwargs):
    client = client_cls(project_path=tmp_path / "film.kdenlive", **kwargs)
    return client, KdenliveBackend(client, has_audio=lambda source: source in client.audio_sources)


def state(client):
    return copy.deepcopy((client.tracks, client.clips, client.effects, client.guides))


def test_worked_example_describes_like_memory_backend(tmp_path):
    memory = MemoryBackend(fps=FPS)
    assert apply_edit(memory, worked_example(), FPS, CONTEXT).ok
    client, backend = live(tmp_path)
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    assert result.ok, result.problems
    assert describe(backend) == describe(memory)
    assert backend.identity == "sidecar"
    assert (tmp_path / "film.kdenlive.agent.json").exists()
    title = next(c for c in client.clips.values() if client.bin[c["binId"]]["url"].endswith("title.kdenlivetitle"))
    params = client.effects[title["id"]]["qtblend"]
    assert params["rect"].startswith("0h=0 80 1920 1080 0;")
    assert client.guides[100] == {"frame": 100, "comment": "drop", "category": 5}


def test_clip_notes_path_gives_the_same_describe(tmp_path):
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, worked_example(), FPS, CONTEXT)
    client, backend = live(tmp_path, FakeClientWithNotes)
    assert apply_edit(backend, worked_example(), FPS, CONTEXT).ok
    assert backend.identity == "clip notes"
    assert describe(KdenliveBackend(client)) == describe(memory)  # a fresh backend reads the notes back
    assert not (tmp_path / "film.kdenlive.agent.json").exists()


def test_second_apply_makes_no_changing_calls(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    before = len(client.log)
    again = apply_edit(KdenliveBackend(client), worked_example(), FPS, CONTEXT)
    assert again.ok and again.operations == []
    assert len(client.log) == before


def test_client_error_mid_apply_leaves_the_timeline_as_it_was(tmp_path):
    client, backend = live(tmp_path)
    client.fail["insert_clip"] = lambda bid, tid, pos: client.bin[bid.lstrip("AV")]["url"].endswith("shot2.mp4")
    before = state(client)
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    assert not result.ok
    [problem] = result.problems
    assert problem.code == "operation_failed"
    assert "insert_clip" in problem.message and "'shot2'" in problem.message and "D-Bus call failed" in problem.message
    assert problem.fix
    assert state(client) == before


def test_second_change_runs_only_the_difference_and_undo_last_apply(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    first = state(client)
    spec = worked_example()
    spec["clips"] = [c for c in spec["clips"] if c["id"] != "shot3"]
    next(c for c in spec["clips"] if c["id"] == "shot2")["duration"] = "6s"
    backend = KdenliveBackend(client)
    result = apply_edit(backend, spec, FPS, CONTEXT)
    assert [op.kind for op in result.operations] == ["delete_clip", "trim_clip"]
    shot2 = next(c for c in describe(backend)["clips"] if c["id"] == "shot2")
    assert shot2["duration"] == 150
    steps = backend.last_undo_steps
    assert steps >= (1 if backend.transport == "batch" else 2) and backend.undo_last_apply() == steps
    assert state(client) == first
    assert {c["id"] for c in describe(KdenliveBackend(client))["clips"]} >= {"shot2", "shot3"}


def test_sidecar_identity_survives_a_moved_clip_and_reports_a_deleted_one(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    by_url = {client.bin[c["binId"]]["url"].rsplit("/", 1)[-1]: c["id"] for c in client.clips.values()}
    client.move_clip(by_url["shot3.mp4"], client.clips[by_url["shot3.mp4"]]["trackId"], 500)  # by hand
    client.delete_timeline_clip(by_url["shot1.mp4"])  # by hand
    fresh = KdenliveBackend(client)
    clips = {c["id"]: c for c in describe(fresh)["clips"]}
    assert clips["shot3"]["start"] == 500 and clips["shot3"]["managed"]
    assert "shot1" not in clips
    report = fresh.identity_report()
    assert report["identity"] == "sidecar"
    assert [lost["id"] for lost in report["lost"]] == ["shot1"]
    assert report["rematched"] == []  # a moved clip keeps its Kdenlive id


def test_reinserted_clip_gets_a_new_id_and_is_matched_again(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    song = next(c for c in client.clips.values() if client.bin[c["binId"]]["url"].endswith("song.wav"))
    old_id, track, bid = song["id"], song["trackId"], song["binId"]
    client.delete_timeline_clip(old_id)
    new_id = client.insert_clip("A" + bid, track, 300)
    client.resize_clip(new_id, 250, True)
    assert new_id != old_id
    fresh = KdenliveBackend(client)
    clips = {c["id"]: c for c in describe(fresh)["clips"]}
    assert clips["song"]["managed"] and (clips["song"]["start"], clips["song"]["duration"]) == (300, 250)
    report = fresh.identity_report()
    assert report["lost"] == [] and [r["id"] for r in report["rematched"]] == ["song"]


def test_hand_made_clip_is_unmanaged(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    [bid] = client.import_media(["C:/media/extra.mp4"])
    v2 = next(t["id"] for t in client.tracks if t["name"] == "V2")
    kid = client.insert_clip(bid, v2, 400)
    clip = next(c for c in describe(KdenliveBackend(client))["clips"] if c["id"] == f"kdenlive:{kid}")
    assert clip["managed"] is False and clip["source"] == "C:/media/extra.mp4"


def test_video_with_sound_gets_a_grouped_audio_partner(tmp_path):
    client, backend = live(tmp_path, audio_sources={"C:/media/talk.mp4"})
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": "talk", "source": "C:/media/talk.mp4", "track": "V1", "start": 25, "duration": 50,
                       "in": 10}]}
    assert apply_edit(backend, spec, FPS).ok
    assert len(client.clips) == 2
    partner = backend.partners["talk"]
    assert len(partner) == 1 and client.clips[partner[0]]["position"] == 25
    assert client.clips[partner[0]]["in"] == 10 and client.clips[partner[0]]["duration"] == 50
    talk, sound = describe(KdenliveBackend(client))["clips"]
    assert (talk["id"], talk["start"], talk["in"], talk["duration"]) == ("talk", 25, 10, 50)
    assert (sound["id"], sound["track"], sound["start"], sound["partner_of"]) == ("talk.audio", "A1", 25, "talk")
    memory = MemoryBackend(fps=FPS, audio_sources={"C:/media/talk.mp4"})
    apply_edit(memory, spec, FPS)
    assert describe(KdenliveBackend(client)) == describe(memory)
    spec["clips"] = []
    assert apply_edit(KdenliveBackend(client), spec, FPS).ok
    assert client.clips == {}


def test_speed_keeps_the_timeline_duration(tmp_path):
    client, backend = live(tmp_path)
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "slow", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 100,
                       "speed": 0.5}]}
    assert apply_edit(backend, spec, FPS).ok
    [clip] = client.clips.values()
    assert clip["duration"] == 100 and clip["speed"] == 50.0
    [slow] = describe(KdenliveBackend(client))["clips"]
    assert slow["speed"] == 0.5 and slow["duration"] == 100
    assert apply_edit(KdenliveBackend(client), spec, FPS).operations == []



def test_in_point_is_a_source_frame_at_any_speed(tmp_path):
    """Kdenlive counts the in point in sped-up frames (live: in 10 reads 20 at 50 %); spec "in" is a source frame."""
    client, backend = live(tmp_path)
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "slow", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 100,
                       "in": 10, "speed": 0.5}]}
    assert apply_edit(backend, spec, FPS).ok
    [clip] = client.clips.values()
    assert clip["in"] == 20
    [slow] = describe(KdenliveBackend(client))["clips"]
    assert slow["in"] == 10
    assert apply_edit(KdenliveBackend(client), spec, FPS).operations == []
    spec["clips"][0]["in"] = 30
    assert apply_edit(KdenliveBackend(client), spec, FPS).ok
    [clip] = client.clips.values()
    assert clip["in"] == 60
    assert describe(KdenliveBackend(client))["clips"][0]["in"] == 30


def test_in_point_round_trip_at_uneven_speed(tmp_path):
    """Speed 1.5, in 11: Kdenlive holds 7, which maps back to 10; the second apply must change nothing."""
    client, backend = live(tmp_path)
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "fast", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 40,
                       "in": 11, "speed": 1.5}]}
    assert apply_edit(backend, spec, FPS).ok
    assert describe(KdenliveBackend(client))["clips"][0]["in"] == 11
    assert apply_edit(KdenliveBackend(client), spec, FPS).operations == []
    for speed, in_point in ((0.3, 7), (1.5, 13), (0.7, 9)):
        spec["clips"][0].update(speed=speed, **{"in": in_point})
        assert apply_edit(KdenliveBackend(client), spec, FPS).ok, (speed, in_point)
        assert apply_edit(KdenliveBackend(client), spec, FPS).operations == [], (speed, in_point)

def test_component_note_is_kept(tmp_path):
    client, backend = live(tmp_path)
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 10}]}
    apply_edit(backend, spec, FPS)
    backend.begin("note")
    backend.set_note("a", {"component": "x", "mount": "m1", "clip": "a"})
    backend.commit()
    sidecar = json.loads((tmp_path / "film.kdenlive.agent.json").read_text(encoding="utf-8"))
    assert sidecar["clips"][0]["note"]["from"]["mount"] == "m1"
    [clip] = describe(KdenliveBackend(client))["clips"]
    assert clip["from"] == {"component": "x", "mount": "m1", "clip": "a"}


def test_audio_track_listed_first_in_the_spec_is_no_order_conflict(tmp_path):
    client, backend = live(tmp_path)
    spec = {"tracks": [{"id": "A1", "kind": "audio"}, {"id": "V1", "kind": "video"}],
            "clips": [{"id": "song", "source": "C:/media/song.wav", "track": "A1", "start": 0, "duration": 50},
                      {"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 50}]}
    assert apply_edit(backend, spec, FPS).ok
    assert [t["id"] for t in describe(KdenliveBackend(client))["tracks"]] == ["V1", "A1"]
    again = apply_edit(KdenliveBackend(client), spec, FPS)
    assert again.ok and again.operations == []


def test_unchanged_worked_example_describes_like_memory_backend(tmp_path):
    spec = worked_example()
    del spec["markers"]  # exactly the SKILL.md example
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, spec, FPS, CONTEXT)
    client, backend = live(tmp_path)
    assert apply_edit(backend, spec, FPS, CONTEXT).ok
    assert describe(backend) == describe(memory)


def test_a_call_that_says_true_but_does_nothing_stops_the_apply(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    real_move = client.move_clip
    shot3 = lambda kid: client.bin[client.clips[kid]["binId"]]["url"].endswith("shot3.mp4")  # noqa: E731
    client.move_clip = lambda kid, tid, pos: True if shot3(kid) else real_move(kid, tid, pos)
    before = state(client)
    spec = worked_example()
    spec["clips"][3]["start"] = "beat:16"
    result = apply_edit(KdenliveBackend(client), spec, FPS, CONTEXT)
    assert not result.ok and result.problems[0].code == "operation_failed"
    assert "move_clip" in result.problems[0].message and "did not take effect" in result.problems[0].message
    assert state(client) == before


def test_import_media_returning_a_non_bin_id_stops_the_apply(tmp_path):
    client, backend = live(tmp_path)
    client.import_media = lambda paths, folder_id="-1": ["folder-7"]
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    assert not result.ok and "not a bin clip id" in result.problems[0].message
    assert client.clips == {} and client.tracks == []


def sound_example() -> dict:
    spec = worked_example()
    del spec["markers"]
    return spec


SHOTS = {"C:/media/shot1.mp4", "C:/media/shot2.mp4", "C:/media/shot3.mp4"}


def test_shots_with_sound_and_a_song_on_a1_fail_in_the_dry_run(tmp_path):
    for backend in (MemoryBackend(fps=FPS, audio_sources=SHOTS), live(tmp_path, audio_sources=SHOTS)[1]):
        result = apply_edit(backend, sound_example(), FPS, CONTEXT, dry_run=True)
        assert not result.ok and result.operations == []
        assert {p.code for p in result.problems} == {"partner_overlap"}
        first = result.problems[0]
        assert first.where == "clip 'shot1'" and "'song'" in first.message and "A1" in first.message
        assert '"streams": "video"' in first.fix and "'song'" in first.fix


def test_streams_video_inserts_the_picture_alone_in_one_step(tmp_path):
    spec = sound_example()
    for c in spec["clips"]:
        if c["source"] in SHOTS:
            c["streams"] = "video"
    client, backend = live(tmp_path, audio_sources=SHOTS)
    memory = MemoryBackend(fps=FPS, audio_sources=SHOTS)
    assert apply_edit(memory, spec, FPS, CONTEXT).ok
    assert apply_edit(backend, spec, FPS, CONTEXT).ok
    inserts = [args[0] for method, args in client.log if method == "insert_clip"]
    assert sum(1 for b in inserts if b.startswith("V")) == 3
    assert all(c["group"] is None for c in client.clips.values()) and len(client.clips) == 5
    assert describe(KdenliveBackend(client)) == describe(memory)
    shot1 = next(c for c in describe(memory)["clips"] if c["id"] == "shot1")
    assert shot1["streams"] == "video"
    assert apply_edit(KdenliveBackend(client), describe(memory), FPS).operations == []


def test_describe_output_with_a_sound_part_applies_with_no_changes(tmp_path):
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": "talk", "source": "C:/media/talk.mp4", "track": "V1", "start": 0, "duration": 50}]}
    memory = MemoryBackend(fps=FPS, audio_sources={"C:/media/talk.mp4"})
    apply_edit(memory, spec, FPS)
    again = describe(memory)
    assert [c["id"] for c in again["clips"]] == ["talk", "talk.audio"]
    result = apply_edit(memory, again, FPS)
    assert result.ok and result.operations == []
    moved = describe(memory)
    moved["clips"] = [c for c in moved["clips"] if c["id"] == "talk"]
    moved["clips"][0]["start"] = 100
    assert apply_edit(memory, moved, FPS).ok
    assert {c["id"]: c["start"] for c in describe(memory)["clips"]} == {"talk": 100, "talk.audio": 100}
    moved["clips"] = []
    apply_edit(memory, moved, FPS)
    assert describe(memory)["clips"] == []


def test_streams_must_match_the_track_kind():
    from mcp_kdenlive.edit import validate
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 5,
                       "streams": "audio"},
                      {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": 5, "duration": 5,
                       "streams": "sound"}]}
    assert sorted(p.code for p in validate(spec, FPS)) == ["bad_streams", "streams_track_mismatch"]


def test_missing_mirror_track_is_a_problem_when_audio_tracks_exist():
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": "top", "source": "C:/media/talk.mp4", "track": "V2", "start": 0, "duration": 50}]}
    result = apply_edit(MemoryBackend(fps=FPS, audio_sources={"C:/media/talk.mp4"}), spec, FPS, dry_run=True)
    assert [p.code for p in result.problems] == ["no_partner_track"]


def test_summary_counts_the_real_undo_steps(tmp_path, kd_transport):
    client, backend = live(tmp_path)
    if kd_transport == "batch":  # a labelled batch is one undo step without begin_undo_group
        result = apply_edit(backend, worked_example(), FPS, CONTEXT)
        assert "as one undo step 'apply_edit'" in result.summary and len(client.undo_stack) == 1
        assert backend.undo_last_apply() == 1 and client.clips == {}
        return
    dry = apply_edit(backend, worked_example(), FPS, CONTEXT, dry_run=True)
    assert "as one apply 'apply_edit' (several undo steps here" in dry.summary
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    steps = backend.last_undo_steps
    assert steps == len(client.undo_stack) and steps > len(result.operations)
    assert f"as {steps} undo step(s) 'apply_edit', undone together by undo_last_apply" in result.summary
    assert backend.undo_last_apply() == steps and client.undo_stack == []


def test_transform_found_by_display_name_or_by_its_rect_when_translated(tmp_path):
    client, backend = live(tmp_path)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    title = next(c for c in client.clips.values() if client.bin[c["binId"]]["url"].endswith(".kdenlivetitle"))
    assert client.get_clip_effects(title["id"]) == "Transform"
    client.effect_names = {"qtblend": "Przekształcenie"}  # a translated UI
    spec = worked_example()
    spec["clips"][-1]["animate"][1]["from"] = 120
    result = apply_edit(KdenliveBackend(client), spec, FPS, CONTEXT)
    assert result.ok and [op.kind for op in result.operations] == ["set_animation"]
    assert list(client.effects[title["id"]]) == ["qtblend"]  # updated, not added twice
    assert client.effects[title["id"]]["qtblend"]["rect"].startswith("0h=0 120 ")


def test_undo_group_makes_an_apply_one_undo_step(tmp_path):
    client, backend = live(tmp_path, FakeClientWithUndoGroup)
    assert backend.undo_grouped
    dry = apply_edit(backend, worked_example(), FPS, CONTEXT, dry_run=True)
    assert "as one undo step 'apply_edit'" in dry.summary
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    assert result.ok and "as one undo step 'apply_edit'" in result.summary
    # both transports open an explicit group: a batch measures the undo index around it (E1)
    assert client.groups == [("begin", "apply_edit"), ("end", "")]
    assert len(client.undo_stack) == 1 and backend.last_undo_steps == 1
    assert backend.undo_last_apply() == 1 and client.clips == {}


def test_undo_group_is_closed_when_an_operation_fails(tmp_path):
    client, backend = live(tmp_path, FakeClientWithUndoGroup)
    client.fail["move_clip"] = lambda *a: True
    spec = worked_example()
    apply_edit(backend, spec, FPS, CONTEXT)
    before = state(client)
    client.groups.clear()
    spec["clips"][0]["start"] = 10
    result = apply_edit(backend, spec, FPS, CONTEXT)
    assert [p.code for p in result.problems] == ["operation_failed"]
    assert client.groups == [("begin", "apply_edit"), ("end", "")]
    assert state(client) == before


def test_a_cut_in_kdenlive_copies_the_note_and_the_first_part_keeps_the_id(tmp_path):
    client, backend = live(tmp_path, FakeClientWithNotes)
    apply_edit(backend, worked_example(), FPS, CONTEXT)
    kid = backend._kid["shot1"]
    first = client.clips[kid]
    half = first["duration"] // 2
    new = max(client.clips) + 1  # what a cut by hand leaves: two parts, both with the note
    client.clips[new] = dict(first, id=new, position=first["position"] + half, duration=first["duration"] - half,
                             **{"in": first["in"] + half})
    first["duration"] = half
    client.notes[new] = client.notes[kid]
    fresh = KdenliveBackend(client)
    clips = {c["id"]: c for c in describe(fresh)["clips"]}
    assert clips["shot1"]["start"] == first["position"] and clips["shot1"]["duration"] == half
    assert clips[f"kdenlive:{new}"]["managed"] is False
    assert fresh.identity_report()["copied"] == [{"id": "shot1", "kdenlive": new, "start": first["position"] + half}]


def test_a_refused_undo_is_reported_not_hidden(tmp_path, kd_transport):
    """One call at a time: the rollback is an undo that Kdenlive may refuse. (A batch is rolled back by
    Kdenlive itself; its refusal is test_batch_backend's not-rolled-back case.)"""
    if kd_transport == "batch":
        return
    client, backend = live(tmp_path)
    client.fail["insert_clip"] = lambda bid, tid, pos: client.bin[bid.lstrip("AV")]["url"].endswith("shot2.mp4")
    client.undo = lambda steps=1: False
    result = apply_edit(backend, worked_example(), FPS, CONTEXT)
    [problem] = result.problems
    assert "rollback failed" in problem.message and "refused undo" in problem.message
    assert "Edit > Undo" in problem.fix and "PARTLY CHANGED" in result.summary
