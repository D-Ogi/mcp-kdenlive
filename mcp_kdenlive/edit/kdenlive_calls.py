"""The ``scriptBatch`` contract (scripting 3) on the Python side, shared by ``KdenliveBackend``
and the test fake so that both read references and ``expect`` the same way.

Source of the rules: ``src/scripting/scriptapi_batch.cpp`` of the 26.12 fork.

- A call is ``{"method": "scriptX", "args": [...], "expect": {...}}``.
- An argument ``{"$ref": i, "index": k, "key": "..."}`` is the value of earlier call ``i``:
  index first (``-1`` is the last item), then key; references work inside list arguments too.
  A reference to a failed call, an index outside the list or a missing key is an error of the
  call that holds it. A value from a reference may change between int and text as the slot
  needs; a literal argument is only converted from its text form (``"5"``, ``"true"``).
- ``expect``: ``{"index"|"key": part, "not": [v, ...], "equals": v}``. ``equals`` is loose
  (``"25"`` equals 25, ``"true"`` equals true) and an object matches as a subset. Unlike a
  reference, ``expect`` takes no negative index. A failed expect is a failed call.
- With a ``label`` the calls are one undo step; a failed call stops the batch (with
  ``stop_on_error``) and the step is undone (``rolled_back``).
"""

from __future__ import annotations

import base64
import json
import math
from dataclasses import dataclass, field
from typing import Any, Callable

MISSING = object()  # QJsonValue::Undefined: a key or index that is not there


def ref(index: int, key: str | None = None, item: int | None = None) -> dict:
    """``{"$ref": index}`` with an optional list ``item`` (``-1`` = last) and map ``key``."""
    r: dict[str, Any] = {"$ref": int(index)}
    if item is not None:
        r["index"] = int(item)
    if key is not None:
        r["key"] = key
    return r


def is_ref(value: Any) -> bool:
    if isinstance(value, dict):
        return "$ref" in value
    if isinstance(value, (list, tuple)):
        return any(is_ref(v) for v in value)
    return False


def text(value: Any) -> str:
    """Compact JSON text of a value, as the batch writes it in error messages."""
    if value is MISSING:
        return "null"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same(a: Any, b: Any) -> bool:
    """Strict JSON equality: a boolean is not a number, 25 equals 25.0."""
    if a is MISSING or b is MISSING:
        return False
    if _number(a) and _number(b):
        return float(a) == float(b)
    if type(a) is not type(b) and not (isinstance(a, (list, tuple)) and isinstance(b, (list, tuple))):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _loose_text(x: Any) -> str | None:
    if isinstance(x, str):
        return x
    if isinstance(x, bool):
        return "true" if x else "false"
    if _number(x):
        return f"{float(x):.15g}"
    return None  # null, missing, object, array: no loose match


def matches(got: Any, want: Any) -> bool:
    """``scriptBatchMatches``: equal, or "25" == 25 and "true" == true; an object matches as a subset."""
    if _same(got, want):
        return True
    if isinstance(want, dict) and isinstance(got, dict):
        return all(k in got and matches(got[k], v) for k, v in want.items())
    if isinstance(want, (list, tuple)) and isinstance(got, (list, tuple)):
        return len(want) == len(got) and all(matches(g, w) for g, w in zip(got, want))
    if _number(got) or _number(want):
        try:
            return float(str(_loose_text(got)).strip()) == float(str(_loose_text(want)).strip())
        except ValueError:
            return False
    a, b = _loose_text(got), _loose_text(want)
    return a is not None and a == b


def expect_error(expect: dict | None, value: Any) -> str | None:
    """``scriptBatchExpect``: None when ``value`` passes ``expect``, else the batch's error text."""
    if not expect:
        return None
    if "index" in expect:
        k = int(expect["index"])
        value = value[k] if isinstance(value, list) and 0 <= k < len(value) else MISSING
    if "key" in expect:
        value = value.get(expect["key"], MISSING) if isinstance(value, dict) else MISSING
    for bad in expect.get("not", []):
        if matches(value, bad):
            return f"expect failed: got {text(value)}"
    if "equals" in expect and not matches(value, expect["equals"]):
        return f"expect failed: wanted {text(expect['equals'])}, got {text(value)}"
    return None


class RefError(ValueError):
    pass


def resolve(value: Any, results: list[dict], current: int) -> Any:
    """Replace references in an argument by earlier results (``scriptBatchResolve``); ``RefError``."""
    if isinstance(value, (list, tuple)):
        return [resolve(v, results, current) for v in value]
    if not (isinstance(value, dict) and "$ref" in value):
        return value
    i = value["$ref"]
    if not isinstance(i, int) or isinstance(i, bool) or i < 0 or i >= current or i >= len(results):
        raise RefError(f"$ref {text(i)} does not name an earlier call")
    res = results[i]
    if not res.get("ok"):
        raise RefError(f"$ref {i}: call {i} ({res.get('method')}) failed: {res.get('error')}")
    out = res.get("value")
    if "index" in value:
        k = int(value["index"])
        if isinstance(out, list) and k < 0:
            k += len(out)
        if not isinstance(out, list) or not 0 <= k < len(out):
            raise RefError(f"$ref {i}: index {text(value['index'])} is not in the result {text(out)}")
        out = out[k]
    if "key" in value:
        if not isinstance(out, dict) or value["key"] not in out:
            raise RefError(f"$ref {i}: no key \"{value['key']}\" in the result {text(out)}")
        out = out[value["key"]]
    return out


# -- slot types (scriptapi.h of the fork), for the fake's argument conversion ----------------

SIGNATURES: dict[str, tuple[str, ...]] = {
    "scriptGetProjectPath": (), "scriptGetProjectFps": (), "scriptGetProjectResolutionWidth": (),
    "scriptGetProjectResolutionHeight": (), "scriptGetProjectProperty": ("str",),
    "scriptSetProjectProperty": ("str", "str"), "scriptImportMedia": ("strlist", "str"),
    "scriptGetAllClipIds": (), "scriptGetClipProperties": ("str",), "scriptGetAllTracksInfo": (),
    "scriptAddTrack": ("str", "bool"), "scriptInsertClip": ("str", "int", "int"),
    "scriptMoveClip": ("int", "int", "int"), "scriptResizeClip": ("int", "int", "bool"),
    "scriptDeleteTimelineClip": ("int",), "scriptGetClipsOnTrack": ("int",),
    "scriptGetTimelineClipInfo": ("int",), "scriptSlipClip": ("int", "int"),
    "scriptAddMix": ("int", "int", "int"), "scriptAddMixOfType": ("int", "int", "int", "str"),
    "scriptSetMixParam": ("int", "str", "str"), "scriptRemoveMix": ("int",), "scriptGetMixParams": ("int",),
    "scriptSetMixDuration": ("int", "int"),
    "scriptAddClipEffect": ("int", "str", "strlist", "strlist"), "scriptRemoveClipEffect": ("int", "str"),
    "scriptGetClipEffects": ("int",), "scriptGetClipEffectIds": ("int",), "scriptGetClipNote": ("int",),
    "scriptSetClipNote": ("int", "str"), "scriptBeginUndoGroup": ("str",), "scriptEndUndoGroup": (),
    "scriptCreateColorClip": ("str", "str", "int", "str"), "scriptGetVersion": (), "scriptGetUndoIndex": (),
    "scriptSetEffectParam": ("int", "str", "str", "str"), "scriptGetEffectParam": ("int", "str", "str"),
    "scriptSetClipSpeed": ("int", "double", "bool"), "scriptEnableTimeRemap": ("int", "bool"),
    "scriptSetTimeRemap": ("int", "str", "int", "str"), "scriptGetTimeRemap": ("int",), "scriptGetTrackName": ("int",),
    "scriptSetClipVolume": ("int", "double"), "scriptGetClipVolume": ("int",),
    "scriptSetAudioFade": ("int", "int", "int"), "scriptAddGuide": ("int", "str", "int"),
    "scriptGetGuides": (), "scriptDeleteGuide": ("int",), "scriptGetGroupInfo": ("int",),
    "scriptUndo": ("int",), "scriptUndoStatus": (), "scriptSaveProjectAs": ("str",),
}
DENIED_IN_GROUP = ("scriptNewProject", "scriptOpenProject", "scriptSetActiveSequence", "scriptCreateSequence",
                   "scriptSetProjectProfile", "scriptUndo", "scriptRedo")


def convert(value: Any, kind: str, from_ref: bool) -> Any:
    """``scriptBatchArg``: one argument to its slot type; ``ValueError`` with the batch's text."""
    if from_ref and kind == "int" and isinstance(value, str):
        try:
            value = int(value.strip())
        except ValueError:
            pass
    if from_ref and kind == "str" and _number(value):
        value = f"{float(value):.15g}"
    s = value.strip() if isinstance(value, str) else None
    if kind in ("int", "double"):
        try:
            d = float(s) if s is not None else (float(value) if _number(value) else None)
        except ValueError:
            d = None
        if d is None or not math.isfinite(d) or (kind == "int" and d != math.trunc(d)):
            raise ValueError(f"expected {'an integer' if kind == 'int' else 'a number'}, got {text(value)}")
        return int(d) if kind == "int" else d
    if kind == "bool":
        if isinstance(value, bool):
            return value
        if _number(value) and value in (0, 1):
            return value == 1
        if s in ("true", "1", "false", "0"):
            return s in ("true", "1")
        raise ValueError(f"expected true or false, got {text(value)}")
    if kind == "str":
        if isinstance(value, str):
            return value
        if _number(value):
            return f"{float(value):.15g}"
        if isinstance(value, bool):
            return "true" if value else "false"
        raise ValueError(f"expected a string, got {text(value)}")
    if kind == "strlist":
        if not isinstance(value, (list, tuple)) or not all(isinstance(v, str) or _number(v) for v in value):
            raise ValueError("expected an array of strings")
        return [v if isinstance(v, str) else f"{float(v):.17g}" for v in value]
    raise ValueError(f"parameter type {kind} is not supported in a batch")


# -- client methods (kdenlive_api.dbus_client) as batch calls ---------------------------------


def _effect_args(kid, effect, params=None):
    params = params or {}
    return [kid, effect, list(params), [str(v) for v in params.values()]]


def _param_args(kid, effect, name, value):
    value = str(value)
    if name == "shader_text" and "\n" in value:  # as the client: multi-line shader code goes base64
        value = "base64:" + base64.b64encode(value.encode("utf-8")).decode("ascii")
    return [kid, effect, name, value]


def _insert_args(bin_id, track, position, in_point=None, out_point=None):
    if in_point is None and out_point is None:
        return [bin_id, track, position]
    return [f"{bin_id}/{int(in_point)}/{int(out_point)}", track, position]


# python method -> (script method, argument shaping or None for "the same arguments")
SCRIPT: dict[str, tuple[str, Callable | None]] = {
    "get_project_path": ("scriptGetProjectPath", None),
    "get_project_fps": ("scriptGetProjectFps", None),
    "get_project_resolution_width": ("scriptGetProjectResolutionWidth", None),
    "get_project_resolution_height": ("scriptGetProjectResolutionHeight", None),
    "get_project_property": ("scriptGetProjectProperty", None),
    "set_project_property": ("scriptSetProjectProperty", lambda k, v: [k, str(v)]),
    "import_media": ("scriptImportMedia", lambda paths, folder="-1": [[str(p) for p in paths], folder or "-1"]),
    "get_undo_state": ("scriptGetUndoIndex", None),
    "create_color_clip": ("scriptCreateColorClip",
                          lambda name, color, duration, folder_id="-1": [name, color, int(duration), str(folder_id)]),
    "get_all_clip_ids": ("scriptGetAllClipIds", None),
    "get_clip_properties": ("scriptGetClipProperties", lambda b: [str(b)]),
    "get_all_tracks_info": ("scriptGetAllTracksInfo", None),
    "add_track": ("scriptAddTrack", lambda name, audio: [name, bool(audio)]),
    "insert_clip": ("scriptInsertClip", _insert_args),
    "move_clip": ("scriptMoveClip", None),
    "resize_clip": ("scriptResizeClip", None),
    "delete_timeline_clip": ("scriptDeleteTimelineClip", None),
    "get_clips_on_track": ("scriptGetClipsOnTrack", None),
    "get_timeline_clip_info": ("scriptGetTimelineClipInfo", None),
    "slip_clip": ("scriptSlipClip", None),
    "add_mix": ("scriptAddMix", None),
    "add_mix_of_type": ("scriptAddMixOfType", None),
    "set_mix_param": ("scriptSetMixParam", lambda kid, name, value: [kid, name, str(value)]),
    "remove_mix": ("scriptRemoveMix", None),
    "get_mix_params": ("scriptGetMixParams", None),
    "set_mix_duration": ("scriptSetMixDuration", None),
    "add_clip_effect": ("scriptAddClipEffect", _effect_args),
    "remove_clip_effect": ("scriptRemoveClipEffect", None),
    "get_clip_effects": ("scriptGetClipEffects", None),
    "get_clip_effect_ids": ("scriptGetClipEffectIds", None),
    "get_clip_note": ("scriptGetClipNote", None),
    "set_clip_note": ("scriptSetClipNote", None),
    "set_effect_param": ("scriptSetEffectParam", _param_args),
    "get_effect_param": ("scriptGetEffectParam", None),
    "set_clip_speed": ("scriptSetClipSpeed", lambda kid, speed, pitch=False: [kid, float(speed), bool(pitch)]),
    "get_track_name": ("scriptGetTrackName", None),
    "set_clip_volume": ("scriptSetClipVolume", lambda kid, db: [kid, float(db)]),
    "get_clip_volume": ("scriptGetClipVolume", None),
    "set_audio_fade": ("scriptSetAudioFade", None),
    "enable_time_remap": ("scriptEnableTimeRemap", None),
    "set_time_remap": ("scriptSetTimeRemap", None),
    "get_time_remap": ("scriptGetTimeRemap", None),
    "add_guide": ("scriptAddGuide", None),
    "get_guides": ("scriptGetGuides", None),
    "delete_guide": ("scriptDeleteGuide", None),
    "get_group_info": ("scriptGetGroupInfo", None),
    "begin_undo_group": ("scriptBeginUndoGroup", None),
    "end_undo_group": ("scriptEndUndoGroup", None),
}


def script_call(method: str, args: tuple | list) -> tuple[str, list]:
    """The batch form of a client method call: ``("scriptX", [args])``."""
    name, shape = SCRIPT[method]
    return name, (shape(*args) if shape else list(args))


@dataclass
class Call:
    """One client call of a plan: the client method, its arguments (references allowed), the
    expect, and what a failure means for the caller."""

    method: str
    args: tuple
    expect: dict | None = None
    clip: str | None = None
    message: Callable[[Any, str], str] | None = None  # (value, error) -> BackendError text
    undoable: bool = True
    op: int | None = None
    on_value: list = field(default_factory=list)  # callbacks with the value after the call


REFUSED = [False, -1]  # with the loose match also "false" and "-1"
