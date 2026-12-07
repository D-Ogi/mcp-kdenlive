"""Motion recipes: entrances, exits and transitions as data, applied to edit-spec clips.

Entrances and exits live in ``library/recipes/*.json`` (numbers from measured films: entrances
0.13 to 0.6 s, exits 40 to 50 % shorter, words 60 to 120 ms apart, letters a frame apart). A
recipe has ``tracks`` (clip ``animate`` properties) and ``effects`` (one parameter of a clip
effect from ``effects.py``), each a ``from``/``to``/``ease`` segment over the recipe's
``duration``. ``add_entrance`` puts one at the clip start, ``add_exit`` at its end.

Everything goes through one merge: a clip keeps one ``animate`` track per property and one
effect per effect name, with the keyframes of every recipe joined in time. Two recipes that
change the same property over overlapping frames raise ``RecipeError``.

``scale`` on a full-frame clip (a title) grows around the frame centre. Give ``pivot`` (the
piece's centre in pixels) and the recipe adds ``x`` and ``y`` tracks with the same keys and
eases, ``(1 - scale) * (pivot - frame centre)``, so the piece grows in place.

Transitions use the same pieces: ``dip_cut``, ``blur_swap``, ``whip``, ``colour_flood``,
``punch_in`` and ``ken_burns``.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from .spec import Problem, parse_time

RECIPE_DIR = Path(__file__).resolve().parent / "library" / "recipes"
DIRECTIONS = {"left": ("x", -1), "right": ("x", 1), "up": ("y", -1), "down": ("y", 1)}
"""Where a ``slide_in`` piece comes from: axis and sign of its starting offset."""


class RecipeError(ValueError):
    def __init__(self, problem: Problem):
        super().__init__(f"{problem.message}. {problem.fix}")
        self.problem = problem


def load_recipes(folder: str | Path | None = None) -> dict[str, dict]:
    """Recipes by id from ``folder`` (default the built-in ``library/recipes``)."""
    out: dict[str, dict] = {}
    for f in sorted(Path(folder or RECIPE_DIR).glob("*.json")):
        for r in json.loads(f.read_text(encoding="utf-8")):
            out.setdefault(r["id"], r)
    return out


def recipe(name: str, kind: str | None = None) -> dict:
    recipes = load_recipes()
    r = recipes.get(name)
    if r is None or (kind and r["kind"] != kind):
        names = ", ".join(k for k, v in recipes.items() if not kind or v["kind"] == kind)
        raise RecipeError(Problem("unknown_recipe", "recipe", f"{kind or 'recipe'} {name!r} is not known",
                                  f"Use one of {names}."))
    return r


RESERVED = {"entrance": ("duration", "delay", "pivot"), "exit": ("duration", "end", "pivot")}
"""Arguments of add_entrance / add_exit themselves: never recipe params."""


def recipe_params(name: str, kind: str) -> dict:
    """The params recipe ``name`` takes, with their defaults (``slide_in``: direction, distance;
    ``grey_to_ink``: grey). Most recipes take none."""
    return dict(recipe(name, kind).get("params", {}))


def check_params(name: str, kind: str, params: dict | None, where: str = "", length_arg: str = "") -> list[Problem]:
    """Problems of ``params`` for recipe ``name``: a key the recipe does not take, or one that is an
    argument of its own (``duration``: give ``length_arg`` instead)."""
    allowed = recipe_params(name, kind)
    out = []
    for key in params or {}:
        w = f"{where or kind + '_params'}.{key}"
        if key in RESERVED[kind]:
            arg = length_arg if key == "duration" and length_arg else key
            out.append(Problem("param_clash", w, f"{key!r} is not a param of the {name} {kind}: it is set by the "
                               "call itself", f"Remove {key!r} from the params and pass {arg}=... instead."))
        elif key not in allowed:
            takes = ", ".join(f"{k} (default {v!r})" for k, v in allowed.items()) or "no params"
            out.append(Problem("unknown_param", w, f"the {name} {kind} has no param {key!r}",
                               f"Remove {key!r}; {name} takes {takes}."))
    return out


def exit_duration(entrance_duration: Any, fps: float) -> int:
    """Frames of an exit for an entrance: 55 % of it, at least one frame."""
    return max(1, round(0.55 * parse_time(entrance_duration, fps)))


# -- merge ----------------------------------------------------------------------------------------

def _keys_of(track: dict, fps: float) -> list[dict]:
    from .animate import canonical_track
    return [dict(k) for k in canonical_track(track, fps)["keyframes"]]


def _merge_keys(old: list[dict], new: list[dict], what: str) -> list[dict]:
    """Join two keyframe lists. ``new`` spans [first, last]; no key of ``old`` may lie inside it, and
    at a shared frame both must have the same value. A shared key takes the ease of the list that
    arrives at it (the one with a key before it)."""
    a, b = new[0]["at"], new[-1]["at"]
    if any(a < k["at"] < b for k in old):
        raise RecipeError(Problem("recipes_overlap", what, f"two recipes change {what} over frames {a}-{b}",
                                  "Shorten one recipe or move it so they do not overlap."))
    out = {k["at"]: k for k in old}
    for i, k in enumerate(new):
        have = out.get(k["at"])
        if have is not None and abs(float(have["value"]) - float(k["value"])) > 1e-9:
            raise RecipeError(Problem("recipes_overlap", what, f"{what} would be {have['value']} and {k['value']} "
                                      f"at frame {k['at']}", "Leave a frame between the two recipes, or make them "
                                      "meet at the same value."))
        if have is None or i > 0:
            out[k["at"]] = dict(k)
    return [out[f] for f in sorted(out)]


def _segment(prop: str, t0: int, t1: int, start: float, end: float, ease: str) -> dict:
    return {"property": prop, "keyframes": [{"at": t0, "value": start}, {"at": t1, "value": end, "ease": ease}]}


def merge_tracks(clip: dict, tracks: list[dict], fps: float) -> dict:
    """A copy of ``clip`` with ``tracks`` (keyframe form, frames) joined into its ``animate``."""
    out = copy.deepcopy(clip)
    by_prop = {t["property"]: {"property": t["property"], "keyframes": _keys_of(t, fps)} for t in out.get("animate", [])}
    for t in tracks:
        p = t["property"]
        if p in by_prop:
            by_prop[p]["keyframes"] = _merge_keys(by_prop[p]["keyframes"], t["keyframes"], f"clip '{clip['id']}' {p}")
        else:
            by_prop[p] = copy.deepcopy(t)
    out["animate"] = list(by_prop.values())
    return out


def merge_effect(clip: dict, effect: str, param: str, track: dict, params: dict | None, fps: float) -> dict:
    """A copy of ``clip`` whose effect ``effect`` (id = the effect name) animates ``param`` along ``track``."""
    out = copy.deepcopy(clip)
    effects = out.setdefault("effects", [])
    entry = next((e for e in effects if e.get("id") == effect), None)
    if entry is None:
        entry = {"id": effect, "effect": effect, "params": {}, "animate": []}
        effects.append(entry)
    for k, v in (params or {}).items():
        if k in entry["params"] and entry["params"][k] != v:
            raise RecipeError(Problem("recipes_overlap", f"clip '{clip['id']}' {effect}.{k}",
                                      f"two recipes set {effect} {k} to {entry['params'][k]!r} and {v!r}",
                                      "Use recipes that agree on it, or one of them."))
        entry["params"][k] = v
    entry["params"].setdefault(param, track["keyframes"][0]["value"])
    tracks = {t["property"]: t for t in entry["animate"]}
    if param in tracks:
        tracks[param] = {"property": param, "keyframes": _merge_keys(_keys_of(tracks[param], fps), track["keyframes"],
                                                                     f"clip '{clip['id']}' {effect}.{param}")}
    else:
        tracks[param] = {"property": param, "keyframes": copy.deepcopy(track["keyframes"])}
    entry["animate"] = list(tracks.values())
    return out


# -- entrances and exits ------------------------------------------------------------------------------

def _sub(value: Any, params: dict) -> Any:
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return params[value[2:-1]]
    return value


def clip_frames(clip: dict, fps: float, context: dict | None = None, spec: dict | None = None) -> int:
    """The length of ``clip`` in frames: its ``duration``, or its ``end`` minus its ``start``.

    A clip with ``end`` (any position) needs ``context`` (bpm, markers) for beats and markers and
    ``spec`` (the edit spec) for clip ids; the clip is resolved inside ``spec`` in place of the clip
    with the same id. A length that cannot be found raises ``RecipeError`` with the fix line."""
    if clip.get("duration") is not None:
        return parse_time(clip["duration"], fps)
    where = f"clip '{clip.get('id')}'"
    if clip.get("end") is None:
        raise RecipeError(Problem("no_length", where, "the clip has neither duration nor end",
                                  f"Give {where} a duration or an end."))
    from .positions import resolve_positions
    base = copy.deepcopy(spec) if isinstance(spec, dict) else {}
    cid = clip.get("id", "__recipe_clip")
    base["clips"] = [c for c in base.get("clips", []) if not (isinstance(c, dict) and c.get("id") == cid)]
    base["clips"].append(dict(clip, id=cid))
    resolved, problems = resolve_positions(base, fps, context)
    found = next((c for c in resolved["clips"] if c.get("id") == cid), {})
    if isinstance(found.get("duration"), int):
        return found["duration"]
    why = f": {problems[0].message}" if problems else ""
    mine = [p for p in problems if p.code == "end_before_start" and cid in p.where]
    if mine:  # E25 c: both resolved, in the wrong order; a context would not help
        raise RecipeError(Problem("end_before_start", where, f"the clip has end {clip['end']!r}: {mine[0].message}",
                                  f"Move the end of {where} after its start, or give it a duration."))
    raise RecipeError(Problem("length_unresolved", where, f"the clip has end {clip['end']!r} and no duration, and "
                              f"its start {clip.get('start')!r} or its end did not resolve to a frame{why}",
                              "Pass context= (bpm, markers) and spec= (the edit spec, for clip ids) so the start "
                              f"and end resolve, or give {where} a duration."))


def _apply(clip: dict, rec: dict, t0: int, t1: int, fps: float, frame_size: tuple[int, int],
           pivot: tuple[float, float] | None, params: dict) -> dict:
    p = dict(rec.get("params", {}), **params)
    tracks = []
    w, h = frame_size
    for tr in rec.get("tracks", []):
        prop, a, b = tr["property"], float(tr["from"]), float(tr["to"])
        if prop == "offset":
            if p.get("direction") not in DIRECTIONS:
                raise RecipeError(Problem("bad_value", f"{rec['id']}.direction", f"direction {p.get('direction')!r} "
                                          "is not known", f"Set direction to one of {', '.join(DIRECTIONS)}."))
            axis, sign = DIRECTIONS[p["direction"]]
            prop, a, b = axis, a * sign * float(p["distance"]), b * sign * float(p["distance"])
        tracks.append(_segment(prop, t0, t1, a, b, tr["ease"]))
        if prop == "scale" and pivot is not None:
            for axis, centre, size in (("x", pivot[0], w), ("y", pivot[1], h)):
                d = centre - size / 2
                if abs(d) > 1e-9:
                    tracks.append(_segment(axis, t0, t1, (1 - a) * d, (1 - b) * d, tr["ease"]))
    out = merge_tracks(clip, tracks, fps)
    for ef in rec.get("effects", []):
        static = {k: _sub(v, p) for k, v in ef.get("params", {}).items()}
        out = merge_effect(out, ef["effect"], ef["param"],
                           _segment(ef["param"], t0, t1, float(ef["from"]), float(ef["to"]), ef["ease"]), static, fps)
    return out


def _length(value: Any, fps: float, context: dict | None, where: str) -> int:
    from .positions import PositionError, length_frames
    try:
        return length_frames(value, fps, context, where)
    except PositionError as exc:
        raise RecipeError(exc.problem) from exc


def add_entrance(clip: dict, name: str, fps: float, frame_size: tuple[int, int] = (1920, 1080),
                 duration: Any = None, delay: Any = 0, pivot: tuple[float, float] | None = None,
                 land_at: Any = None, context: dict | None = None, spec: dict | None = None, **params) -> dict:
    """A copy of ``clip`` that enters with recipe ``name``, starting ``delay`` after the clip start.

    ``land_at`` (any timeline position, such as ``"beat:8"``) is where the entrance ENDS, in place of
    ``delay``; it and the clip's start resolve with ``context`` and ``spec``. ``duration`` may be in
    beats (``"1beat"``, with ``context``)."""
    rec = recipe(name, "entrance")
    bad = check_params(name, "entrance", params, f"add_entrance({name!r})")
    if bad:
        raise RecipeError(bad[0])
    length = _length(duration if duration is not None else rec["duration"], fps, context, "duration")
    if land_at is None:
        t0 = _length(delay, fps, context, "delay")
    else:
        from .positions import position_frames
        where = f"clip '{clip.get('id')}'"
        base = copy.deepcopy(spec) if isinstance(spec, dict) else {}
        base["clips"] = [c for c in base.get("clips", []) if not (isinstance(c, dict) and c.get("id") == clip.get("id"))]
        base["clips"].append(dict(clip))
        frames, problems = position_frames([f"with:{clip.get('id')}", land_at], fps, context, base)
        if problems or len(frames) != 2:
            why = problems[0].message if problems else "it did not resolve"
            raise RecipeError(Problem("land_at_unresolved", where, f"land_at {land_at!r} or the clip start did not "
                                      f"resolve to a frame: {why}", "Pass context= (bpm, markers) and spec= (the edit "
                                      "spec, for clip ids), or give land_at and the clip start as times."))
        t0 = frames[1] - frames[0] - length
        if t0 < 0:
            raise RecipeError(Problem("land_before_clip", where, f"the {name} entrance would start {-t0} frame(s) "
                                      "before the clip does", "Move land_at later, start the clip earlier, or use "
                                      "a shorter duration."))
    return _apply(clip, rec, t0, t0 + length, fps, frame_size, pivot, params)


def add_exit(clip: dict, name: str, fps: float, frame_size: tuple[int, int] = (1920, 1080), duration: Any = None,
             end: Any = None, pivot: tuple[float, float] | None = None, context: dict | None = None,
             spec: dict | None = None, **params) -> dict:
    """A copy of ``clip`` that leaves with recipe ``name``, ending at ``end`` (from the clip start; default
    the clip end). A clip with ``end`` in place of ``duration`` needs ``context`` and ``spec`` when its
    positions name beats, markers or clips (see ``clip_frames``)."""
    rec = recipe(name, "exit")
    bad = check_params(name, "exit", params, f"add_exit({name!r})")
    if bad:
        raise RecipeError(bad[0])
    t1 = parse_time(end, fps) if end is not None else clip_frames(clip, fps, context, spec) - 1
    t0 = t1 - _length(duration if duration is not None else rec["duration"], fps, context, "duration")
    if t0 < 0:
        raise RecipeError(Problem("clip_too_short", f"clip '{clip['id']}'", f"the {name} exit needs more frames than "
                                  "the clip has", f"Make clip '{clip['id']}' longer or the exit shorter."))
    return _apply(clip, rec, t0, t1, fps, frame_size, pivot, params)


# -- transitions ---------------------------------------------------------------------------------------

def _defaults(name: str) -> dict:
    return recipe(name, "transition")


def dip_cut(clip: dict, fps: float, frames: int | None = None, level: float | None = None,
            context: dict | None = None, spec: dict | None = None) -> dict:
    """The outgoing clip darkens (``brightness`` ``level``, 0.6 = 40 % darker) for its last ``frames``."""
    d = _defaults("dip_cut")
    frames = int(frames if frames is not None else d["frames"])
    level = float(level if level is not None else d["level"])
    n = clip_frames(clip, fps, context, spec)
    if n - frames - 1 < 0:
        raise RecipeError(Problem("clip_too_short", f"clip '{clip['id']}'", "the clip is shorter than the dip",
                                  f"Make clip '{clip['id']}' longer than {frames + 1} frames."))
    track = {"property": "level", "keyframes": [{"at": n - frames - 1, "value": 1.0},
                                                {"at": n - frames, "value": level, "ease": "steps(1)"}]}
    return merge_effect(clip, "brightness", "level", track, None, fps)


def blur_swap(out_clip: dict, in_clip: dict, fps: float, out: Any = None, into: Any = None,
              blur: float | None = None, context: dict | None = None, spec: dict | None = None) -> tuple[dict, dict]:
    """Out: fade and blur up over its last ``out``; in: blur down to sharp over its first ``into``."""
    d = _defaults("blur_swap")
    blur = float(blur if blur is not None else d["blur"])
    n = clip_frames(out_clip, fps, context, spec) - 1
    t0 = n - parse_time(out if out is not None else d["out"], fps)
    a = merge_tracks(out_clip, [_segment("opacity", t0, n, 1, 0, "power2.in")], fps)
    a = merge_effect(a, "blur", "radius", _segment("radius", t0, n, 0, blur, "power2.in"), None, fps)
    t1 = parse_time(into if into is not None else d["in"], fps)
    b = merge_effect(in_clip, "blur", "radius", _segment("radius", 0, t1, blur, 0, "power2.out"), None, fps)
    return a, b


def whip(out_clip: dict, in_clip: dict, fps: float, frame_size: tuple[int, int] = (1920, 1080),
         direction: str = "left", duration: Any = None, distance: float | None = None,
         blur: float | None = None, context: dict | None = None, spec: dict | None = None) -> tuple[dict, dict]:
    """A smear across a hard cut: the picture moves towards ``direction`` (left, right, up, down),
    the outgoing clip accelerating out over the last half of ``duration`` and the incoming one
    landing over the first half, each with a blur along the move; the cut is the fastest frame."""
    d = _defaults("whip")
    if direction not in DIRECTIONS:
        raise RecipeError(Problem("bad_value", "whip.direction", f"direction {direction!r} is not known",
                                  f"Set direction to one of {', '.join(DIRECTIONS)}."))
    axis, sign = DIRECTIONS[direction]
    size = frame_size[0] if axis == "x" else frame_size[1]
    dist = float(distance if distance is not None else d["distance"]) * size
    blur = float(blur if blur is not None else d["blur"])
    half = max(1, parse_time(duration if duration is not None else d["duration"], fps) // 2)
    smear = "horizontal" if axis == "x" else "vertical"
    n = clip_frames(out_clip, fps, context, spec) - 1
    a = merge_tracks(out_clip, [_segment(axis, n - half, n, 0, sign * dist, "power3.in")], fps)
    a = merge_effect(a, "blur", "radius", _segment("radius", n - half, n, 0, blur, "power3.in"),
                     {"direction": smear}, fps)
    b = merge_tracks(in_clip, [_segment(axis, 0, half, -sign * dist, 0, "power3.out")], fps)
    b = merge_effect(b, "blur", "radius", _segment("radius", 0, half, blur, 0, "power3.out"), {"direction": smear}, fps)
    return a, b


def colour_flood(colour: str, clip_id: str, track: str, start: Any, duration: Any, out_dir: str | Path, fps: float,
                 frame_size: tuple[int, int] = (1920, 1080), flood: Any = None, ease: str | None = None) -> dict:
    """A clip of one colour (a PNG written to ``out_dir``) that fades in over ``flood``; put it on a
    track under the hero clip and over the old ground."""
    from PIL import Image

    from ..vector.geometry import parse_color
    d = _defaults("colour_flood")
    rgba = parse_color(colour)
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{clip_id}.png"
    Image.new("RGB", tuple(frame_size), tuple(round(c * 255) for c in rgba[:3])).save(path)
    n = parse_time(flood if flood is not None else d["duration"], fps)
    clip = {"id": clip_id, "source": path.as_posix(), "track": track, "start": start, "duration": duration}
    return merge_tracks(clip, [_segment("opacity", 0, n, 0, 1, ease or d["ease"])], fps)


def _focus_tracks(t0: int, t1: int, s0: float, s1: float, focus: tuple[float, float], frame_size: tuple[int, int],
                  ease: str) -> list[dict]:
    w, h = frame_size
    out = [_segment("scale", t0, t1, s0, s1, ease)]
    for axis, c, size in (("x", focus[0], w), ("y", focus[1], h)):
        out.append(_segment(axis, t0, t1, (1 - s0) * (c - size / 2), (1 - s1) * (c - size / 2), ease))
    return out


def punch_in(clip: dict, at: Any, fps: float, frame_size: tuple[int, int] = (1920, 1080), scale: float | None = None,
             focus: tuple[float, float] | None = None, duration: Any = None, ease: str = "power3.out") -> dict:
    """From ``at`` (from the clip start) the shot is ``scale`` times closer, held on ``focus`` (pixels,
    default the frame centre). ``duration`` 0 is a cut; more is a quick push with ``ease``."""
    d = _defaults("punch_in")
    scale = float(scale if scale is not None else d["scale"])
    focus = focus or (frame_size[0] / 2, frame_size[1] / 2)
    t = parse_time(at, fps)
    n = parse_time(duration if duration is not None else d["duration"], fps)
    if n == 0:
        tracks = _focus_tracks(t - 1, t, 1.0, scale, focus, frame_size, "steps(1)")
    else:
        tracks = _focus_tracks(t, t + n, 1.0, scale, focus, frame_size, ease)
    return merge_tracks(clip, tracks, fps)


def ken_burns(clip: dict, from_box: tuple[float, float, float, float], to_box: tuple[float, float, float, float],
              fps: float, frame_size: tuple[int, int] = (1920, 1080), ease: str | None = None,
              context: dict | None = None, spec: dict | None = None) -> dict:
    """A move from ``from_box`` to ``to_box`` (x, y, w, h in frame pixels) over the whole clip.

    Each box fills the frame (centred, scale ``max(W / w, H / h)``, so a box of another shape
    shows a little more on one side). Scale and position share keys and ease, so the ends are
    exact and the path between bends slightly from a straight box interpolation."""
    d = _defaults("ken_burns")
    w, h = frame_size
    n = clip_frames(clip, fps, context, spec) - 1

    def state(box):
        bx, by, bw, bh = (float(v) for v in box)
        s = max(w / bw, h / bh)
        return s, s * (w / 2 - (bx + bw / 2)), s * (h / 2 - (by + bh / 2))
    (s0, x0, y0), (s1, x1, y1) = state(from_box), state(to_box)
    e = ease or d["ease"]
    return merge_tracks(clip, [_segment("scale", 0, n, s0, s1, e), _segment("x", 0, n, x0, x1, e),
                               _segment("y", 0, n, y0, y1, e)], fps)


__all__ = ["DIRECTIONS", "RecipeError", "add_entrance", "add_exit", "blur_swap", "clip_frames", "colour_flood", "dip_cut",
           "check_params", "exit_duration", "ken_burns", "load_recipes", "merge_effect", "merge_tracks", "punch_in",
           "recipe", "recipe_params", "whip"]
