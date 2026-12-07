"""Tests for mcp_kdenlive.edit: the declarative edit spec, on MemoryBackend only.

No running Kdenlive is needed. MemoryBackend refuses overlaps and changes outside a
transaction, so the ordering tests prove that operations run one by one without a
temporary overlap.
"""

import copy
import math
import sys
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.edit import (BackendError, MemoryBackend, Operation, Problem, SpecError,  # noqa: E402
                               TimelineBackend, apply_edit, beat_frame, describe, format_problems,
                               normalize, parse_time, plan, resolve_positions, validate)
from mcp_kdenlive.edit.spec import TimeFormatError  # noqa: E402

FPS = 25


def base_spec(**extra):
    spec = {
        "version": 1,
        "fps": 25,
        "tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
        "clips": [
            {"id": "intro", "source": "C:/media/intro.mp4", "track": "V1",
             "start": 0, "duration": "4s", "in": 0, "speed": 1.0},
            {"id": "shot2", "source": "C:/media/b.mp4", "track": "V1",
             "start": "after:intro", "duration": 75},
        ],
        "markers": [{"at": "with:shot2", "label": "Drop", "color": "Red"}],
    }
    spec.update(extra)
    return spec


def codes(problems):
    return [p.code for p in problems]


def starts(doc):
    return {c["id"]: c["start"] for c in doc["clips"]}


def ops_of(backend):
    return [name for name, _ in backend.operation_calls()]


# -- time values ----------------------------------------------------------------------

@pytest.mark.parametrize("value, frames", [
    (0, 0), (12, 12), (4.0, 4), ("12f", 12), ("12", 12), ("4s", 100), ("0.5s", 13),  # 12.5 rounds half up
    ("1.5s", 38), ("0.08s", 2), (".2s", 5), ("00:00:04:00", 100), ("00:01:00:05", 1505), ("01:00:00:00", 90000),
])
def test_parse_time_formats(value, frames):
    assert parse_time(value, FPS) == frames


def test_parse_time_seconds_are_exact_decimals():
    # 0.1 * 25 = 2.5 exactly with fractions, which rounds half up to 3.
    assert parse_time("0.1s", 25) == 3
    assert parse_time("0.02s", 25) == 1  # 0.5 -> 1
    assert parse_time("1s", 29.97) == 30
    assert parse_time("10s", 29.97) == 300  # 299.7


@pytest.mark.parametrize("value", ["4 sec", "abc", "1.5", "00:00:60:00", True, None, 1.5, "-4s", [1]])
def test_parse_time_rejects(value):
    with pytest.raises(TimeFormatError):
        parse_time(value, FPS)


# -- positions ------------------------------------------------------------------------

def clips_spec(*clips, markers=None, tracks=None):
    return {"tracks": tracks or [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": list(clips), "markers": markers or []}


def clip(cid, start, duration=50, track="V1", source="C:/m/x.mp4", **kw):
    return {"id": cid, "source": source, "track": track, "start": start, "duration": duration, **kw}


def resolved_starts(spec, context=None):
    out, problems = resolve_positions(spec, FPS, context)
    assert problems == []
    return {c["id"]: c["start"] for c in out["clips"]}


def test_after_and_with_anchors_with_offsets():
    spec = clips_spec(clip("intro", "1s", 100), clip("a", "after:intro+0.5s", 10),
                      clip("b", "with:intro", 10, track="V2"), clip("c", "with:a-6", 4, track="V2"),
                      clip("d", "after:c+2f", 5, track="V2"))
    assert resolved_starts(spec) == {"intro": 25, "a": 138, "b": 25, "c": 132, "d": 138}


def test_prev_anchors_follow_list_order():
    spec = clips_spec(clip("a", 10, 20), clip("b", "after:prev", 30), clip("c", "with:prev+5", 5, track="V2"),
                      clip("d", "after:prev-1", 5, track="V2"))
    assert resolved_starts(spec) == {"a": 10, "b": 30, "c": 35, "d": 39}


def test_absolute_anchor_with_offset_and_timecode():
    spec = clips_spec(clip("a", "4s+2f", 10), clip("b", "00:00:10:00-0.5s", 10))
    assert resolved_starts(spec) == {"a": 102, "b": 237}


def test_marker_anchor_from_spec_and_context():
    spec = clips_spec(clip("a", 0, 500), clip("b", "marker:Drop+2f", 10, track="V2"),
                      clip("c", "marker:Chorus-1s", 10, track="V2"),
                      markers=[{"at": "with:a+100", "label": "Drop"}])
    context = {"markers": [{"label": "Chorus", "frame": 300}, {"comment": "Outro", "frame": 450}]}
    assert resolved_starts(spec, context) == {"a": 0, "b": 102, "c": 275}


def test_spec_marker_can_reference_marker():
    spec = clips_spec(clip("a", 0, 500), markers=[{"at": "marker:Drop+1s", "label": "After"},
                                                 {"at": 40, "label": "Drop"}])
    out, problems = resolve_positions(spec, FPS)
    assert problems == []
    assert [m["at"] for m in out["markers"]] == [65, 40]


def test_beat_anchor_uses_per_index_formula():
    context = {"bpm": 128, "beat_offset": "0.2s"}
    spec = clips_spec(clip("a", "beat:0", 5), clip("b", "beat:16", 5), clip("c", "beat:16+3", 5, track="V2"),
                      clip("d", "beat:3-1f", 5, track="V2"))
    # beat:16 = 5 + 16 * 11.71875 = 192.5, which rounds half up to 193 (JavaScript Math.round).
    assert resolved_starts(spec, context) == {"a": 5, "b": 193, "c": 196, "d": 39}
    assert beat_frame(16, 25, 128, "0.2s") == 193


def test_id_with_dash_wins_over_offset_reading():
    spec = clips_spec(clip("shot", 0, 10), clip("shot-2", 100, 10), clip("x", "with:shot-2", 5, track="V2"),
                      clip("y", "after:shot-2+1", 5, track="V2"))
    assert resolved_starts(spec)["x"] == 100
    assert resolved_starts(spec)["y"] == 111
    spec2 = clips_spec(clip("shot", 20, 10), clip("x", "with:shot-2", 5, track="V2"))
    assert resolved_starts(spec2)["x"] == 18


def test_stagger_group_expands():
    spec = clips_spec(clip("bg", 0, 200),
                      {"group": [clip("t1", None, 20, track="V2"), clip("t2", None, 20, track="V2"),
                                 clip("t3", None, 20, track="V2")],
                       "start": "with:prev+10", "stagger": "0.08s"},
                      clip("after", "after:prev", 5, track="V2"))
    for member in spec["clips"][1]["group"]:
        del member["start"]
    # Members overlap each other on V2 when stagger < duration; resolve does not care.
    assert resolved_starts(spec) == {"bg": 0, "t1": 10, "t2": 12, "t3": 14, "after": 34}


def test_stagger_group_through_apply_edit():
    tracks = [{"id": f"V{i}", "kind": "video"} for i in range(1, 5)]
    members = [{"id": f"t{i}", "source": "C:/m/title.png", "track": f"V{i + 2}", "duration": "1s"}
               for i in range(2)]
    spec = clips_spec(clip("bg", 0, 100), {"group": members, "start": "with:prev+0.5s", "stagger": "0.08s"},
                      tracks=tracks)
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, spec, FPS)
    assert result.ok, format_problems(result.problems)
    assert describe(b) == normalize(spec, FPS)
    assert starts(describe(b)) == {"bg": 0, "t0": 13, "t1": 15}
    members[1]["durration"] = 3
    [p] = validate(spec, FPS)
    assert p.where.startswith("clips[1].group[1]")


def test_group_member_with_own_start_is_reported():
    spec = clips_spec({"group": [clip("t1", 5, 20)], "start": 0, "stagger": 2})
    _, problems = resolve_positions(spec, FPS)
    assert codes(problems) == ["start_in_group"]


def test_resolve_does_not_change_input():
    spec = base_spec()
    before = repr(spec)
    resolve_positions(spec, FPS)
    normalize(spec, FPS)
    assert repr(spec) == before


@pytest.mark.parametrize("spec, context, code", [
    (clips_spec(clip("a", "after:nope", 10)), None, "unknown_id"),
    (clips_spec(clip("a", "after:b", 10), clip("b", "after:a", 10, track="V2")), None, "cycle"),
    (clips_spec(clip("a", "with:a+1", 10)), None, "cycle"),
    (clips_spec(clip("a", "beat:4", 10)), None, "no_beat_grid"),
    (clips_spec(clip("a", "beat:4", 10)), {"bpm": 0}, "bad_beat_grid"),
    (clips_spec(clip("a", "marker:Nope", 10)), None, "unknown_marker"),
    (clips_spec(clip("a", "after:prev", 10)), None, "no_prev"),
    (clips_spec(clip("a", 0, 10), markers=[{"at": "after:prev", "label": "M"}]), None, "prev_in_marker"),
    (clips_spec(clip("a", "marker:M", 10), markers=[{"at": 1, "label": "M"}, {"at": 2, "label": "M"}]),
     None, "ambiguous_marker"),
    (clips_spec(clip("a", "soon", 10)), None, "bad_position"),
])
def test_position_errors_are_reported(spec, context, code):
    _, problems = resolve_positions(spec, FPS, context)
    assert code in codes(problems)
    assert all(p.fix for p in problems)


def test_cycle_is_reported_once_with_path():
    spec = clips_spec(clip("a", "after:b", 10), clip("b", "after:c", 10, track="V2"),
                      clip("c", "with:a", 10, track="V2"), clip("d", "after:a", 5))
    _, problems = resolve_positions(spec, FPS)
    assert codes(problems) == ["cycle"]
    assert "a -> b -> c -> a" in problems[0].message


# -- normalize ------------------------------------------------------------------------

def test_normalize_canonical_form():
    spec = base_spec()
    spec["clips"].append({"id": "music", "source": "C:/m/song.wav", "track": "A1", "start": "00:00:00:05",
                          "duration": "10s"})
    doc = normalize(spec, FPS)
    assert doc == {
        "version": 1, "fps": 25, "frame_size": [1920, 1080],
        "tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
        "clips": [
            {"id": "intro", "source": "C:/media/intro.mp4", "track": "V1", "start": 0, "duration": 100,
             "in": 0, "speed": 1.0, "animate": [], "animation": None, "managed": True},
            {"id": "shot2", "source": "C:/media/b.mp4", "track": "V1", "start": 100, "duration": 75,
             "in": 0, "speed": 1.0, "animate": [], "animation": None, "managed": True},
            {"id": "music", "source": "C:/m/song.wav", "track": "A1", "start": 5, "duration": 250,
             "in": 0, "speed": 1.0, "animate": [], "animation": None, "managed": True},
        ],
        "markers": [{"at": 100, "label": "Drop", "color": "Red", "managed": True}],
    }


def test_normalize_sorts_by_track_order_start_id():
    spec = clips_spec(clip("z", 0, 10, track="V2"), clip("b", 50, 10), clip("a", 50, 10, track="V2"),
                      clip("c", 0, 10))
    assert [c["id"] for c in normalize(spec, FPS)["clips"]] == ["c", "b", "z", "a"]


def test_normalize_raises_on_unresolvable_spec():
    with pytest.raises(SpecError) as info:
        normalize(clips_spec(clip("a", "after:nope", 10)), FPS)
    assert info.value.problems[0].code == "unknown_id"


# -- validate -------------------------------------------------------------------------

def test_valid_spec_has_no_problems():
    assert validate(base_spec(), FPS) == []


def test_touching_clips_do_not_overlap():
    spec = clips_spec(clip("a", 0, 50), clip("b", "after:a", 50))
    assert validate(spec, FPS) == []


@pytest.mark.parametrize("mutate, code", [
    (lambda s: s.update(version=2), "unsupported_version"),
    (lambda s: s.update(fps=30), "fps_mismatch"),
    (lambda s: s["clips"].append(clip("intro", 500, 10)), "duplicate_id"),
    (lambda s: s["tracks"].append({"id": "V1", "kind": "video"}), "duplicate_id"),
    (lambda s: s["tracks"].append({"id": "X", "kind": "subtitle"}), "bad_track_kind"),
    (lambda s: s["clips"].append(clip("x", 500, 10, track="V9")), "unknown_track"),
    (lambda s: s["clips"].append(clip("x", 500, 10, source="C:/m/song.mp3")), "wrong_track_kind"),
    (lambda s: s["clips"].append(clip("x", 0, 10, track="A1", source="C:/m/logo.png")), "wrong_track_kind"),
    (lambda s: s["clips"].append(clip("x", 500, 0)), "bad_duration"),
    (lambda s: s["clips"].append(clip("x", 500, -5)), "bad_duration"),
    (lambda s: s["clips"].append(clip("x", -10, 5, track="A1", source="C:/m/a.wav")), "negative_start"),
    (lambda s: s["clips"].append(clip("x", "with:intro-1s", 5, track="A1", source="C:/m/a.wav")), "negative_start"),
    (lambda s: s["clips"].append(clip("x", 500, 5, **{"in": -1})), "bad_in"),
    (lambda s: s["clips"].append(clip("x", 500, 5, speed=0)), "bad_speed"),
    (lambda s: s["clips"].append(clip("x", 500, "5 frames")), "bad_time"),
    (lambda s: s["clips"].append(clip("x", 90, 20)), "overlap"),
    (lambda s: s["markers"].append({"at": 9999, "label": "Late"}), "marker_outside"),
    (lambda s: s["markers"].append({"at": 100, "label": "Twin"}), "duplicate_marker_frame"),
    (lambda s: s["clips"][0].update(durration=5), "unknown_field"),
    (lambda s: s.update(clip=[]), "unknown_field"),
    (lambda s: s["clips"].append({"id": "x", "source": "C:/m/x.mp4", "track": "V1"}), "missing_field"),
    (lambda s: s["markers"].append({"label": "no at"}), "missing_field"),
    (lambda s: s["clips"].append(clip(7, 500, 5)), "bad_type"),
    (lambda s: s.update(clips={}), "bad_type"),
])
def test_validation_rules(mutate, code):
    spec = base_spec()
    mutate(spec)
    problems = validate(spec, FPS)
    assert code in codes(problems), format_problems(problems)


def test_typo_names_nearest_field():
    spec = base_spec()
    spec["clips"][1]["durration"] = spec["clips"][1].pop("duration")
    problems = validate(spec, FPS)
    typo = [p for p in problems if p.code == "unknown_field"]
    assert len(typo) == 1
    assert "'duration'" in typo[0].fix and "durration" in typo[0].where


def test_overlap_names_both_ids_and_frames():
    spec = clips_spec(clip("a", 0, 50), clip("b", 40, 50))
    [p] = validate(spec, FPS)
    assert p.code == "overlap"
    assert "'a'" in p.message and "'b'" in p.message and "40-49" in p.message


def test_spec_without_version_or_fps_is_valid():
    spec = base_spec()
    del spec["version"], spec["fps"]
    assert validate(spec, FPS) == []


def test_every_problem_has_a_fix_naming_a_field():
    spec = {
        "version": 3, "fps": 30, "trax": [],
        "tracks": [{"id": "V1", "kind": "video"}, {"id": "V1", "kind": "film"}, "bad"],
        "clips": [clip("a", "after:b", 0), clip("b", "after:a", 10), clip("a", -4, "x"),
                  clip("m", 0, 10, source="C:/s.wav"), clip("u", "beat:2", 5), clip("p", 0, 5, track="Q"),
                  {"group": "nope", "start": 0}, {"id": "q", "source": "", "track": "V1", "start": 0,
                                                  "duration": 5, "speeed": 2, "speed": "fast"},
                  "not a clip"],
        "markers": [{"at": "marker:None", "label": 5}, {"at": -1, "label": "neg"}, 3],
    }
    problems = validate(spec, 25)
    assert len(problems) >= 15
    for p in problems:
        assert isinstance(p, Problem)
        assert p.fix.strip() and p.where.strip() and p.message.strip()
        assert p.fix.rstrip().endswith(".")
    assert validate("not a dict", 25)[0].fix


def test_format_problems_blocks_end_in_fix_line():
    spec = base_spec(version=9)
    spec["clips"][0]["durration"] = 1
    problems = validate(spec, FPS)
    text = format_problems(problems)
    blocks = text.split("\n\n")
    assert len(blocks) == len(problems) == 2
    for block in blocks:
        assert block.splitlines()[-1].startswith("Fix: ")


# -- backend --------------------------------------------------------------------------

def test_memory_backend_implements_protocol():
    assert isinstance(MemoryBackend(), TimelineBackend)


def test_memory_backend_refuses_overlap_and_changes_outside_transaction():
    b = MemoryBackend()
    with pytest.raises(BackendError):
        b.add_track("V1", "video", 0)
    b.begin("t")
    b.add_track("V1", "video", 0)
    b.insert_clip("a", "x.mp4", "V1", 0, 50, 0, 1.0)
    with pytest.raises(BackendError):
        b.insert_clip("b", "x.mp4", "V1", 49, 10, 0, 1.0)
    b.insert_clip("b", "x.mp4", "V1", 50, 10, 0, 1.0)
    with pytest.raises(BackendError):
        b.trim_clip("a", 0, 51)
    with pytest.raises(BackendError):
        b.move_clip("b", "V1", 45)
    b.commit()
    assert b.transactions == [{"label": "t", "state": "committed"}]


def test_memory_backend_rollback_restores_state():
    b = MemoryBackend()
    b.add_manual_track("V1", "video")
    before = b.snapshot()
    b.begin("t")
    b.insert_clip("a", "x.mp4", "V1", 0, 50, 0, 1.0)
    b.rollback()
    assert b.snapshot() == before
    assert b.transactions[-1]["state"] == "rolled_back"


def test_manual_clips_are_unmanaged_in_snapshot():
    b = MemoryBackend()
    b.add_manual_track("V1", "video")
    b.add_manual_clip("ui-1", "C:/m/hand.mp4", "V1", 0, 10)
    assert b.snapshot()["clips"][0]["managed"] is False
    assert b.calls == []


# -- plan and apply -------------------------------------------------------------------

def test_round_trip_apply_then_describe_equals_normalized_spec():
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, base_spec(), FPS)
    assert result.ok, format_problems(result.problems)
    assert describe(b) == normalize(base_spec(), FPS)
    assert b.transactions == [{"label": "apply_edit", "state": "committed"}]


def test_second_apply_runs_zero_operations():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, base_spec(), FPS)
    calls = len(b.calls)
    result = apply_edit(b, base_spec(), FPS)
    assert result.ok and result.operations == []
    assert len(b.calls) == calls  # no operation and no empty undo step
    assert "No changes" in result.summary


def test_describe_output_can_be_edited_and_applied_back():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, base_spec(), FPS)
    doc = describe(b)
    assert apply_edit(b, doc, FPS).operations == []
    doc["clips"][1]["duration"] = 50
    result = apply_edit(b, doc, FPS)
    assert [op.kind for op in result.operations] == ["trim_clip"]
    assert describe(b) == normalize(doc, FPS)


def test_changing_one_start_runs_exactly_one_move():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, base_spec(), FPS)
    spec = base_spec()
    spec["clips"][1]["start"] = "after:intro+1s"
    before = len(b.operation_calls())
    result = apply_edit(b, spec, FPS)
    # The marker sits at with:shot2, so it follows the clip: delete plus add at the new frame.
    assert [op.kind for op in result.operations] == ["delete_marker", "move_clip", "add_marker"]
    clip_ops = [n for n in ops_of(b)[before:] if n.endswith("_clip")]
    assert clip_ops == ["move_clip"]


def test_one_start_change_without_markers_is_exactly_one_operation():
    spec = clips_spec(clip("a", 0, 50), clip("b", 100, 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][1]["start"] = 120
    result = apply_edit(b, spec, FPS)
    assert result.operations == [Operation("move_clip", "b", {"clip_id": "b", "track": "V1", "start": 120})]
    assert len(b.transactions) == 2


def test_source_change_is_delete_plus_insert():
    spec = clips_spec(clip("a", 0, 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][0]["source"] = "C:/m/other.mp4"
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["delete_clip", "insert_clip"]
    assert describe(b)["clips"][0]["source"] == "C:/m/other.mp4"


def test_trim_speed_and_delete_each_one_operation():
    spec = clips_spec(clip("a", 0, 50), clip("b", 100, 50), clip("c", 200, 10))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][0]["in"] = 10
    spec["clips"][1]["speed"] = 2
    del spec["clips"][2]
    result = apply_edit(b, spec, FPS)
    assert sorted(op.kind for op in result.operations) == ["delete_clip", "set_speed", "trim_clip"]
    assert describe(b) == normalize(spec, FPS)


def test_swap_of_two_adjacent_clips_has_no_temporary_overlap():
    spec = clips_spec(clip("a", 0, 50), clip("b", "after:a", 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    swapped = clips_spec(clip("b", 0, 50), clip("a", "after:b", 50))
    result = apply_edit(b, swapped, FPS)  # MemoryBackend raises on any overlap
    assert result.ok
    assert [op.kind for op in result.operations] == ["move_clip"] * 3
    park = result.operations[0]
    assert park.args["start"] >= 100  # parked past the end of the track
    assert starts(describe(b)) == {"b": 0, "a": 50}


def test_chain_shift_orders_moves_without_parking():
    spec = clips_spec(clip("a", 0, 50), clip("b", "after:a", 50), clip("c", "after:b", 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][0]["start"] = 10
    result = apply_edit(b, spec, FPS)
    assert [op.target for op in result.operations] == ["c", "b", "a"]
    assert starts(describe(b)) == {"a": 10, "b": 60, "c": 110}


def test_move_with_shrink_trims_first_and_growth_trims_after():
    spec = clips_spec(clip("a", 0, 100), clip("b", 100, 20))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][0].update(start=10, duration=90)  # shrink and move right, touching b
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["trim_clip", "move_clip"]
    spec["clips"][0].update(start=0, duration=100)
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["move_clip", "trim_clip"]


def test_track_change_and_new_track():
    spec = clips_spec(clip("a", 0, 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["tracks"].insert(1, {"id": "V1b", "kind": "video"})
    spec["clips"][0]["track"] = "V1b"
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["add_track", "move_clip"]
    assert result.operations[0].args["index"] == 1
    assert [t["id"] for t in describe(b)["tracks"]] == ["V1", "V1b", "V2"]


def test_marker_label_change_is_delete_plus_add():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, base_spec(), FPS)
    spec = base_spec()
    spec["markers"][0]["label"] = "Big drop"
    result = apply_edit(b, spec, FPS)
    assert [op.kind for op in result.operations] == ["delete_marker", "add_marker"]


def test_plan_on_canonical_dicts_directly():
    wanted = normalize(base_spec(), FPS)
    empty = MemoryBackend(fps=FPS).snapshot()
    ops = plan(empty, wanted)
    assert [op.kind for op in ops] == ["add_track", "add_track", "insert_clip", "insert_clip", "add_marker"]
    assert plan(wanted, wanted) == []


def test_forty_clip_beat_synced_spec_in_one_transaction():
    fps, bpm, offset = 25, 128, "0.2s"
    context = {"bpm": bpm, "beat_offset": offset}
    clips = [clip(f"cut{i:02d}", f"beat:{2 * i}", 23, source=f"C:/m/shot{i % 7}.mp4") for i in range(40)]
    spec = clips_spec(*clips, markers=[{"at": "beat:16", "label": "Drop", "color": "Red"}])
    b = MemoryBackend(fps=fps)
    result = apply_edit(b, spec, fps, context)
    assert result.ok, format_problems(result.problems)
    assert [c[0] for c in b.calls].count("begin") == 1
    assert [c[0] for c in b.calls].count("commit") == 1
    assert b.transactions == [{"label": "apply_edit", "state": "committed"}]
    got = starts(describe(b))
    for i in range(40):
        expected = math.floor(5 + (2 * i) * 25 * 60 / 128 + 0.5)  # 5 = 0.2 s at 25 fps; per index, no drift
        assert got[f"cut{i:02d}"] == expected
    assert got["cut08"] == 193  # beat 16 = 192.5, half up
    assert got["cut39"] == 919  # 919.0625
    assert describe(b)["markers"][0]["at"] == 193
    assert apply_edit(b, spec, fps, context).operations == []


def test_hand_made_clips_survive_apply_unchanged():
    b = MemoryBackend(fps=FPS)
    b.add_manual_track("V1", "video")
    b.add_manual_track("V2", "video")
    b.add_manual_clip("ui-1", "C:/m/hand.mp4", "V1", 300, 40)
    b.add_manual_clip("ui-2", "C:/m/hand2.mp4", "V2", 0, 400)
    b.add_manual_marker(310, "Hand note", "Blue")
    hand_before = [c for c in b.snapshot()["clips"] if not c["managed"]]
    spec = clips_spec(clip("a", 0, 100), clip("b", "after:a", 100))
    assert apply_edit(b, spec, FPS).ok
    spec["clips"][1]["start"] = 150
    del spec["clips"][0]
    assert apply_edit(b, spec, FPS).ok
    after = b.snapshot()
    assert [c for c in after["clips"] if not c["managed"]] == hand_before
    assert {"at": 310, "label": "Hand note", "color": "Blue", "managed": False} in after["markers"]
    touched = {kw.get("clip_id") for _, kw in b.operation_calls()}
    assert not touched & {"ui-1", "ui-2"}


def test_overlap_with_hand_made_clip_stops_before_any_operation():
    b = MemoryBackend(fps=FPS)
    b.add_manual_track("V1", "video")
    b.add_manual_track("V2", "video")
    b.add_manual_clip("ui-1", "C:/m/hand.mp4", "V1", 80, 40)
    result = apply_edit(b, clips_spec(clip("a", 0, 100)), FPS)
    assert not result.ok
    assert codes(result.problems) == ["overlaps_manual_clip"]
    p = result.problems[0]
    assert "ui-1" in p.message and "80-99" in p.message and p.fix
    assert b.calls == [] and b.transactions == []


def test_conflicts_with_current_tracks_and_marker_frames():
    b = MemoryBackend(fps=FPS)
    b.add_manual_track("V2", "video")
    b.add_manual_track("V1", "audio")
    b.add_manual_marker(0, "Hand")
    b.add_manual_clip("a", "C:/m/hand.mp4", "V2", 1000, 10)
    spec = clips_spec(clip("a", 0, 10), markers=[{"at": 0, "label": "Start"}])
    result = apply_edit(b, spec, FPS)
    assert set(codes(result.problems)) == {"track_kind_conflict", "track_order_conflict",
                                          "id_taken_by_manual_clip", "marker_frame_taken"}
    assert all(p.fix for p in result.problems)
    assert b.calls == []


def test_audio_tracks_in_any_order_video_tracks_in_the_timeline_order():
    """E26: a new Kdenlive project lists its audio tracks A2, A1 (A1 next to the video tracks). A spec
    that lists A1, A2 is applied; the sound part still goes to the timeline's mirror track, A1."""
    def timeline():
        b = MemoryBackend(fps=FPS, audio_sources={"C:/m/talk.mp4"})
        for tid, kind in (("V1", "video"), ("V2", "video"), ("A2", "audio"), ("A1", "audio")):
            b.add_manual_track(tid, kind)
        return b
    tracks = [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"},
              {"id": "A1", "kind": "audio"}, {"id": "A2", "kind": "audio"}]
    b = timeline()
    result = apply_edit(b, clips_spec(clip("talk", 0, source="C:/m/talk.mp4"), tracks=tracks), FPS)
    assert result.ok, result.problems
    assert {c["id"]: c["track"] for c in describe(b)["clips"]}["talk.audio"] == "A1"
    b = timeline()
    b.add_manual_clip("ui-1", "C:/m/hand.wav", "A1", 0, 20)  # the mirror track is taken: found before any call
    result = apply_edit(b, clips_spec(clip("talk", 0, source="C:/m/talk.mp4"), tracks=tracks), FPS)
    assert codes(result.problems) == ["partner_overlap"] and "ui-1" in result.problems[0].message
    swapped = [tracks[1], tracks[0]] + tracks[2:]
    assert codes(apply_edit(timeline(), clips_spec(tracks=swapped), FPS).problems) == ["track_order_conflict"]


def test_spec_problems_stop_apply_before_any_call():
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, base_spec(fps=30), FPS)
    assert not result.ok and codes(result.problems) == ["fps_mismatch"]
    assert b.calls == []


def test_failed_operation_rolls_back_and_returns_a_problem():
    class Flaky(MemoryBackend):
        def insert_clip(self, clip_id, *args, **kwargs):
            if clip_id == "shot2":
                raise BackendError("disk full")
            return super().insert_clip(clip_id, *args, **kwargs)

    b = Flaky(fps=FPS)
    result = apply_edit(b, base_spec(), FPS)
    assert not result.ok and codes(result.problems) == ["operation_failed"]
    assert "shot2" in result.problems[0].message and "disk full" in result.problems[0].message
    assert b.transactions == [{"label": "apply_edit", "state": "rolled_back"}]
    assert b.snapshot()["clips"] == []


def test_summary_counts_operations():
    result = apply_edit(MemoryBackend(fps=FPS), base_spec(), FPS, label="Agent edit")
    assert result.summary == ("Applied 5 operation(s) as one undo step 'Agent edit': "
                              "2 add_track, 2 insert_clip, 1 add_marker.")


# -- dry run and the deleted-clips line ---------------------------------------------------

def test_dry_run_plans_but_runs_nothing():
    b = MemoryBackend(fps=FPS)
    apply_edit(b, base_spec(), FPS)
    before, calls = describe(b), len(b.calls)
    spec = base_spec()
    spec["clips"][1]["start"] = 300
    result = apply_edit(b, spec, FPS, dry_run=True)
    assert result.ok and result.dry_run
    assert [op.kind for op in result.operations] == ["delete_marker", "move_clip", "add_marker"]
    assert result.summary.startswith("Dry run, nothing changed: would apply 3 operation(s)")
    assert len(b.calls) == calls and len(b.transactions) == 1
    assert describe(b) == before
    assert apply_edit(b, spec, FPS).operations == result.operations


def test_dry_run_reports_problems_without_calls():
    b = MemoryBackend(fps=FPS)
    result = apply_edit(b, base_spec(version=7), FPS, dry_run=True)
    assert not result.ok and codes(result.problems) == ["unsupported_version"]
    assert b.calls == []


def test_summary_lists_clips_deleted_because_spec_leaves_them_out():
    spec = clips_spec(clip("a", 0, 50), clip("b", 100, 50), clip("c", 200, 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"] = [spec["clips"][1]]
    spec["clips"][0]["source"] = "C:/m/new.mp4"  # b is replaced, not left out
    result = apply_edit(b, spec, FPS)
    lines = result.summary.splitlines()
    assert lines[-1] == ("Deleted 3 clip(s): a, c (left out; a spec describes the whole sequence); "
                         "b (replaced: source changed).")
    dry = apply_edit(b, clips_spec(), FPS, dry_run=True)
    assert dry.summary.splitlines()[-1].startswith("Would delete 1 clip(s)")


def test_summary_lists_replaced_clip_alone():
    spec = clips_spec(clip("a", 0, 50))
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS)
    spec["clips"][0]["source"] = "C:/m/new.mp4"
    result = apply_edit(b, spec, FPS)
    assert result.summary.splitlines()[-1] == "Deleted 1 clip(s): a (replaced: source changed)."


def test_beat_offset_keeps_its_sub_frame_part():
    # 0.213 s at 25 fps is 5.325 frames; rounding it first would shift beats by a third of a frame.
    context = {"bpm": 128, "beat_offset": "0.213s"}
    spec = clips_spec(clip("a", "beat:16", 5))
    for n in range(64):
        exact = (Fraction("0.213") + n * Fraction(60, 128)) * 25
        assert beat_frame(n, 25, 128, "0.213s") == math.floor(exact + Fraction(1, 2))
    assert beat_frame(2, 25, 128, "0.213s") == 29  # 28.7625; rounding the offset first gave 28.4375 -> 28
    assert resolved_starts(spec, context) == {"a": 193}


def test_summary_has_no_delete_line_when_nothing_is_left_out():
    result = apply_edit(MemoryBackend(fps=FPS), base_spec(), FPS)
    assert len(result.summary.splitlines()) == 1


def test_audio_beat_grid_and_beat_anchors_agree_for_64_beats():
    from mcp_kdenlive.audio_analysis import beat_grid
    bpm, offset = 127.93, "0.2131s"  # offset is 5.3275 frames at 25 fps
    grid = beat_grid(bpm, offset, 40.0, FPS)[:64]
    spec = clips_spec(*[clip(f"c{n}", f"beat:{n}", 1, track="V1" if n % 2 == 0 else "V2") for n in range(64)])
    starts_by_id = resolved_starts(spec, {"bpm": bpm, "beat_offset": offset})
    assert len(grid) == 64
    assert [starts_by_id[f"c{n}"] for n in range(64)] == grid
    formula = [math.floor((Fraction("0.2131") + n * 60 / Fraction("127.93")) * 25 + Fraction(1, 2)) for n in range(64)]
    assert grid == formula


def test_a_clip_may_give_end_as_a_position_instead_of_duration():
    """E12 (d): "end": "beat:22" instead of working out the duration by hand."""
    context = {"bpm": 120}  # 12.5 frames a beat
    spec = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [
        {"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": "beat:4", "end": "beat:22"},
        {"id": "b", "source": "C:/media/b.mp4", "track": "V1", "start": "after:a", "end": "after:a+1s"}]}
    assert validate(spec, FPS, context) == []
    doc = normalize(spec, FPS, context)
    assert [(c["id"], c["start"], c["duration"]) for c in doc["clips"]] == [("a", 50, 225), ("b", 275, 25)]
    assert all("end" not in c for c in doc["clips"])
    both = {"tracks": spec["tracks"], "clips": [dict(spec["clips"][0], duration=10)]}
    assert [p.code for p in validate(both, FPS, context)] == ["end_and_duration"]
    early = {"tracks": spec["tracks"], "clips": [dict(spec["clips"][0], end="beat:2")]}
    [p] = validate(early, FPS, context)
    assert p.code == "end_before_start" and p.where.endswith("(id 'a').end") and p.fix
    m = MemoryBackend(fps=FPS)
    assert apply_edit(m, spec, FPS, context).ok and describe(m)["clips"][0]["duration"] == 225


def test_a_track_the_spec_adds_and_leaves_empty_is_a_note():
    """E12 (g): kinetic_text was given 3 tracks and needed 2; nothing said V6 stayed empty."""
    m = MemoryBackend(fps=FPS)
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V6", "kind": "video"}],
            "clips": [{"id": "a", "source": "C:/media/a.mp4", "track": "V1", "start": 0, "duration": 10}]}
    r = apply_edit(m, spec, FPS)
    [note] = [n for n in r.notes if n.code == "empty_track"]
    assert note.where == "track 'V6'" and "tracks_needed" in note.fix and r.ok


@pytest.mark.parametrize("fields, where", [({"track": ["V1"]}, "track"), ({"track": {"id": "V1"}}, "track"),
                                           ({"track": "V1", "animate": 5}, "animate")])
def test_a_wrong_type_of_track_or_animate_is_a_problem_not_an_exception(fields, where):
    """E29 a: validate raised TypeError (an unhashable track, an animate that is a number)."""
    from mcp_kdenlive.edit import validate
    clip = {"id": "a", "source": "color:#000000", "start": 0, "duration": 25, **fields}
    [p] = validate({"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}, FPS)
    assert p.code == "bad_type" and p.where == f"clip 'a'.{where}" and p.fix


SWEEP_VALUES = [None, 5, -1, 0.5, "x", "", [], {}, [5], ["x"], {"a": 1}, True, [[1, 2]], [{"property": 5}], [None]]
SWEEP_CLIP = ["id", "source", "track", "start", "duration", "end", "in", "speed", "animate", "effects", "sound",
              "volume", "fade_in", "fade_out", "remap", "mix", "pitch", "note", "group", "component", "values",
              "tracks", "focus"]
SWEEP_TOP = ["tracks", "clips", "markers", "frame_size", "fps", "context", "components", "assets"]
SWEEP_TRACK = ["id", "kind", "name", "locked", "hidden"]


def _sweep_specs():
    base = {"frame_size": [1920, 1080], "tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": "a", "source": "color:#203040", "track": "V1", "start": 0, "duration": 50},
                      {"id": "b", "source": "color:#604020", "track": "V1", "start": 50, "duration": 50}]}
    for v in SWEEP_VALUES:
        for f in SWEEP_CLIP:
            s = copy.deepcopy(base)
            s["clips"][1][f] = v
            yield f"clip.{f}={v!r}", s
        for f in SWEEP_TOP:
            s = copy.deepcopy(base)
            s[f] = v
            yield f"{f}={v!r}", s
        for f in SWEEP_TRACK:
            s = copy.deepcopy(base)
            s["tracks"][0][f] = v
            yield f"track.{f}={v!r}", s
        for key in ("clips", "tracks"):
            s = copy.deepcopy(base)
            s[key][1 if key == "clips" else 0] = v
            yield f"{key}[i]={v!r}", s
        yield f"spec={v!r}", v


def test_validate_gives_a_problem_with_a_fix_line_for_every_wrong_value():
    """E32 h: the sweep of 585 wrong values; tracks, markers and components that were not a list raised."""
    from mcp_kdenlive.edit import validate
    raised, nofix, total = [], [], 0
    for name, spec in _sweep_specs():
        total += 1
        try:
            problems = validate(spec, FPS)
        except Exception as exc:  # noqa: BLE001 - the test counts every exception
            raised.append(f"{name}: {type(exc).__name__}")
            continue
        if any(not p.fix for p in problems):
            nofix.append(name)
    assert total == 585 and raised == [] and nofix == []


@pytest.mark.parametrize("name", ["tracks", "markers", "components"])
@pytest.mark.parametrize("value", [None, 5, True])
def test_a_top_field_that_is_not_a_list_is_a_bad_type(name, value):
    """E32 h: validate.py and components.py read these fields as lists and raised on a number."""
    from mcp_kdenlive.edit import validate
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "color:#000000", "track": "V1", "start": 0, "duration": 25}],
            name: value}
    [p] = [p for p in validate(spec, FPS) if p.where == f"spec.{name}"]
    assert p.code == "bad_type" and p.fix == f"Set spec.{name} to a list."
