# Reference: components (`mcp_kdenlive.edit.components`)

A component is a reusable piece of an edit spec with declared variables, for example a lower third.
You mount it in `clips` with values; `expand` turns each mount into ordinary clips before anything else runs.
`validate`, `normalize`, `apply_edit`, `plan` and `check_motion` expand mounts for you and take a `library` keyword.
There is no expression language: a value is a whole variable, `${name}` inside a string, or a sum of times.

## Component fields

| Field | Required | Meaning |
|---|---|---|
| `id` | yes | Name used by mounts. |
| `variables` | no | List of `{id, type, default, ...}`. A variable without `default` is required. |
| `duration` | no | Time value (may use variables). The built-in `${duration}` is the mount's duration. |
| `tracks` | yes | Track roles, such as `["bar", "text"]`. Clips name a role in `track`. |
| `clips` | yes | Clips, `each` clips and nested mounts. Ids, `after:`/`with:` anchors and `prev` are local. |
| `markers` | no | Markers; `at` is local like a clip start. |
| `assertions` | no | Motion assertions in local terms; `check_motion` checks them for every mount. |
| `description` | no | One line for `list_components`. |

## Variable types

| Type | Limits | Value |
|---|---|---|
| `string` | `maxLength` | Text. |
| `number` | `min`, `max`, `step` | A number; `step` counts from `min` (or 0). |
| `color` | | `"#RRGGBB"` or `"#RRGGBBAA"`. |
| `boolean` | | `true` or `false`. |
| `enum` | `options` (required) | One of the options. |
| `time` | `min`, `max` (times) | A time value, such as `"2s"`. |
| `path` | | A file path. |
| `list` | `item` (a type, required), `minItems`, `maxItems` | Used by `each` clips. |

## References and time sums

| Write | Gives |
|---|---|
| `{"var": "side"}` | The value as it is, in place of any JSON value. |
| `{"var": "side", "map": {"left": -600, "right": 600}}` | The map entry for the value (`"true"`/`"false"` for booleans, `"null"` for an optional variable the mount does not give); `"*"` is the entry for any value without its own. |
| `{"var": "frame_width", "times": 0.0625, "plus": 10}` | A number variable times `times` plus `plus` (both optional), rounded to 3 decimals. `frame_width` and `frame_height` are built in: the spec's `frame_size`, else 1920 x 1080. |
| `"default": null` in a variable | The variable is optional: its value is null when the mount does not give it. |
| `"${name}"` | The value as it is (same as `{"var"}`). |
| `"Hello ${name}"` | The value as text inside the string. |
| `"0.5s+${hold}-2f"` | In `duration`, `in`, a local `start` and `animate` times: exact seconds summed, then rounded to frames once. |

## Mounts and positions

A mount is a `clips` entry: `{"component", "id", "start", "tracks": {role: track id}, "values", "duration"}`.

| Inside the component | Becomes |
|---|---|
| clip id `bar` | `<mount>.bar` (nested: `<mount>.<inner>.bar`) |
| `"start": "0.4s"` | `with:<mount>+10f` (counts from the mount start) |
| `"start": "after:bar+2f"` | `after:<mount>.bar+2f` |
| `"start": "beat:4"` | `beat:<k+4>` when the mount starts at `beat:<k>`; otherwise a problem |
| `each` over a list, no `beats` | `<id>0`, `<id>1`, ...: the first at the clip's start, each next one `after:` the one before |
| `each` with `"beats": n` | clip `i` starts on local beat `start + i*n` and lasts until the next one; needs `context` |

Outside the mount, `with:<mount>` is its start, `after:<mount>` its end, and `after:prev` after a mount means the mount.
In motion assertions a mount id works as a clip id (see `checks.md`).
Each produced clip keeps a `from` note (`component`, `mount`, `values`, `start`, `tracks`, `clip`).
`apply_edit` stores it with `set_note`, and `describe` returns it, so `fold` can put the mount back.
For a component defined in the spec's own `components`, the first clip's note also keeps the definition
(`definitions`), so `describe` output folds without passing the components again. `fold` handles each mount
on its own: a mount whose component is not available stays expanded with `cannot_fold`, and its fix line
says to pass `fold(spec, components=[...])` or `library=...`.
Problems inside a mount name it as `mount 'lt' (component 'lower_third', clip 'text')`.

## Library

Lookup order: the spec's own `components`, then `library` (a folder of `*.json`, a list of folders,
or a list of component dicts), then the built-in folder `mcp_kdenlive/edit/library`:
`title_card` (entrance, hold, exit), `lower_third` (bar and text, staggered) and
`beat_montage` (shots cut on consecutive beats).

### The bar of `lower_third`

As it comes, the bar needs no file: it is a colour clip (`color:` and `bar_color`, default
`#1d3557`) with a rect `mask` that leaves a box in the lower left, sized for the spec's frame size:
x 6.25 % and width 52 % of the frame width, y 76.85 % and height 12 % of the frame height (120, 830,
998, 130 at 1920x1080). The mask's `x` slides in from `side` (by 31.25 % of the frame width), so the
bar slides although the colour clip itself stays; in Kdenlive it is the clip's Rect mask effect, editable
in the effect panel. The motion checks, `key_frames` and `landing_frames` read the clip's transform
only: for them this bar does not move (no fastest move; its landing is the start of the fade-out).
The size comes from the project's frame size, else the spec's `frame_size`, else 1920 x 1080.

`bar_source` gives a picture in its place (then there is no mask, and the clip itself slides 600 px). A
picture clip is scaled to fit the frame and centred, like every picture in a spec. So `bar_source` must
be a picture of the frame size (1920x1080 for a 1080p spec), transparent except the bar, with the bar
drawn where it must show: for example lower left, x 120 to 1120 and y 830 to 960. A bar picture of the
bar's own size (1000x130) is stretched to the full width in the middle of the frame.

`text_source` is a title made with `title_clip(..., box=(x, y, w, h))` with the box inside the bar, for
example `box=(160, 850, 920, 90)` at 1920x1080. The bar and the text slide in from `side` by different
amounts (the bar 480 or 600 px, the text 40 px), so they line up only when both have settled, 0.45 s
after the mount starts.

## Functions and types in `mcp_kdenlive.edit`

### `expand`

```text
expand(spec: dict, library: Any = None, fps: float | None = None, context: dict | None = None, check: bool = True, frame_size: tuple[int, int] | None = None) -> tuple[dict, list[Problem]]
```

Return `(spec with mounts expanded to clips, problems)`. The input is not changed.

```python runnable
from mcp_kdenlive.edit import expand, normalize

FPS = 25
context = {"bpm": 120, "beat_offset": 0}
spec = {
    "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "V3", "kind": "video"}],
    "clips": [
        {"component": "beat_montage", "id": "cuts", "start": "beat:0", "tracks": {"main": "V1"},
         "values": {"sources": ["C:/media/a.mp4", "C:/media/b.mp4"], "beats_per_shot": 4}},
        {"component": "lower_third", "id": "lt", "start": "with:cuts+1s", "tracks": {"bar": "V2", "text": "V3"},
         "values": {"text_source": "C:/media/name.kdenlivetitle", "side": "right"}, "duration": "3s"},
        {"id": "end", "source": "C:/media/end.png", "track": "V1", "start": "after:cuts", "duration": "1s"},
    ],
}
expanded, problems = expand(spec, fps=FPS, context=context)
print(problems)
for c in expanded["clips"]:
    print(c["id"], c["track"], c["start"], c["duration"])
print({c["id"]: c["start"] for c in normalize(spec, FPS, context)["clips"]})
```

```text output
[]
cuts.shot0 V1 beat:0 50
cuts.shot1 V1 beat:4 50
lt.bar V2 with:lt 3s
lt.text V3 with:lt.bar+4f 71
end V1 after:cuts 1s
{'cuts.shot0': 0, 'cuts.shot1': 50, 'end': 100, 'lt.bar': 25, 'lt.text': 29}
```

### `fold`

```text
fold(spec: dict, library: Any = None, fps: float | None = None, context: dict | None = None, components: list[dict] | None = None) -> tuple[dict, list[Problem]]
```

Put mounts back where produced clips still match their component.

```python runnable
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, fold

backend = MemoryBackend(fps=FPS)
print(apply_edit(backend, spec, FPS, context).summary)
folded, problems = fold(describe(backend), context=context)
print([c.get("component", c["id"]) for c in folded["clips"]], problems)
backend.begin("by hand")
backend.move_clip("lt.text", "V3", 40)
backend.commit()
folded, problems = fold(describe(backend), context=context)
print(problems[0].message)
```

```text output
Applied 15 operation(s) as one undo step 'apply_edit': 3 add_track, 5 insert_clip, 2 set_animation, 1 add_effect, 4 set_note.
['beat_montage', 'end', 'lower_third'] []
mount 'lt' stays expanded: clip 'lt.text' has start 40, component 'lower_third' gives 29
```

### `check_component`

```text
check_component(component: Any, fps: float = 25, context: dict | None = None, library: Any = None) -> list[Problem]
```

Problems in one component definition, each with a fix line. Empty means usable.

```python runnable
from mcp_kdenlive.edit import check_component

card = {"id": "card", "variables": [{"id": "src", "type": "path"},
                                    {"id": "hold", "type": "time", "default": "30s", "max": "10s"}],
        "duration": "1s", "tracks": ["v"],
        "clips": [{"id": "c", "source": "${src}", "track": "v", "start": 0, "duration": "${hold}"},
                  {"id": "d", "source": "${dst}", "track": "v", "start": "after:x", "duration": 5}]}
for p in check_component(card):
    print(p.code, "|", p.fix)
```

```text output
bad_default | Set component 'card'.variables[1].default to a value within max '10s'.
undeclared_variable | Add {'id': 'dst', 'type': ...} to component 'card'.variables, or remove the reference.
unknown_local_id | Point component 'card'.clips[1].start at one of c, d; anchors inside a component are local.
```

### `list_components`

```text
list_components(library: Any = None) -> list[dict]
```

`{id, description, variables: [{id, type, default, required}], duration, tracks}` per component.

```python runnable
from mcp_kdenlive.edit import list_components
for c in list_components():
    print(c["id"], c["tracks"], c["duration"], [(v["id"], v["type"], v["default"]) for v in c["variables"]])
```

```text output
beat_montage ['main'] None [('sources', 'list', None), ('beats_per_shot', 'number', 4)]
lower_third ['bar', 'text'] 4s [('text_source', 'path', None), ('bar_color', 'color', '#1d3557'), ('bar_source', 'path', None), ('side', 'enum', 'left')]
title_card ['title'] 0.5s+${hold}+0.5s [('source', 'path', None), ('hold', 'time', '2s'), ('entrance', 'enum', 'rise')]
```

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `bad_component` | components.py | Write the component as {'id', 'variables', 'duration', 'tracks', 'clips'}. |
| `bad_default` | components.py | Set {where}.default to a value within {_limits_text(var)}. |
| `bad_local_id` | components.py | Set {at}.clips[{i}].id to a name without dots. |
| `bad_mount` | components.py | Add {', '.join(missing)} to {where}. |
| `bad_mount` | components.py | Remove {', '.join(unknown)}; mount fields are {', '.join(MOUNT_FIELDS)}. |
| `bad_position` | components.py | Set {at}.start to 'beat:0' or another 'beat:<n>'. |
| `bad_position` | components.py | Set {where} to a time or a local anchor. |
| `bad_time` | components.py | Fix the time values of {at}. |
| `bad_time` | components.py | Set {where}.duration to a time. |
| `bad_type` | components.py | Set spec.components to a list. |
| `bad_value` | components.py | Set {at}.beats to 1 or more. |
| `bad_value` | components.py | Set {where}.values to {variable id: value}. |
| `bad_value` | components.py | Set {where}.values.{name} to a value within {_limits_text(var)}. |
| `bad_variable` | components.py | Remove the second '{vid}' from {at}.variables. |
| `bad_variable` | components.py | Rename {where}.id; {', '.join(BUILTIN_VARS)} are built in. |
| `bad_variable` | components.py | Set {where}.id to letters, digits and underscores. |
| `bad_variable` | components.py | Set {where}.item to {'type': 'path'} or another type that is not list. |
| `bad_variable` | components.py | Set {where}.options to a list of allowed values. |
| `bad_variable` | components.py | Set {where}.type to one of {', '.join(VAR_TYPES)}. |
| `beat_needs_beat_start` | components.py | Start mount '{mount_gid}' at 'beat:<n>'. |
| `cannot_fold` | components.py | Keep the clips expanded. |
| `cannot_fold` | components.py | Pass the definition with fold(spec, components=[...]) or a folder with {missing[0]}.json as library=..., then fold again. |
| `cannot_fold` | components.py | {ep[0].fix} Then fold again. |
| `cannot_fold` | components.py | {own[0].fix} Then fold again. |
| `changed_by_hand` | components.py | Set {fld} of '{cid}' back to {exp} to fold it, or keep it expanded. |
| `component_cycle` | components.py | Remove the mount of '{cid}' from component '{stack[-1]}'. |
| `duplicate_id` | components.py | Set {where}.id to a unique name without dots. |
| `duplicate_local_id` | components.py | Rename {at}.clips[{i}].id to a unique name. |
| `missing_field` | components.py | Add {at}.{key} as a {kind.__name__}. |
| `missing_value` | components.py | Add {where}.values.{name}. |
| `no_beat_grid` | components.py | Pass context={'bpm': ..., 'beat_offset': ...} and start mount '{gid}' at 'beat:<n>'. |
| `no_prev` | components.py | Set {where} to 0 or to a local anchor. |
| `past_duration` | components.py | Shorten '{local}' by {end - mount['duration']} frames or lengthen {at}.duration. |
| `too_deep` | components.py | Flatten the components so mounts nest less deeply. |
| `undeclared_variable` | components.py | Add {'id': '{name}', 'type': ...} to {at}.variables, or remove the reference. |
| `undeclared_variable` | components.py | Add {at}.duration; the built-in 'duration' is the mount's duration. |
| `unknown_component` | components.py | Set {where}.component to one of {', '.join(sorted(ctx.library)) or '(none)'}, or add it to spec.components or the library. |
| `unknown_field` | components.py | Remove it; variable fields are {', '.join(sorted(VAR_FIELDS))}. |
| `unknown_field` | components.py | Remove {at}.{key}; fields are {', '.join(COMPONENT_FIELDS)}. |
| `unknown_local_id` | components.py | Point {at}.clips[{i}].start at one of {', '.join(local_ids)}; anchors inside a component are local. |
| `unknown_local_id` | components.py | Point {where} at one of {', '.join(local_map) or '(none)'}. |
| `unknown_role` | components.py | Set {at}.clips[{i}].track to one of {', '.join(sorted(roles))}. |
| `unknown_role` | components.py | Use one of {', '.join(sorted(roles))} or add '{role}' to {at}.tracks. |
| `unknown_value` | components.py | Remove {where}.values.{name}; variables are {', '.join(declared) or '(none)'}. |
| `unmapped_role` | components.py | Add '{role}': <track id> to {where}.tracks. |
| `unused_variable` | components.py | Remove '{name}' from {at}.variables, or use it with {'var': '{name}'}. |
