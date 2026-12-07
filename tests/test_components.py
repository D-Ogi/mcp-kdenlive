"""Tests for mcp_kdenlive.edit.components: components with variables, mounts, expand and fold."""

import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.checks import check_motion  # noqa: E402
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, normalize, validate  # noqa: E402
from mcp_kdenlive.edit.components import (check_component, check_value, expand, fold,  # noqa: E402
                                          list_components, load_library, time_value)

FPS = 25
CTX = {"bpm": 120, "beat_offset": 0}
TRACKS = [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "V3", "kind": "video"}]


def spec_with(*clips, components=None):
    spec = {"tracks": copy.deepcopy(TRACKS), "clips": list(clips)}
    if components is not None:
        spec["components"] = components
    return spec


def title(mid="t", start="beat:2", **values):
    return {"component": "title_card", "id": mid, "start": start, "tracks": {"title": "V2"},
            "values": {"source": "C:/m/t.kdenlivetitle", **values}}


def lower(mid="lt", start=0, **kw):
    return {"component": "lower_third", "id": mid, "start": start, "tracks": {"bar": "V2", "text": "V3"},
            "values": {"text_source": "C:/m/name.kdenlivetitle"}, **kw}


def clips_by_id(spec):
    return {c["id"]: c for c in spec["clips"]}


def resolved(spec, context=CTX):
    return {c["id"]: (c["track"], c["start"], c["duration"]) for c in normalize(spec, FPS, context)["clips"]}


# -- expansion ---------------------------------------------------------------------------------

def test_expand_with_defaults():
    out, problems = expand(spec_with(title()), fps=FPS, context=CTX)
    assert problems == []
    [clip] = out["clips"]
    assert clip["id"] == "t.title" and clip["track"] == "V2" and clip["start"] == "with:t"
    assert clip["duration"] == 75  # 0.5s + 2s (default hold) + 0.5s, rounded once
    assert [t["property"] for t in clip["animate"]] == ["y", "opacity"]  # default entrance: rise
    assert clip["animate"][1]["keyframes"][2]["at"] == 63  # "0.5s+${hold}" folded to frames
    assert clip["from"] == {"component": "title_card", "mount": "t", "start": "beat:2", "tracks": {"title": "V2"},
                            "values": {"source": "C:/m/t.kdenlivetitle"}, "clip": "title"}
    assert out["mounts"] == [{"id": "t", "start": "beat:2", "duration": 75, "prev": None}]
    assert "components" not in out
    assert resolved(spec_with(title())) == {"t.title": ("V2", 25, 75)}


def test_expand_with_values():
    out, problems = expand(spec_with(title(hold="4s", entrance="zoom")), fps=FPS, context=CTX)
    assert problems == []
    [clip] = out["clips"]
    assert clip["duration"] == 125 and [t["property"] for t in clip["animate"]] == ["scale", "opacity"]


def test_two_mounts_do_not_collide_and_anchors_to_a_mount_mean_the_whole_span():
    spec = spec_with(title("a", start=0), title("b", start="after:a+1s"),
                     {"id": "after_b", "source": "C:/m/x.mp4", "track": "V1", "start": "after:prev", "duration": 10},
                     {"id": "with_b", "source": "C:/m/y.mp4", "track": "V3", "start": "with:b", "duration": 10})
    assert validate(spec, FPS, CTX) == []
    assert resolved(spec) == {"a.title": ("V2", 0, 75), "b.title": ("V2", 100, 75),
                              "after_b": ("V1", 175, 10), "with_b": ("V3", 100, 10)}


def test_lower_third_staggers_text_and_takes_mount_duration():
    spec = spec_with(lower(start="2s", duration="3s"))
    assert resolved(spec) == {"lt.bar": ("V2", 50, 75), "lt.text": ("V3", 54, 71)}
    bar = clips_by_id(expand(spec, fps=FPS)[0])["lt.bar"]  # the default bar: its mask slides in
    assert bar["effects"][0]["animate"][0]["from"] == -480
    right = clips_by_id(expand(spec_with(lower(values={"text_source": "n.kdenlivetitle", "side": "right"})),
                               fps=FPS)[0])["lt.bar"]
    assert right["effects"][0]["animate"][0]["from"] == 720
    picture = clips_by_id(expand(spec_with(lower(values={"text_source": "n.kdenlivetitle", "bar_source": "b.png",
                                                         "side": "right"})), fps=FPS)[0])["lt.bar"]
    assert picture["animate"][0]["from"] == 600 and picture["effects"] == []


@pytest.mark.parametrize("size, box", [((1920, 1080), (120, 829.98, 998.4, 129.6)),
                                       ((1080, 1920), (67.5, 1475.52, 561.6, 230.4))])
def test_lower_third_as_it_comes_is_a_colour_bar_sized_for_the_frame(size, box):
    """E32 g: without bar_source the bar was a file that did not exist (lower_third_bar.png)."""
    spec = dict(spec_with(lower()), frame_size=list(size))
    assert validate(spec, FPS, CTX) == []
    bar = clips_by_id(expand(spec, fps=FPS)[0])["lt.bar"]
    assert bar["source"] == "color:#1d3557"
    [mask] = bar["effects"]
    assert mask["effect"] == "mask" and tuple(mask["params"][k] for k in ("x", "y", "w", "h")) == box
    assert mask["animate"][0]["to"] == box[0] and [t["property"] for t in bar["animate"]] == ["opacity"]
    backend = MemoryBackend(fps=FPS, frame_size=size)
    assert apply_edit(backend, spec, FPS, CTX).ok
    assert apply_edit(backend, spec, FPS, CTX).operations == []  # the second apply changes nothing


def test_lower_third_without_a_frame_size_in_the_spec_takes_the_project_s():
    """E32 g: the bar was sized for 1920 x 1080 in a 1080 x 1920 project when the spec named no frame size."""
    spec = spec_with(lower())
    backend = MemoryBackend(fps=FPS, frame_size=(1080, 1920))
    assert apply_edit(backend, spec, FPS, CTX).ok
    bar = next(c for c in describe(backend)["clips"] if c["id"] == "lt.bar")
    assert bar["effects"][0]["params"]["w"] == 561.6
    assert apply_edit(backend, spec, FPS, CTX).operations == []
    folded, problems = fold(describe(backend))
    assert problems == [] and [c.get("component") for c in folded["clips"]] == ["lower_third"]


def test_lower_third_takes_a_bar_colour_or_a_bar_picture():
    colour = clips_by_id(expand(spec_with(lower(values={"text_source": "n.kdenlivetitle", "bar_color": "#e63946"})),
                                fps=FPS)[0])["lt.bar"]
    assert colour["source"] == "color:#e63946"
    picture = clips_by_id(expand(spec_with(lower(values={"text_source": "n.kdenlivetitle", "bar_source": "b.png"})),
                                 fps=FPS)[0])["lt.bar"]
    assert picture["source"] == "b.png" and picture["effects"] == []


def _one_var(var: dict, clip: dict) -> dict:
    return {"id": "c", "variables": [var], "tracks": ["v"], "clips": [dict({"id": "a", "track": "v", "start": 0,
                                                                           "duration": 25}, **clip)]}


def _expanded(component: dict, values: dict, size=(1920, 1080)) -> dict:
    spec = {"frame_size": list(size), "tracks": [{"id": "V1", "kind": "video"}], "components": [component],
            "clips": [{"component": "c", "id": "m", "start": 0, "tracks": {"v": "V1"}, "values": values}]}
    out, problems = expand(spec, fps=FPS)
    assert problems == []
    return out["clips"][0]


def test_frame_size_times_and_plus_in_a_component():
    """E32 g: a component sizes a clip for the spec's frame size."""
    c = _one_var({"id": "src", "type": "path"},
                 {"source": "${src}", "effects": [{"id": "m", "effect": "mask", "params": {
                     "x": {"var": "frame_width", "times": 0.5, "plus": -10}, "y": {"var": "frame_height", "times": 0.25},
                     "w": 20, "h": 10}}]})
    assert check_component(c, FPS) == []
    assert _expanded(c, {"src": "a.png"})["effects"][0]["params"] == {"x": 950, "y": 270, "w": 20, "h": 10}
    assert _expanded(c, {"src": "a.png"}, (1080, 1920))["effects"][0]["params"]["y"] == 480


def test_an_optional_variable_and_a_map_with_a_wildcard():
    c = _one_var({"id": "pic", "type": "path", "default": None},
                 {"source": {"var": "pic", "map": {"null": "color:#000000", "*": "${pic}"}}})
    assert check_component(c, FPS) == []
    assert _expanded(c, {})["source"] == "color:#000000"
    assert _expanded(c, {"pic": "p.png"})["source"] == "p.png"


def test_times_on_a_value_that_is_not_a_number_is_a_problem():
    c = _one_var({"id": "src", "type": "path"}, {"source": "${src}", "in": {"var": "src", "times": 2}})
    spec = {"tracks": [{"id": "V1", "kind": "video"}], "components": [c],
            "clips": [{"component": "c", "id": "m", "start": 0, "tracks": {"v": "V1"}, "values": {"src": "a.png"}}]}
    problems = validate(spec, FPS)
    assert problems and all(p.fix for p in problems) and any("not a number" in p.message for p in problems)


def test_beat_montage_cuts_on_beats():
    m = {"component": "beat_montage", "id": "m", "start": "beat:4", "tracks": {"main": "V1"},
         "values": {"sources": ["a.mp4", "b.mp4", "c.mp4"], "beats_per_shot": 3}}
    context = {"bpm": 128, "beat_offset": "0.21s"}
    spec = spec_with(m, {"id": "end", "source": "e.png", "track": "V1", "start": "after:m", "duration": 25})
    starts = resolved(spec, context)
    from mcp_kdenlive.edit import beat_frame
    beats = [beat_frame(n, FPS, 128, "0.21s") for n in (4, 7, 10, 13)]
    assert [starts[f"m.shot{i}"][1:] for i in range(3)] == [(beats[i], beats[i + 1] - beats[i]) for i in range(3)]
    assert starts["end"][1] == beats[3]
    problems = validate(spec, FPS)  # no beat grid
    assert problems[0].code == "no_beat_grid" and "context" in problems[0].fix


def test_each_without_beats_places_items_one_after_another():
    comp = {"id": "strip", "variables": [{"id": "files", "type": "list", "item": {"type": "path"}}],
            "tracks": ["main"],
            "clips": [{"id": "s", "each": {"var": "files"}, "source": "${item}", "track": "main", "start": "1s",
                       "duration": 10}]}
    spec = spec_with({"component": "strip", "id": "st", "start": 5, "tracks": {"main": "V1"},
                      "values": {"files": ["a.png", "b.png"]}}, components=[comp])
    assert check_component(comp) == []
    assert resolved(spec) == {"st.s0": ("V1", 30, 10), "st.s1": ("V1", 40, 10)}


# -- nesting -----------------------------------------------------------------------------------

def nest(depth):
    comps = [{"id": "leaf", "variables": [{"id": "src", "type": "path", "default": "leaf.png"}],
              "duration": 10, "tracks": ["r"],
              "clips": [{"id": "c", "source": "${src}", "track": "r", "start": 0, "duration": 10}]}]
    for d in range(1, depth):
        inner = comps[-1]["id"]
        comps.append({"id": f"level{d}", "variables": [{"id": "src", "type": "path", "default": "x.png"}],
                      "duration": "1s", "tracks": ["r"],
                      "clips": [{"id": "pre", "source": "${src}", "track": "r", "start": 0, "duration": 5},
                                {"component": inner, "id": "inner", "start": "after:pre", "tracks": {"r": "r"}}]})
    return comps


def test_nested_mounts_to_depth_three():
    comps = nest(3)
    spec = spec_with({"component": "level2", "id": "top", "start": "2s", "tracks": {"r": "V1"},
                      "values": {"src": "top.png"}}, components=comps)
    assert validate(spec, FPS) == []
    assert resolved(spec) == {"top.pre": ("V1", 50, 5), "top.inner.pre": ("V1", 55, 5),
                              "top.inner.inner.c": ("V1", 60, 10)}
    out, _ = expand(spec, fps=FPS)
    assert {c["from"]["mount"] for c in out["clips"]} == {"top"}
    assert [c["from"]["clip"] for c in out["clips"]] == ["pre", "inner.pre", "inner.inner.c"]
    assert fold(out, library=comps, fps=FPS)[0] == {k: v for k, v in spec.items() if k != "components"}


def test_component_cycle_is_a_problem():
    a = {"id": "a", "duration": 10, "tracks": ["r"], "clips": [{"component": "b", "id": "x", "start": 0,
                                                                 "tracks": {"r": "r"}}]}
    b = {"id": "b", "duration": 10, "tracks": ["r"], "clips": [{"component": "a", "id": "y", "start": 0,
                                                                 "tracks": {"r": "r"}}]}
    _, problems = expand(spec_with({"component": "a", "id": "m", "start": 0, "tracks": {"r": "V1"}},
                                   components=[a, b]), fps=FPS)
    [p] = problems
    assert p.code == "component_cycle" and "a -> b -> a" in p.message and p.fix


# -- check_component ------------------------------------------------------------------------------

GOOD = {"id": "card", "variables": [{"id": "src", "type": "path"}, {"id": "hold", "type": "time", "default": "1s"}],
        "duration": "${hold}", "tracks": ["v"],
        "clips": [{"id": "c", "source": "${src}", "track": "v", "start": 0, "duration": "${hold}"}]}


def broken(**changes):
    comp = copy.deepcopy(GOOD)
    for key, value in changes.items():
        if value is None:
            comp.pop(key)
        else:
            comp[key] = value
    return comp


@pytest.mark.parametrize("comp, code, fix_part", [
    (broken(clips=[{"id": "c", "source": "${srcc}", "track": "v", "start": 0, "duration": "${hold}"}]),
     "undeclared_variable", "Add {'id': 'srcc'"),
    (broken(variables=GOOD["variables"] + [{"id": "spare", "type": "string", "default": ""}]),
     "unused_variable", "Remove 'spare'"),
    (broken(variables=[{"id": "src", "type": "path"}, {"id": "hold", "type": "time", "default": "30s", "max": "10s"}]),
     "bad_default", "within max '10s'"),
    (broken(clips=GOOD["clips"] + [{"id": "d", "source": "d.png", "track": "v", "start": "after:cc", "duration": 5}]),
     "unknown_local_id", "anchors inside a component are local"),
    (broken(duration="0.5s"), "past_duration", "Shorten 'c' by 12 frames"),
    (broken(clips=[{"id": "c", "source": "${src}", "track": "w", "start": 0, "duration": "${hold}"}]),
     "unknown_role", "to one of v"),
    (broken(variables=[{"id": "src", "type": "picture"}, {"id": "hold", "type": "time", "default": "1s"}]),
     "bad_variable", "Set component 'card'.variables[0].type to one of"),
    (broken(variables=[{"id": "duration", "type": "time"}]), "bad_variable", "built in"),
    (broken(tracks=None), "missing_field", "Add component 'card'.tracks"),
    (broken(clip=1), "unknown_field", "Remove component 'card'.clip"),
    (broken(clips=GOOD["clips"] * 2), "duplicate_local_id", "unique name"),
])
def test_check_component_problems(comp, code, fix_part):
    problems = check_component(comp)
    assert code in [p.code for p in problems], problems
    p = next(p for p in problems if p.code == code)
    assert fix_part in p.fix and p.fix.endswith(".")


def test_library_components_are_clean_and_listed():
    for comp in load_library().values():
        assert check_component(comp, context=CTX) == []
    listed = {c["id"]: c for c in list_components()}
    assert set(listed) >= {"title_card", "lower_third", "beat_montage"}
    assert listed["title_card"]["variables"][0] == {"id": "source", "type": "path", "default": None, "required": True}
    assert listed["lower_third"]["tracks"] == ["bar", "text"]


# -- values -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("values, code, part", [
    ({"hold": "30s"}, "bad_value", "above max '20s'"),
    ({"entrance": "spin"}, "bad_value", "is not one of"),
    ({"hold": "soon"}, "bad_value", "is not a time"),
    ({"colour": "red"}, "unknown_value", "has no variable 'colour'"),
])
def test_values_outside_limits(values, code, part):
    _, problems = expand(spec_with(title(**values)), fps=FPS)
    p = next(p for p in problems if p.code == code)
    assert part in p.message and p.fix.startswith(("Set clips[0] (mount 't').values.", "Remove"))
    assert p.where.startswith("clips[0] (mount 't').values.")


def test_missing_required_value():
    mount = title()
    del mount["values"]["source"]
    _, problems = expand(spec_with(mount), fps=FPS)
    [p] = problems
    assert p.code == "missing_value" and "'source' (path)" in p.message and p.fix == \
        "Add clips[0] (mount 't').values.source."


@pytest.mark.parametrize("var, value, ok", [
    ({"type": "string", "maxLength": 3}, "abcd", False), ({"type": "string", "maxLength": 3}, "abc", True),
    ({"type": "number", "min": 0, "max": 10, "step": 2}, 3, False), ({"type": "number", "step": 2}, 4, True),
    ({"type": "color"}, "#12345", False), ({"type": "color"}, "#123456aa", True),
    ({"type": "boolean"}, 1, False), ({"type": "boolean"}, True, True),
    ({"type": "list", "item": {"type": "path"}, "maxItems": 1}, ["a", "b"], False),
    ({"type": "list", "item": {"type": "number"}}, [1, "x"], False),
])
def test_check_value_types(var, value, ok):
    assert (check_value(var, value) is None) == ok


def test_time_sums():
    assert time_value("0.5s+2s-3f", 25) == 60 and time_value("2s", 25) == "2s" and time_value(12, 25) == 12


# -- validate, fold, apply ---------------------------------------------------------------------------

def test_problems_inside_a_mount_name_mount_component_and_clip():
    spec = spec_with(lower(), {"id": "x", "source": "C:/m/x.mp4", "track": "V3", "start": "1s", "duration": 10})
    problems = validate(spec, FPS)
    [p] = problems
    assert p.code == "overlap" and "mount 'lt' (component 'lower_third', clip 'text')" in p.message
    spec = spec_with({**lower(), "tracks": {"bar": "V2", "text": "V9"}})
    p = validate(spec, FPS)[0]
    assert p.code == "unknown_track" and p.where.startswith("mount 'lt' (component 'lower_third', clip 'text')")


def test_fold_of_expand_returns_the_original():
    spec = spec_with(title("a", start=0), lower(start="after:a"),
                     {"id": "x", "source": "C:/m/x.mp4", "track": "V1", "start": "after:prev", "duration": 10})
    out, problems = expand(spec, fps=FPS, context=CTX)
    assert problems == []
    assert fold(out, fps=FPS, context=CTX) == (spec, [])
    inline = spec_with({"component": "card", "id": "c1", "start": 0, "tracks": {"v": "V1"},
                        "values": {"src": "a.png"}}, components=[GOOD])
    assert fold(expand(inline, fps=FPS)[0], library=[GOOD], fps=FPS)[0] == {k: v for k, v in inline.items()
                                                                           if k != "components"}


def test_fold_of_describe_output_and_hand_change():
    spec = spec_with(title("a", start=0), lower(start="after:a"))
    backend = MemoryBackend(fps=FPS)
    assert apply_edit(backend, spec, FPS, CTX).ok
    folded, problems = fold(describe(backend), context=CTX)
    assert problems == [] and sorted(c.get("component", "") for c in folded["clips"]) == ["lower_third", "title_card"]
    assert apply_edit(backend, folded, FPS, CTX).operations == []
    backend.begin("by hand")
    backend.trim_clip("lt.text", 0, 40)
    backend.commit()
    folded, problems = fold(describe(backend), context=CTX)
    [p] = problems
    assert p.code == "changed_by_hand" and p.where == "clip 'lt.text'" and "duration 40" in p.message
    assert "lt.text" in clips_by_id(folded) and any(c.get("component") == "title_card" for c in folded["clips"])


def test_apply_edit_with_mounts_is_idempotent():
    spec = spec_with(title("a", start=0), lower(start="after:a"))
    backend = MemoryBackend(fps=FPS)
    first = apply_edit(backend, spec, FPS, CTX)
    assert first.ok and [op.kind for op in first.operations].count("set_note") == 3
    assert apply_edit(backend, spec, FPS, CTX).summary == "No changes: the timeline already matches the spec."


def test_changing_one_value_changes_only_dependent_operations():
    spec = spec_with(title("a", start=0), lower(start="after:a"))
    backend = MemoryBackend(fps=FPS)
    apply_edit(backend, spec, FPS, CTX)
    spec["clips"][1]["values"]["side"] = "right"
    ops = apply_edit(backend, spec, FPS, CTX).operations
    assert sorted((op.kind, op.target) for op in ops) == [
        ("set_animation", "lt.text"), ("set_effect", "lt.bar"), ("set_note", "lt.bar"), ("set_note", "lt.text")]
    spec["clips"][0]["values"]["hold"] = "3s"  # the title grows, so the lower third moves after it
    ops = apply_edit(backend, spec, FPS, CTX).operations
    assert sorted({op.target for op in ops}) == ["a.title", "lt.bar", "lt.text"]
    assert {op.kind for op in ops if op.target.startswith("lt.")} == {"move_clip"}  # its own values did not change


def test_component_assertions_run_with_check_motion():
    spec = spec_with(title("a", start="1s", hold="1s"), lower(start="after:a"))
    assert check_motion(spec, [], FPS, context=CTX) == []
    strict = {**GOOD, "assertions": [{"kind": "endsBy", "clip": "c", "by": "0.5s"}]}
    spec = spec_with({"component": "card", "id": "c1", "start": "2s", "tracks": {"v": "V1"},
                      "values": {"src": "a.png"}}, components=[strict])
    [p] = check_motion(spec, [], FPS)
    assert p.code == "ends_late" and p.where == "mount 'c1' assertions[0]" and "c1.c" in p.message
    assert "frame 63" in p.message  # 'by' 0.5s counts from the mount start at frame 50


def test_bad_mounts():
    _, problems = expand(spec_with({"component": "title_card", "id": "t", "tracks": {"title": "V2"}, "colour": 1}))
    [p] = problems
    assert p.code == "bad_mount" and p.fix.startswith("Remove colour;")
    _, problems = expand(spec_with({"component": "title_card", "id": "t", "tracks": {"title": "V2"}}))
    assert problems[0].code == "bad_mount" and problems[0].fix == "Add start to clips[0] (mount 't')."
    _, problems = expand(spec_with(title(), {"component": "nope", "id": "n", "start": 0, "tracks": {}}))
    assert [p.code for p in problems] == ["unknown_component"] and "title_card" in problems[0].fix


# -- task 8 part D ------------------------------------------------------------------------------------

BADGE = {"id": "badge", "variables": [{"id": "src", "type": "path"}], "duration": 20, "tracks": ["v"],
         "clips": [{"id": "c", "source": "${src}", "track": "v", "start": 0, "duration": 20}]}


def badge_spec():
    return spec_with({"component": "badge", "id": "b1", "start": 0, "tracks": {"v": "V1"}, "values": {"src": "a.png"}},
                     {"component": "badge", "id": "b2", "start": "after:b1", "tracks": {"v": "V1"},
                      "values": {"src": "b.png"}},
                     lower(start=0), components=[BADGE])


def test_describe_output_folds_without_extra_arguments():
    backend = MemoryBackend(fps=FPS)
    assert apply_edit(backend, badge_spec(), FPS, CTX).ok
    folded, problems = fold(describe(backend), context=CTX)
    assert problems == [] and sorted(c.get("component") for c in folded["clips"]) == ["badge", "badge", "lower_third"]


def test_fold_without_a_component_folds_the_others_and_names_its_own_component():
    backend = MemoryBackend(fps=FPS)
    apply_edit(backend, badge_spec(), FPS, CTX)
    doc = describe(backend)
    for c in doc["clips"]:
        c["from"].pop("definitions", None)
    folded, problems = fold(doc, context=CTX)
    assert sorted(p.where for p in problems) == ["mount 'b1'", "mount 'b2'"]
    for p in problems:
        assert p.code == "cannot_fold" and "'badge'" in p.message and "lower_third" not in p.message
        assert "fold(spec, components=[...])" in p.fix and "badge.json" in p.fix
    assert [c.get("component") for c in folded["clips"] if "component" in c] == ["lower_third"]
    assert fold(doc, context=CTX, components=[BADGE])[1] == []


def test_assertions_name_a_mount():
    spec = badge_spec()
    ok = [{"kind": "before", "a": "b1", "b": "b2"}, {"kind": "endsBy", "clip": "b2", "by": 40},
          {"kind": "appearsBy", "clip": "b1", "by": 0, "min_opacity": 1}]
    assert check_motion(spec, ok, FPS, context=CTX) == []
    [p] = check_motion(spec, [{"kind": "before", "a": "b2", "b": "b1"}], FPS, context=CTX)
    assert p.code == "order"
    [p] = check_motion(spec, [{"kind": "endsBy", "clip": "lt", "by": 50}], FPS, context=CTX)
    assert p.code == "ends_late" and "'lt'" in p.message
    [p] = check_motion(spec, [{"kind": "holdsFor", "clip": "lt", "min": 10}], FPS, context=CTX)
    assert p.code == "mount_has_clips" and p.fix == "Set assertions[0].clip to one of lt.bar, lt.text."
    [p] = check_motion(spec, [{"kind": "endsBy", "clip": "nope", "by": 5}], FPS, context=CTX)
    assert p.code == "unknown_clip" and "b1" in p.fix and "lt" in p.fix
