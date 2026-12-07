"""Components: reusable pieces of an edit spec with declared variables (plan item M8).

Rules implemented here:

- A component is ``{"id", "variables", "duration", "tracks", "clips", "markers",
  "assertions", "description"}``. ``tracks`` lists track roles; clips name a role in
  ``track``. ``duration`` is optional when the clips' own layout gives the end.
- Variable types: ``string`` (``maxLength``), ``number`` (``min``, ``max``, ``step``),
  ``color`` (``"#RRGGBB"`` or ``"#RRGGBBAA"``), ``boolean``, ``enum`` (``options``),
  ``time`` (a time value; ``min``, ``max``), ``path`` and ``list`` (``item``: a variable
  type without ``id``; ``minItems``, ``maxItems``). A variable without ``default`` is required;
  one with ``"default": null`` is optional (its value is null when the mount does not give it).
- Built-in variables: ``duration`` (the mount's duration, when the component declares
  one or the mount gives one), ``item`` and ``index`` inside an ``each`` clip, and
  ``frame_width`` and ``frame_height`` (the spec's ``frame_size``, else 1920 x 1080).
- References: ``{"var": "name"}`` in place of any JSON value; ``{"var": "name", "map":
  {...}}`` picks the entry for the value (enum options, ``"true"``/``"false"``, ``"null"``
  for an optional variable not given; ``"*"`` for any value without its own entry);
  ``{"var": "name", "times": k, "plus": c}`` is a number variable times ``k`` plus ``c``
  (``{"var": "frame_width", "times": 0.5}`` is the middle of the frame);
  ``${name}`` inside a string. A string that is only ``${name}`` takes the value as it is.
- Time arithmetic is limited to sums of time values (``"0.5s+${hold}-2f"``), the same
  offsets positions allow. A sum is added in exact seconds and rounded to frames once
  (``"0.5s+2s+0.5s"`` is 75 frames at 25 fps, not 13 + 50 + 13). Sums in ``duration``, ``in``, ``animate`` times and local
  ``start`` become whole frames when the component is expanded.
- Inside a component, clip ids, ``after:``/``with:`` anchors, ``prev`` and track roles are
  local. A local start that is a time counts from the mount start; ``beat:<n>`` counts
  beats from the mount's own ``beat:<k>`` start.
- ``each`` repeats a clip over a list variable: ids ``<id>0``, ``<id>1``, ...; the first
  takes the clip's start and the others start after the one before. With ``beats`` (a
  number of beats per clip) clip ``i`` starts on local beat ``n + i * beats`` and lasts
  until the next one; this needs ``context`` with ``bpm``.
- A mount is a ``clips`` entry ``{"component", "id", "start", "tracks", "values",
  "duration"}``. Produced clips get ids ``<mount>.<local id>`` (nested: ``a.b.c``) and a
  ``from`` note ``{"component", "mount", "values", "start", "tracks"[, "duration"],
  "clip"}`` naming the top-level mount, so ``fold`` can put the mount back.
- ``expand`` adds a ``mounts`` table (``id``, ``start``, ``duration`` in frames, ``prev``).
  Positions treat a mount id as one span: ``with:<mount>`` is its start and
  ``after:<mount>`` its end, and ``prev`` after a mount means the mount.
- Components come from ``spec["components"]``, then from ``library`` (a folder, a list of
  folders, or a list of component dicts), then from the built-in ``library`` folder next
  to this module. The first component with an id wins.
"""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .positions import _BEAT_RE, _split_named, beat_frame
from .spec import DEFAULT_FRAME_SIZE, Problem, TimeFormatError, exact_fps, parse_seconds, parse_time, round_half_up

BUILTIN_LIBRARY = Path(__file__).resolve().parent / "library"
VAR_TYPES = ("string", "number", "color", "boolean", "enum", "time", "path", "list")
BUILTIN_VARS = ("duration", "item", "index", "frame_width", "frame_height")
FRAME_VARS = {"frame_width", "frame_height"}
COMPONENT_FIELDS = ("id", "description", "variables", "duration", "tracks", "clips", "markers", "assertions")
MOUNT_FIELDS = ("component", "id", "start", "tracks", "values", "duration")
VAR_FIELDS = {"id", "type", "default", "label", "description", "maxLength", "min", "max", "step", "options",
              "item", "minItems", "maxItems"}
MAX_DEPTH = 8
_REF = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}")
_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}([0-9A-Fa-f]{2})?$")
_TIME_KEYS = ("duration", "in")
_TRACK_TIME_KEYS = ("start", "duration")


def is_mount(entry: Any) -> bool:
    """True if a ``clips`` entry mounts a component."""
    return isinstance(entry, dict) and "component" in entry


def has_components(spec: Any) -> bool:
    """True if the spec defines components or mounts one."""
    if not isinstance(spec, dict):
        return False
    clips = spec.get("clips")
    return "components" in spec or (isinstance(clips, list) and any(is_mount(c) for c in clips))


# -- library ---------------------------------------------------------------------------------

def _load_dir(folder: Path) -> list[dict]:
    out = []
    for f in sorted(folder.glob("*.json")):
        data = json.loads(f.read_text(encoding="utf-8"))
        out += data if isinstance(data, list) else [data]
    return out


def load_library(library: Any = None, spec: dict | None = None) -> dict[str, dict]:
    """Components by id: the spec's own first, then ``library``, then the built-in folder."""
    found: list[dict] = []
    if isinstance(spec, dict) and isinstance(spec.get("components"), list):
        found += [c for c in spec["components"] if isinstance(c, dict)]
    sources = library if isinstance(library, (list, tuple)) else [library] if library is not None else []
    for src in sources:
        if isinstance(src, dict):
            found.append(src)
        else:
            found += _load_dir(Path(src))
    found += _load_dir(BUILTIN_LIBRARY) if BUILTIN_LIBRARY.is_dir() else []
    out: dict[str, dict] = {}
    for c in found:
        if isinstance(c.get("id"), str):
            out.setdefault(c["id"], c)
    return out


def list_components(library: Any = None) -> list[dict]:
    """``{id, description, variables: [{id, type, default, required}], duration, tracks}`` per component."""
    out = []
    for cid, c in sorted(load_library(library).items()):
        out.append({
            "id": cid,
            "description": c.get("description", ""),
            "variables": [{"id": v.get("id"), "type": v.get("type"), "default": v.get("default"),
                           "required": "default" not in v} for v in c.get("variables", []) if isinstance(v, dict)],
            "duration": c.get("duration"),
            "tracks": list(c.get("tracks", [])),
        })
    return out


# -- variables and references ------------------------------------------------------------------

def time_value(value: Any, fps: float) -> Any:
    """A time value, or a sum such as ``"0.5s+2s-3f"`` as whole frames. Raise TimeFormatError."""
    if not isinstance(value, str):
        parse_time(value, fps)
        return value
    text = value.strip()
    parts = re.split(r"(?<=[0-9sf])([+-])(?=[0-9])", text)
    if len(parts) == 1:
        parse_time(text, fps)
        return value
    total = parse_seconds(parts[0], fps)  # exact seconds, rounded to frames once at the end
    for sign, token in zip(parts[1::2], parts[2::2]):
        total += parse_seconds(token, fps) * (1 if sign == "+" else -1)
    return round_half_up(total * exact_fps(fps))


REF_KEYS = {"var", "map", "times", "plus"}


def _refs(obj: Any, out: set[str]) -> set[str]:
    if isinstance(obj, dict):
        if isinstance(obj.get("var"), str) and set(obj) <= REF_KEYS:
            out.add(obj["var"])
            for v in (obj.get("map") or {}).values():
                _refs(v, out)
            return out
        for v in obj.values():
            _refs(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _refs(v, out)
    elif isinstance(obj, str):
        out.update(_REF.findall(obj))
    return out


class _SubstError(Exception):
    def __init__(self, name: str, message: str, fix: str):
        super().__init__(message)
        self.name, self.message, self.fix = name, message, fix


def _arithmetic(name: str, value: Any, times: Any, plus: Any) -> int | float:
    """``value * times + plus`` for ``{"var", "times", "plus"}``, rounded to 3 decimals."""
    def number(n: Any) -> bool:
        return isinstance(n, (int, float)) and not isinstance(n, bool)
    if not number(value):
        raise _SubstError(name, f"'{name}' is {value!r}, not a number, so it cannot take times or plus",
                          "Use times and plus only with a number variable, such as frame_width.")
    if not (number(times) and number(plus)):
        raise _SubstError(name, f"times {times!r} or plus {plus!r} of '{name}' is not a number",
                          "Set times and plus to numbers, such as {'var': 'frame_width', 'times': 0.5}.")
    result = round(value * times + plus, 3)
    return int(result) if result == int(result) else result


def substitute(obj: Any, env: dict[str, Any]) -> Any:
    """Replace ``{"var"}`` references and ``${name}`` in strings with values from ``env``."""
    if isinstance(obj, dict):
        if isinstance(obj.get("var"), str) and set(obj) <= REF_KEYS:
            name = obj["var"]
            if name not in env:
                raise _SubstError(name, f"variable '{name}' has no value", f"Declare '{name}' in variables.")
            value = env[name]
            if "map" in obj:
                key = ("true" if value else "false") if isinstance(value, bool) else \
                    "null" if value is None else str(value)
                if key not in obj["map"] and "*" not in obj["map"]:
                    raise _SubstError(name, f"map for '{name}' has no entry '{key}'",
                                      f"Add '{key}' (or '*', any other value) to the map of '{name}'.")
                return substitute(copy.deepcopy(obj["map"].get(key, obj["map"].get("*"))), env)
            if "times" in obj or "plus" in obj:
                return _arithmetic(name, value, obj.get("times", 1), obj.get("plus", 0))
            return copy.deepcopy(value)
        return {k: substitute(v, env) for k, v in obj.items()}
    if isinstance(obj, list):
        return [substitute(v, env) for v in obj]
    if isinstance(obj, str):
        whole = _REF.fullmatch(obj)
        if whole:
            return substitute({"var": whole.group(1)}, env)

        def one(m: re.Match) -> str:
            value = substitute({"var": m.group(1)}, env)
            if isinstance(value, (list, dict)):
                raise _SubstError(m.group(1), f"'{m.group(1)}' is a list and cannot go inside text",
                                  f"Use {{\"var\": \"{m.group(1)}\"}} or an 'each' clip instead of ${{{m.group(1)}}}.")
            return str(value).lower() if isinstance(value, bool) else str(value)
        return _REF.sub(one, obj)
    return obj


def _limits_text(var: dict) -> str:
    keys = [k for k in ("maxLength", "min", "max", "step", "options", "minItems", "maxItems") if k in var]
    return ", ".join(f"{k} {var[k]!r}" for k in keys) or "its type"


def check_value(var: dict, value: Any, fps: float = 25) -> str | None:
    """None if ``value`` fits the variable, else a short reason."""
    t = var.get("type")
    if t in ("string", "path"):
        if not isinstance(value, str) or (t == "path" and not value.strip()):
            return f"is not a {'non-empty ' if t == 'path' else ''}string"
        if t == "string" and "maxLength" in var and len(value) > var["maxLength"]:
            return f"has {len(value)} characters, more than maxLength {var['maxLength']}"
    elif t == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "is not a number"
        if "min" in var and value < var["min"]:
            return f"is below min {var['min']}"
        if "max" in var and value > var["max"]:
            return f"is above max {var['max']}"
        if var.get("step"):
            steps = (value - var.get("min", 0)) / var["step"]
            if abs(steps - round(steps)) > 1e-9:
                return f"is not a multiple of step {var['step']} from {var.get('min', 0)}"
    elif t == "color":
        if not isinstance(value, str) or not _COLOR.match(value):
            return "is not a colour like '#RRGGBB' or '#RRGGBBAA'"
    elif t == "boolean":
        if not isinstance(value, bool):
            return "is not true or false"
    elif t == "enum":
        if value not in var.get("options", []):
            return f"is not one of {var.get('options', [])}"
    elif t == "time":
        try:
            frames = time_value(value, fps)
            frames = frames if isinstance(frames, int) else parse_time(frames, fps)
        except TimeFormatError:
            return "is not a time such as '2s' or 50"
        for key, cmp in (("min", lambda a, b: a < b), ("max", lambda a, b: a > b)):
            if key in var and cmp(frames, parse_time(var[key], fps)):
                return f"is {'below' if key == 'min' else 'above'} {key} {var[key]!r}"
    elif t == "list":
        if not isinstance(value, list):
            return "is not a list"
        if "minItems" in var and len(value) < var["minItems"]:
            return f"has {len(value)} items, fewer than minItems {var['minItems']}"
        if "maxItems" in var and len(value) > var["maxItems"]:
            return f"has {len(value)} items, more than maxItems {var['maxItems']}"
        for i, item in enumerate(value):
            reason = check_value(var.get("item") or {}, item, fps)
            if reason:
                return f"item {i} {reason}"
    else:
        return f"has unknown type {t!r}"
    return None


# -- component checks ----------------------------------------------------------------------------

def _variables(component: dict) -> list[dict]:
    v = component.get("variables", [])
    return [x for x in v if isinstance(x, dict)] if isinstance(v, list) else []


def _clip_templates(component: dict) -> list[dict]:
    clips = component.get("clips", [])
    return [c for c in clips if isinstance(c, dict)] if isinstance(clips, list) else []


def check_component(component: Any, fps: float = 25, context: dict | None = None,
                    library: Any = None) -> list[Problem]:
    """Problems in one component definition, each with a fix line. Empty means usable."""
    if not isinstance(component, dict):
        return [Problem("bad_component", "component", "a component must be an object",
                        "Write the component as {'id', 'variables', 'duration', 'tracks', 'clips'}.")]
    cid = component.get("id", "?")
    at = f"component '{cid}'"
    problems: list[Problem] = []
    for key in component:
        if key not in COMPONENT_FIELDS:
            problems.append(Problem("unknown_field", f"{at}.{key}", f"components have no field '{key}'",
                                    f"Remove {at}.{key}; fields are {', '.join(COMPONENT_FIELDS)}."))
    for key, kind in (("id", str), ("tracks", list), ("clips", list)):
        if not isinstance(component.get(key), kind):
            problems.append(Problem("missing_field", f"{at}.{key}", f"'{key}' is missing or not a {kind.__name__}",
                                    f"Add {at}.{key} as a {kind.__name__}."))
    if problems:
        return problems
    declared: dict[str, dict] = {}
    for i, var in enumerate(_variables(component)):
        where = f"{at}.variables[{i}]"
        vid = var.get("id")
        if not isinstance(vid, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", vid):
            problems.append(Problem("bad_variable", f"{where}.id", f"variable id {vid!r} is not a name",
                                    f"Set {where}.id to letters, digits and underscores."))
            continue
        if vid in BUILTIN_VARS:
            problems.append(Problem("bad_variable", f"{where}.id", f"'{vid}' is a built-in variable",
                                    f"Rename {where}.id; {', '.join(BUILTIN_VARS)} are built in."))
            continue
        if vid in declared:
            problems.append(Problem("bad_variable", f"{where}.id", f"variable '{vid}' is declared twice",
                                    f"Remove the second '{vid}' from {at}.variables."))
            continue
        if var.get("type") not in VAR_TYPES:
            problems.append(Problem("bad_variable", f"{where}.type", f"type {var.get('type')!r} is unknown",
                                    f"Set {where}.type to one of {', '.join(VAR_TYPES)}."))
            continue
        extra = set(var) - VAR_FIELDS
        if extra:
            problems.append(Problem("unknown_field", f"{where}.{sorted(extra)[0]}",
                                    f"variables have no field '{sorted(extra)[0]}'",
                                    f"Remove it; variable fields are {', '.join(sorted(VAR_FIELDS))}."))
        if var["type"] == "enum" and not (isinstance(var.get("options"), list) and var["options"]):
            problems.append(Problem("bad_variable", f"{where}.options", "an enum needs options",
                                    f"Set {where}.options to a list of allowed values."))
            continue
        if var["type"] == "list" and var.get("item", {}).get("type") not in [t for t in VAR_TYPES if t != "list"]:
            problems.append(Problem("bad_variable", f"{where}.item", "a list needs an item type",
                                    f"Set {where}.item to {{'type': 'path'}} or another type that is not list."))
            continue
        declared[vid] = var
        if "default" in var and var["default"] is not None:  # a default of null: the variable is optional
            reason = check_value(var, var["default"], fps)
            if reason:
                problems.append(Problem("bad_default", f"{where}.default", f"default {var['default']!r} {reason}",
                                        f"Set {where}.default to a value within {_limits_text(var)}."))
    used = _refs({k: v for k, v in component.items() if k != "variables"}, set())
    allowed = set(declared) | {"duration"} if ("duration" in component) else set(declared)
    each_names = {"item", "index"} if any("each" in c for c in _clip_templates(component)) else set()
    for name in sorted(used - allowed - each_names - {"duration"} - FRAME_VARS):
        problems.append(Problem("undeclared_variable", at, f"'{name}' is used but not declared",
                                f"Add {{'id': '{name}', 'type': ...}} to {at}.variables, or remove the reference."))
    if "duration" in used and "duration" not in component:
        problems.append(Problem("undeclared_variable", at, "'duration' is used but the component has no duration",
                                f"Add {at}.duration; the built-in 'duration' is the mount's duration."))
    for name in sorted(set(declared) - used):
        problems.append(Problem("unused_variable", f"{at}.variables", f"variable '{name}' is never used",
                                f"Remove '{name}' from {at}.variables, or use it with {{'var': '{name}'}}."))
    roles = set(component["tracks"])
    local_ids: list[str] = []
    for i, c in enumerate(_clip_templates(component)):
        lid = c.get("id")
        if not isinstance(lid, str) or "." in lid:
            problems.append(Problem("bad_local_id", f"{at}.clips[{i}].id", f"local id {lid!r} is not usable",
                                    f"Set {at}.clips[{i}].id to a name without dots."))
            continue
        if lid in local_ids:
            problems.append(Problem("duplicate_local_id", f"{at}.clips[{i}].id", f"local id '{lid}' is used twice",
                                    f"Rename {at}.clips[{i}].id to a unique name."))
        local_ids.append(lid)
        if "component" in c:
            for role in (c.get("tracks") or {}).values():
                if role not in roles:
                    problems.append(Problem("unknown_role", f"{at}.clips[{i}].tracks", f"role '{role}' is not in tracks",
                                            f"Use one of {', '.join(sorted(roles))} or add '{role}' to {at}.tracks."))
        elif c.get("track") not in roles:
            problems.append(Problem("unknown_role", f"{at}.clips[{i}].track",
                                    f"track role {c.get('track')!r} is not in tracks",
                                    f"Set {at}.clips[{i}].track to one of {', '.join(sorted(roles))}."))
    names = set(local_ids) | {f"{lid}{n}" for lid in local_ids for n in range(64)}
    for i, c in enumerate(_clip_templates(component)):
        start = c.get("start")
        if isinstance(start, str):
            m = re.match(r"^(after:|with:)(.+)$", start.strip())
            if m and m.group(2) != "prev" and _split_named(_REF.sub("0", m.group(2)), lambda n: n in names, fps) is None:
                problems.append(Problem("unknown_local_id", f"{at}.clips[{i}].start",
                                        f"'{start}' names no clip of this component",
                                        f"Point {at}.clips[{i}].start at one of {', '.join(local_ids)}; "
                                        "anchors inside a component are local."))
    if not problems and "duration" in component:
        problems += _check_extent(component, declared, fps, context, library, at)
    return problems


def _check_extent(component: dict, declared: dict, fps: float, context: dict | None, library: Any,
                  at: str) -> list[Problem]:
    """Clips that run past the component's duration, with defaults (and a stand-in for required values)."""
    stand_in = {"string": "x", "path": "x.png", "number": 0, "color": "#000000", "boolean": False,
                "time": 1, "list": ["x.png"]}
    values = {}
    for vid, var in declared.items():
        if "default" not in var:
            values[vid] = var["options"][0] if var["type"] == "enum" else \
                ([stand_in.get(var["item"]["type"], "x")] if var["type"] == "list" else stand_in[var["type"]])
    ctx = context or {"bpm": 120, "beat_offset": 0}
    roles = {r: r for r in component["tracks"]}
    spec = {"tracks": [{"id": r, "kind": "video"} for r in component["tracks"]], "components": [component],
            "clips": [{"component": component["id"], "id": "m", "start": "beat:0", "tracks": roles, "values": values}]}
    expanded, problems = expand(spec, library, fps=fps, context=ctx, check=False)
    if problems:
        return []
    from .positions import resolve_positions
    resolved, rp = resolve_positions(expanded, fps, ctx)
    if rp:
        return []
    mount = next(m for m in resolved["mounts"] if m["id"] == "m")
    out = []
    for c in resolved["clips"]:
        try:
            end = c["start"] + parse_time(c["duration"], fps) - mount["start"]
        except (TimeFormatError, TypeError):
            continue
        if end > mount["duration"]:
            local = c["from"]["clip"]
            out.append(Problem("past_duration", f"{at} clip '{local}'",
                               f"clip '{local}' ends at frame {end}, after the component's duration "
                               f"({mount['duration']} frames) with default values",
                               f"Shorten '{local}' by {end - mount['duration']} frames or lengthen {at}.duration."))
    return out


# -- expansion ---------------------------------------------------------------------------------------

@dataclass
class _Ctx:
    fps: float
    context: dict
    library: dict[str, dict]
    problems: list[Problem] = field(default_factory=list)
    mounts: list[dict] = field(default_factory=list)
    checked: set[str] = field(default_factory=set)
    check: bool = True
    frame_size: tuple[int, int] = DEFAULT_FRAME_SIZE


def _fmt_offset(frames: int) -> str:
    return "" if frames == 0 else f"+{frames}f" if frames > 0 else f"-{-frames}f"


def _local_start(value: Any, mount_gid: str, mount_start: Any, local_map: dict[str, str], prev_local: str | None,
                 fps: float, where: str, ctx: _Ctx) -> Any:
    """A local start position as a global position."""
    try:
        if not isinstance(value, str) or not re.match(r"^\s*(after:|with:|marker:|beat:)", value):
            frames = time_value(value, fps)
            frames = frames if isinstance(frames, int) else parse_time(frames, fps)
            return f"with:{mount_gid}{_fmt_offset(frames)}" if frames else f"with:{mount_gid}"
    except TimeFormatError as exc:
        ctx.problems.append(Problem("bad_position", where, str(exc), f"Set {where} to a time or a local anchor."))
        return value
    text = value.strip()
    m = _BEAT_RE.match(text)
    if m:
        base = _BEAT_RE.match(mount_start.strip()) if isinstance(mount_start, str) else None
        if base is None:
            ctx.problems.append(Problem("beat_needs_beat_start", where,
                                        f"'{text}' counts beats from the mount, but the mount does not start on a beat",
                                        f"Start mount '{mount_gid}' at 'beat:<n>'."))
            return value
        off = 0
        for sign, t in ((base.group(2), base.group(3)), (m.group(2), m.group(3))):
            if sign:
                off += parse_time(t, fps) * (1 if sign == "+" else -1)
        return f"beat:{int(base.group(1)) + int(m.group(1))}{_fmt_offset(off)}"
    if text.startswith("marker:"):
        return text
    prefix, body = text.split(":", 1)[0] + ":", text.split(":", 1)[1]
    if body == "prev" or body.startswith(("prev+", "prev-")):
        if prev_local is None:
            ctx.problems.append(Problem("no_prev", where, "'prev' in the first clip of a component has no clip before it",
                                        f"Set {where} to 0 or to a local anchor."))
            return value
        body = prev_local + body[4:]
    split = _split_named(body, lambda n: n in local_map, fps)
    if split is None:
        ctx.problems.append(Problem("unknown_local_id", where, f"'{text}' names no clip of this component",
                                    f"Point {where} at one of {', '.join(local_map) or '(none)'}."))
        return value
    name, off = split
    return f"{prefix}{local_map[name]}{_fmt_offset(off)}"


def _fold_times(clip: dict, fps: float) -> dict:
    for key in _TIME_KEYS:
        if key in clip and not (isinstance(clip[key], str) and clip[key].strip().startswith("shot:")):
            clip[key] = time_value(clip[key], fps)  # "shot:n" is resolved with the positions
    for track in clip.get("animate") or []:
        if not isinstance(track, dict):
            continue
        for key in _TRACK_TIME_KEYS:
            if key in track:
                track[key] = time_value(track[key], fps)
        for k in track.get("keyframes") or []:
            if isinstance(k, dict) and "at" in k:
                k["at"] = time_value(k["at"], fps)
    return clip


def _mount_values(component: dict, mount: dict, where: str, ctx: _Ctx) -> dict | None:
    given = mount.get("values") or {}
    if not isinstance(given, dict):
        ctx.problems.append(Problem("bad_value", f"{where}.values", "values must be an object",
                                    f"Set {where}.values to {{variable id: value}}."))
        return None
    declared = {v["id"]: v for v in _variables(component) if isinstance(v.get("id"), str)}
    env: dict[str, Any] = {}
    ok = True
    for name in given:
        if name not in declared:
            ctx.problems.append(Problem("unknown_value", f"{where}.values.{name}",
                                        f"component '{component['id']}' has no variable '{name}'",
                                        f"Remove {where}.values.{name}; variables are {', '.join(declared) or '(none)'}."))
            ok = False
    for name, var in declared.items():
        if name in given:
            reason = check_value(var, given[name], ctx.fps)
            if reason:
                ctx.problems.append(Problem("bad_value", f"{where}.values.{name}", f"value {given[name]!r} {reason}",
                                            f"Set {where}.values.{name} to a value within {_limits_text(var)}."))
                ok = False
            env[name] = given[name]
        elif "default" in var:
            env[name] = var["default"]
        else:
            ctx.problems.append(Problem("missing_value", f"{where}.values.{name}",
                                        f"component '{component['id']}' needs a value for '{name}' ({var['type']})",
                                        f"Add {where}.values.{name}."))
            ok = False
    return env if ok else None


def _expand_mount(mount: dict, gid: str, start: Any, roles_to_tracks: dict[str, str], where: str, top: dict,
                  stack: list[str], ctx: _Ctx) -> list[dict]:
    """Clips (and nested mounts recorded in ctx.mounts) produced by one mount."""
    cid = mount.get("component")
    component = ctx.library.get(cid)
    if component is None:
        ctx.problems.append(Problem("unknown_component", f"{where}.component", f"no component with id {cid!r}",
                                    f"Set {where}.component to one of {', '.join(sorted(ctx.library)) or '(none)'}, "
                                    "or add it to spec.components or the library."))
        return []
    if cid in stack:
        ctx.problems.append(Problem("component_cycle", where, "components mount each other in a cycle: "
                                    + " -> ".join(stack + [cid]),
                                    f"Remove the mount of '{cid}' from component '{stack[-1]}'."))
        return []
    if len(stack) >= MAX_DEPTH:
        ctx.problems.append(Problem("too_deep", where, f"components are nested more than {MAX_DEPTH} deep",
                                    "Flatten the components so mounts nest less deeply."))
        return []
    if ctx.check and cid not in ctx.checked:
        ctx.checked.add(cid)
        found = check_component(component, ctx.fps, ctx.context, None)
        ctx.problems += [p for p in found if p.code != "unused_variable"]
        if any(p.code != "unused_variable" for p in found):
            return []
    for role in component.get("tracks", []):
        if role not in roles_to_tracks:
            ctx.problems.append(Problem("unmapped_role", f"{where}.tracks",
                                        f"track role '{role}' of component '{cid}' has no track",
                                        f"Add '{role}': <track id> to {where}.tracks."))
            return []
    env = _mount_values(component, mount, where, ctx)
    if env is None:
        return []
    env["frame_width"], env["frame_height"] = ctx.frame_size
    duration = None
    try:
        if "duration" in mount:
            duration = time_value(mount["duration"], ctx.fps)
        elif "duration" in component:
            duration = time_value(substitute(component["duration"], env), ctx.fps)
    except (TimeFormatError, _SubstError) as exc:
        ctx.problems.append(Problem("bad_time", f"{where}.duration", str(exc), f"Set {where}.duration to a time."))
        return []
    if duration is not None:
        env["duration"] = duration
    record = {"id": gid, "start": start, "duration": None if duration is None else parse_time(duration, ctx.fps)}
    ctx.mounts.append(record)

    templates = _clip_templates(component)
    local_map: dict[str, str] = {}
    lists: dict[str, list] = {}
    for t in templates:
        if "each" in t:
            try:
                items = substitute(t["each"], env)
            except _SubstError as exc:
                ctx.problems.append(Problem("undeclared_variable", f"{where} clip '{t.get('id')}'.each", exc.message,
                                            exc.fix))
                return []
            lists[t["id"]] = items if isinstance(items, list) else []
            for i in range(len(lists[t["id"]])):
                local_map[f"{t['id']}{i}"] = f"{gid}.{t['id']}{i}"
            if lists[t["id"]]:
                local_map[t["id"]] = f"{gid}.{t['id']}0"
        else:
            local_map[t["id"]] = f"{gid}.{t['id']}"

    out: list[dict] = []
    prev_local: str | None = None
    for t in templates:
        lid = t["id"]
        at = f"mount '{top['id']}' (component '{cid}') clip '{lid}'"
        instances = [(lid, env, t.get("start", 0))]
        if "each" in t:
            instances = []
            beats = t.get("beats")
            for i, item in enumerate(lists[lid]):
                sub_env = {**env, "item": item, "index": i}
                if beats is not None:
                    instances.append((f"{lid}{i}", sub_env, ("beats", i)))
                else:
                    instances.append((f"{lid}{i}", sub_env, t.get("start", 0) if i == 0 else f"after:{lid}{i - 1}"))
        for local, sub_env, local_start in instances:
            body = {k: v for k, v in t.items() if k not in ("each", "beats")}
            try:
                body = substitute(body, sub_env)
            except _SubstError as exc:
                ctx.problems.append(Problem("undeclared_variable", at, exc.message, exc.fix))
                continue
            if isinstance(local_start, tuple):
                body["start"], body["duration"] = _beat_cell(t, sub_env, local_start[1], start, gid, at, ctx)
                if body["start"] is None:
                    continue
            else:
                body["start"] = substitute(local_start, sub_env)
            g_start = _local_start(body["start"], gid, start, local_map, prev_local, ctx.fps, f"{at}.start", ctx)
            if "component" in body:  # nested mount
                inner_tracks = {r: roles_to_tracks.get(o, o) for r, o in (body.get("tracks") or {}).items()}
                out += _expand_mount(body, f"{gid}.{local}", g_start, inner_tracks, at, top, stack + [cid], ctx)
                prev_local = local
                continue
            try:
                body = _fold_times(body, ctx.fps)
            except TimeFormatError as exc:
                ctx.problems.append(Problem("bad_time", at, str(exc), f"Fix the time values of {at}."))
                continue
            clip = {**body, "id": f"{gid}.{local}", "track": roles_to_tracks.get(body.get("track"), body.get("track")),
                    "start": g_start}
            note = {"component": top["component"], "mount": top["id"], "values": copy.deepcopy(top.get("values")),
                    "start": top.get("start"), "tracks": copy.deepcopy(top.get("tracks")),
                    "clip": f"{gid}.{local}"[len(top["id"]) + 1:]}
            if "duration" in top:
                note["duration"] = top["duration"]
            if note["values"] is None:
                del note["values"]
            clip["from"] = note
            out.append(clip)
            prev_local = local
    for i, m in enumerate(component.get("markers") or []):
        try:
            marker = substitute(m, env)
        except _SubstError as exc:
            ctx.problems.append(Problem("undeclared_variable", f"{where}.markers[{i}]", exc.message, exc.fix))
            continue
        marker["at"] = _local_start(marker.get("at", 0), gid, start, local_map, None, ctx.fps,
                                    f"mount '{gid}' marker {i}", ctx)
        top.setdefault("_markers", []).append(marker)
    return out


def _beat_cell(t: dict, env: dict, i: int, mount_start: Any, gid: str, at: str, ctx: _Ctx):
    try:
        per = substitute(t["beats"], env)
    except _SubstError as exc:
        ctx.problems.append(Problem("undeclared_variable", f"{at}.beats", exc.message, exc.fix))
        return None, None
    if isinstance(per, bool) or not isinstance(per, (int, float)) or per <= 0 or per != int(per):
        ctx.problems.append(Problem("bad_value", f"{at}.beats", f"beats per clip {per!r} is not a whole number above 0",
                                    f"Set {at}.beats to 1 or more."))
        return None, None
    m = _BEAT_RE.match(str(t.get("start", "beat:0")).strip())
    if m is None or m.group(2):
        ctx.problems.append(Problem("bad_position", f"{at}.start", "an 'each' clip with beats starts at 'beat:<n>'",
                                    f"Set {at}.start to 'beat:0' or another 'beat:<n>'."))
        return None, None
    bpm = ctx.context.get("bpm")
    base = _BEAT_RE.match(mount_start.strip()) if isinstance(mount_start, str) else None
    if bpm is None or base is None:
        ctx.problems.append(Problem("no_beat_grid", at, "clips cut on beats need a beat grid and a mount on a beat",
                                    f"Pass context={{'bpm': ..., 'beat_offset': ...}} and start mount '{gid}' at "
                                    "'beat:<n>'."))
        return None, None
    per = int(per)
    n = int(m.group(1)) + i * per
    k = int(base.group(1))
    offset = ctx.context.get("beat_offset", 0)
    corr = ctx.context.get("beat_corrections")
    length = beat_frame(k + n + per, ctx.fps, bpm, offset, corr) - beat_frame(k + n, ctx.fps, bpm, offset, corr)
    return f"beat:{n}", length


def _frame_size(spec: dict, frame_size: Any = None) -> tuple[int, int]:
    """The frame size for ``frame_width`` and ``frame_height``, as ``normalize`` takes it: the project's
    (``frame_size``), then the spec's own, then 1920 x 1080 (a wrong size is validate's problem)."""
    for size in (frame_size, spec.get("frame_size")):
        if isinstance(size, (list, tuple)) and len(size) == 2 and all(
                isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in size):
            return int(size[0]), int(size[1])
    return DEFAULT_FRAME_SIZE


def expand(spec: dict, library: Any = None, fps: float | None = None, context: dict | None = None,
           check: bool = True, frame_size: tuple[int, int] | None = None) -> tuple[dict, list[Problem]]:
    """Return ``(spec with mounts expanded to clips, problems)``. The input is not changed.

    ``fps`` defaults to ``spec["fps"]``, then 25. ``context`` (bpm, beat_offset) is needed
    only for ``each`` clips with ``beats``. ``frame_size`` (the project's) gives ``frame_width``
    and ``frame_height``; it defaults to the spec's own, then to 1920 x 1080.
    """
    if not isinstance(spec, dict):
        return spec, []
    ctx = _Ctx(fps or spec.get("fps") or 25, context or {}, load_library(library, spec), check=check,
               frame_size=_frame_size(spec, frame_size))
    out = {k: copy.deepcopy(v) for k, v in spec.items() if k != "components"}
    inline = spec.get("components")
    if "components" in spec and not isinstance(inline, list):
        return out, [Problem("bad_type", "spec.components", "components must be a list",
                             "Set spec.components to a list.")]
    clips = spec.get("clips")
    if not isinstance(clips, list):
        return out, []
    inline_ids = {c.get("id") for c in inline or [] if isinstance(c, dict)}
    ids = {c.get("id") for c in clips if isinstance(c, dict) and not is_mount(c)}
    ids |= {m.get("id") for c in clips if isinstance(c, dict) and "group" in c for m in c["group"] if isinstance(m, dict)}
    new_clips: list = []
    extra_markers: list[dict] = []
    prev: str | None = None
    for i, entry in enumerate(clips):
        if not is_mount(entry):
            new_clips.append(copy.deepcopy(entry))
            if isinstance(entry, dict):
                if "group" in entry and isinstance(entry["group"], list) and entry["group"]:
                    prev = entry["group"][-1].get("id", prev) if isinstance(entry["group"][-1], dict) else prev
                else:
                    prev = entry.get("id", prev)
            continue
        where = f"clips[{i}] (mount '{entry.get('id')}')"
        unknown = [k for k in entry if k not in MOUNT_FIELDS]
        missing = [k for k in ("id", "start", "tracks") if k not in entry]
        if unknown:
            ctx.problems.append(Problem("bad_mount", where, f"mount has unknown fields {', '.join(unknown)}",
                                        f"Remove {', '.join(unknown)}; mount fields are {', '.join(MOUNT_FIELDS)}."))
            continue
        if missing:
            ctx.problems.append(Problem("bad_mount", where, f"mount has no {', '.join(missing)}",
                                        f"Add {', '.join(missing)} to {where}."))
            continue
        gid = entry["id"]
        if not isinstance(gid, str) or "." in gid or gid in ids or any(m["id"] == gid for m in ctx.mounts):
            ctx.problems.append(Problem("duplicate_id", f"{where}.id", f"mount id {gid!r} is taken or has a dot",
                                        f"Set {where}.id to a unique name without dots."))
            continue
        ids.add(gid)
        top = copy.deepcopy(entry)
        produced = _expand_mount(entry, gid, entry["start"], dict(entry["tracks"]), where, top, [], ctx)
        needed = sorted(_uses_components(entry.get("component"), ctx.library) & inline_ids)
        if needed and produced:  # so describe output folds without passing the spec's components again
            produced[0]["from"]["definitions"] = [copy.deepcopy(ctx.library[i]) for i in needed]
        for record in ctx.mounts:
            if record["id"] == gid:
                record["prev"] = prev
        new_clips += produced
        extra_markers += top.get("_markers", [])
        prev = gid
    out["clips"] = new_clips
    if extra_markers:
        out["markers"] = list(out.get("markers") or []) + extra_markers
    out["mounts"] = ctx.mounts
    return out, ctx.problems


# -- folding -------------------------------------------------------------------------------------------

def _mount_entry(note: dict) -> dict:
    entry = {"component": note["component"], "id": note["mount"], "start": note["start"], "tracks": note["tracks"]}
    if "values" in note:
        entry["values"] = note["values"]
    if "duration" in note:
        entry["duration"] = note["duration"]
    return entry


def _uses_components(cid: Any, library: dict[str, dict], seen: set | None = None) -> set[str]:
    """``cid`` and every component it mounts, directly or nested."""
    seen = set() if seen is None else seen
    if not isinstance(cid, str) or cid in seen:
        return seen
    seen.add(cid)
    for t in _clip_templates(library.get(cid) or {}):
        if "component" in t:
            _uses_components(t["component"], library, seen)
    return seen


def _no_definitions(clips: dict) -> dict:
    out = {}
    for cid, c in clips.items():
        note = c.get("from")
        if isinstance(note, dict) and "definitions" in note:
            c = {**c, "from": {k: v for k, v in note.items() if k != "definitions"}}
        out[cid] = c
    return out


def fold(spec: dict, library: Any = None, fps: float | None = None, context: dict | None = None,
         components: list[dict] | None = None) -> tuple[dict, list[Problem]]:
    """Put mounts back where produced clips still match their component.

    Returns ``(spec, problems)``. Each mount folds on its own. Components come from
    ``components``, the spec's ``components``, ``library``, the built-in folder, and the
    ``definitions`` that ``expand`` keeps in the note of a mount of an inline component.
    Clips are compared as written, then (for ``describe`` output, where starts are frames)
    in canonical form at ``fps`` (default ``spec["fps"]``). A mount whose clips were changed
    by hand stays expanded, with a ``changed_by_hand`` problem naming the clip and the
    field; a mount whose component is not available stays expanded with ``cannot_fold``.
    """
    from .spec import SpecError, normalize

    base = {k: copy.deepcopy(v) for k, v in spec.items() if k != "mounts"}
    clips = base.get("clips") or []
    groups: dict[str, list[int]] = {}
    for i, c in enumerate(clips):
        note = c.get("from") if isinstance(c, dict) else None
        if isinstance(note, dict) and "mount" in note:
            groups.setdefault(note["mount"], []).append(i)
    noted = [d for i in (idx[0] for idx in groups.values())
             for d in (clips[i]["from"].get("definitions") or []) if isinstance(d, dict)]
    sources = list(components or []) + ([library] if library is not None and not isinstance(library, list)
                                        else list(library or [])) + noted
    lib = load_library(sources, spec)
    fps = fps or spec.get("fps")
    entries = {mid: _mount_entry(clips[idx[0]]["from"]) for mid, idx in groups.items()}
    folding = set(groups)
    reasons: dict[str, Problem] = {}
    for mid in sorted(groups):
        missing = sorted(_uses_components(entries[mid]["component"], lib) - set(lib))
        if missing:
            folding.discard(mid)
            reasons[mid] = Problem(
                "cannot_fold", f"mount '{mid}'",
                f"mount '{mid}' stays expanded: component {', '.join(repr(m) for m in missing)} is not available",
                f"Pass the definition with fold(spec, components=[...]) or a folder with "
                f"{missing[0]}.json as library=..., then fold again.")

    def candidate(names: set[str]) -> dict:
        out, placed = [], set()
        for c in clips:
            note = c.get("from") if isinstance(c, dict) else None
            mid = note.get("mount") if isinstance(note, dict) else None
            if mid in names:
                if mid not in placed:
                    out.append(entries[mid])
                    placed.add(mid)
                continue
            out.append(c)
        return {**base, "clips": out, "components": list(lib.values())}

    while folding:
        trial = candidate(folding)
        expanded, ep = expand(trial, None, fps, context, check=False)
        failed: dict[str, Problem] = {}
        if ep:
            for mid in sorted(folding):  # find the mounts that fail on their own
                _, own = expand(candidate({mid}), None, fps, context, check=False)
                if own:
                    failed[mid] = Problem("cannot_fold", f"mount '{mid}'",
                                          f"mount '{mid}' (component '{entries[mid]['component']}') does not "
                                          f"expand: {own[0].message}", f"{own[0].fix} Then fold again.")
            if not failed:
                for mid in folding:
                    failed[mid] = Problem("cannot_fold", f"mount '{mid}'",
                                          f"mount '{mid}' does not expand together with the others: {ep[0].message}",
                                          f"{ep[0].fix} Then fold again.")
        else:
            have_doc = want_doc = None
            if fps:
                try:
                    have_doc = normalize(base, fps, context)
                    want_doc = normalize(trial, fps, context)
                except SpecError:
                    have_doc = want_doc = None
            for mid in folding:
                have = {clips[i]["id"]: clips[i] for i in groups[mid]}
                want = {c["id"]: c for c in expanded["clips"] if (c.get("from") or {}).get("mount") == mid}
                diff = _difference(_no_definitions(have), _no_definitions(want))
                if diff and want_doc is not None:
                    pick = lambda doc: _no_definitions(  # noqa: E731
                        {c["id"]: c for c in doc["clips"] if (c.get("from") or {}).get("mount") == mid})
                    diff = _difference(pick(have_doc), pick(want_doc))
                if diff:
                    cid, fld, got, exp = diff
                    failed[mid] = Problem("changed_by_hand", f"clip '{cid}'",
                                          f"mount '{mid}' stays expanded: clip '{cid}' has {fld} {got!r}, "
                                          f"component '{entries[mid]['component']}' gives {exp!r}",
                                          f"Set {fld} of '{cid}' back to {exp!r} to fold it, or keep it expanded.")
        if not failed:
            break
        reasons.update(failed)
        hand = {m for m, p in failed.items() if p.code == "changed_by_hand"}
        folding -= hand or set(failed)
    for mid in set(groups) - folding:
        reasons.setdefault(mid, Problem("cannot_fold", f"mount '{mid}'", f"mount '{mid}' cannot be folded",
                                        "Keep the clips expanded."))
    out = candidate(folding)
    del out["components"]
    if "components" in spec:
        out["components"] = copy.deepcopy(spec["components"])
    return out, [reasons[m] for m in sorted(set(groups) - folding)]


def _difference(have: dict, want: dict):
    for cid in sorted(set(have) | set(want)):
        if cid not in have:
            return cid, "presence", "missing", "present"
        if cid not in want:
            return cid, "presence", "present", "missing"
        for key in sorted(set(have[cid]) | set(want[cid])):
            if have[cid].get(key) != want[cid].get(key):
                return cid, key, have[cid].get(key), want[cid].get(key)
    return None


# -- assertions ---------------------------------------------------------------------------------------

def mount_assertions(spec: dict, resolved: dict, library: Any = None, fps: float = 25) -> list[dict]:
    """The components' own assertions for each top-level mount, in timeline terms."""
    lib = load_library(library, spec)
    starts = {m["id"]: m["start"] for m in resolved.get("mounts", [])}
    out = []
    for entry in spec.get("clips", []):
        if not is_mount(entry) or entry.get("component") not in lib:
            continue
        component = lib[entry["component"]]
        env = {v["id"]: v.get("default") for v in _variables(component)}
        env.update(entry.get("values") or {})
        env["frame_width"], env["frame_height"] = _frame_size(spec)
        if "duration" in entry or "duration" in component:
            env["duration"] = entry.get("duration", component.get("duration"))
        try:
            assertions = substitute(component.get("assertions") or [], env)
        except _SubstError:
            continue
        mid, start = entry["id"], starts.get(entry["id"])
        for a in assertions:
            a = dict(a)
            for key in ("clip", "a", "b"):
                if key in a:
                    a[key] = f"{mid}.{a[key]}"
            if "track" in a:
                a["track"] = entry["tracks"].get(a["track"], a["track"])
            for key in ("by", "after"):
                if key in a and start is not None:
                    v = time_value(a[key], fps)
                    a[key] = start + (v if isinstance(v, int) else parse_time(v, fps))
            for key in ("min", "gap"):
                if key in a:
                    a[key] = time_value(a[key], fps)
            a["_mount"] = mid
            out.append(a)
    return out
