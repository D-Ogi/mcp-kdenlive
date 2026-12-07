"""Motion assertions on an edit spec, checked without rendering (plan item Q8).

Rules implemented here:

- The spec is normalised first (``mcp_kdenlive.edit.normalize``): relative positions,
  groups and ``animate`` tracks are resolved exactly as ``apply_edit`` resolves them.
- ``sample_clip`` gives one ``Sample`` per frame of a clip: the compiled ``rect``
  (left, top, width, height in pixels), opacity and rotation in degrees. Values come from
  the ``animate`` compiler's own evaluation (``ease_value`` per segment), which is also
  what the compiler bakes for curves MLT has no type for. Without ``animate`` a clip
  fills the frame at opacity 1.
- All times in assertions are timeline times (frames, ``"4s"``, timecode), counted from
  the start of the sequence, not from the clip start.
- ``check_motion`` returns a list of ``Problem`` values, empty when every assertion holds.
  Each problem names the measured and the wanted value and has a one-sentence fix.

Assertion kinds (``kind`` field):

  appearsBy    clip, by, min_opacity=0.9   opacity reaches min_opacity at or before ``by``
  before       a, b, gap=None              a starts before b (at least ``gap`` before it)
  staysInFrame clip, margin=0.0            the rect (rotated about its centre) stays inside
                                           the frame less ``margin`` (fraction of the frame
                                           size) on every frame with opacity above 0
  stillAfter   clip, after                 no property changes on frames at or after ``after``
  onBeat       clip, tolerance=1           the start is within ``tolerance`` frames of a beat
                                           from ``context`` (bpm, beat_offset)
  holdsFor     clip, min, min_opacity=0.9  the longest run of frames at or above the
                                           opacity lasts at least ``min``
  noOverlap    track                       no two clips on the track overlap
  endsBy       clip, by                    the clip ends (start + duration) at or before ``by``
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from ..edit.animate import DEFAULTS, RECT_PROPERTIES, _resolve_percent, _value_at, track_keys
from ..edit.positions import beat_frame
from ..edit.spec import (DEFAULT_FRAME_SIZE, Problem, SpecError, TimeFormatError, normalize, parse_seconds,
                         parse_time)

KINDS = {
    "appearsBy": (("clip", "by"), ("min_opacity",)),
    "before": (("a", "b"), ("gap",)),
    "staysInFrame": (("clip",), ("margin",)),
    "stillAfter": (("clip", "after"), ()),
    "onBeat": (("clip",), ("tolerance",)),
    "holdsFor": (("clip", "min"), ("min_opacity",)),
    "noOverlap": (("track",), ()),
    "endsBy": (("clip", "by"), ()),
}
_EPS = 1e-6


@dataclass(frozen=True)
class Sample:
    """State of a clip on one timeline frame. ``x, y`` are the rect's top-left corner."""

    frame: int
    x: float
    y: float
    w: float
    h: float
    opacity: float
    rotation: float

    def values(self) -> dict[str, float]:
        return {"x": self.x, "y": self.y, "w": self.w, "h": self.h, "opacity": self.opacity,
                "rotation": self.rotation}


def _doc(spec: dict, fps: float, frame_size: tuple[int, int] | None, context: dict | None,
         library: Any = None) -> dict:
    return normalize(spec, fps, context, frame_size, library)


def _samples(clip: dict, fps: float, frame_size: tuple[int, int]) -> list[Sample]:
    """Per-frame rect of the clip, or of its ``content`` box when the clip has one.

    The content box sits at ``anchor`` (fractions of the frame) inside the full-frame clip
    and moves, scales and rotates with it (rotation about the clip's centre).
    """
    width, height = frame_size
    content = clip.get("content")
    keys = {}
    for track in clip.get("animate") or []:
        prop = track["property"]
        k = track_keys(track, fps)
        keys[prop] = _resolve_percent(k, prop, frame_size) if prop in RECT_PROPERTIES else k
    out = []
    for f in range(clip["duration"]):
        v = {p: (_value_at(keys[p], f, fps) if p in keys else DEFAULTS[p]) for p in DEFAULTS}
        w, h = width * v["scale"], height * v["scale"]
        left = 0.5 * width * (1 - v["scale"]) + v["x"]
        top = 0.5 * height * (1 - v["scale"]) + v["y"]
        if content:
            s = v["scale"]
            cx, cy = left + content["anchor"][0] * width * s, top + content["anchor"][1] * height * s
            if abs(v["rotation"]) > _EPS:
                a = math.radians(v["rotation"])
                mx, my = left + w / 2, top + h / 2
                cx, cy = (mx + (cx - mx) * math.cos(a) - (cy - my) * math.sin(a),
                          my + (cx - mx) * math.sin(a) + (cy - my) * math.cos(a))
            w, h = content["w"] * s, content["h"] * s
            left, top = cx - w / 2, cy - h / 2
        out.append(Sample(clip["start"] + f, left, top, w, h, v["opacity"], v["rotation"]))
    return out


def sample_clip(spec: dict, clip_id: str, fps: float, frame_size: tuple[int, int] | None = None,
                context: dict | None = None, library: Any = None) -> list[Sample]:
    """Per-frame ``Sample`` values of one clip. Raise ``SpecError`` for a bad spec or unknown id."""
    doc = _doc(spec, fps, frame_size, context, library)
    size = tuple(doc["frame_size"])
    for clip in doc["clips"]:
        if clip["id"] == clip_id:
            return _samples(clip, fps, size)
    raise SpecError([_unknown("clip", clip_id, "clip_id", [c["id"] for c in doc["clips"]])])


def _unknown(what: str, value: Any, where: str, valid: list[str]) -> Problem:
    listed = ", ".join(valid[:20]) + (", ..." if len(valid) > 20 else "")
    return Problem(f"unknown_{what}", where, f"{what} {value!r} is not in the spec",
                   f"Set {where} to one of: {listed or '(the spec has none)'}.")


def _corners_box(s: Sample) -> tuple[float, float, float, float]:
    """Bounding box (left, top, right, bottom) of the rect rotated about its centre."""
    if abs(s.rotation) < _EPS:
        return s.x, s.y, s.x + s.w, s.y + s.h
    a = math.radians(s.rotation)
    cx, cy = s.x + s.w / 2, s.y + s.h / 2
    hw = (abs(s.w * math.cos(a)) + abs(s.h * math.sin(a))) / 2
    hh = (abs(s.w * math.sin(a)) + abs(s.h * math.cos(a))) / 2
    return cx - hw, cy - hh, cx + hw, cy + hh


def _t(frame: int, fps: float) -> str:
    return f"frame {frame} ({frame / float(fps):.2f}s)"


class _Checker:
    def __init__(self, doc: dict, fps: float, context: dict | None):
        self.doc, self.fps, self.context = doc, fps, context or {}
        self.size = tuple(doc["frame_size"])
        self.clips = {c["id"]: c for c in doc["clips"]}
        self.mounts: dict[str, list[str]] = {}  # top-level mount id -> its clip ids (from the 'from' notes)
        for c in doc["clips"]:
            note = c.get("from")
            if isinstance(note, dict) and isinstance(note.get("mount"), str) and note["mount"] not in self.clips:
                self.mounts.setdefault(note["mount"], []).append(c["id"])
        self.tracks = [t["id"] for t in doc["tracks"]]
        self._cache: dict[str, list[Sample]] = {}
        self.problems: list[Problem] = []

    def samples(self, cid: str) -> list[Sample]:
        if cid not in self._cache:
            self._cache[cid] = _samples(self.clips[cid], self.fps, self.size)
        return self._cache[cid]

    def fail(self, code: str, where: str, message: str, fix: str) -> None:
        self.problems.append(Problem(code, where, message, fix))

    def time(self, a: dict, name: str, where: str) -> int | None:
        try:
            return parse_time(a[name], self.fps)
        except TimeFormatError as exc:
            self.fail("bad_time", f"{where}.{name}", str(exc), f"Set {where}.{name} to a time such as 50 or '2s'.")
            return None

    def number(self, a: dict, name: str, default: float, where: str, lo: float = 0.0, hi: float = math.inf):
        v = a.get(name, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            bound = f"{lo} to {hi}" if math.isfinite(hi) else f"{lo} or more"
            self.fail("bad_value", f"{where}.{name}", f"{name} {v!r} is not a number from {bound}",
                      f"Set {where}.{name} to a number from {bound}.")
            return None
        return float(v)

    def clip(self, a: dict, name: str, where: str, whole: bool = False) -> dict | None:
        """The clip named by ``a[name]``. A mount id means the whole mount when ``whole`` (earliest
        start to latest end), else its only clip; a mount with several clips is then a problem."""
        cid = a[name]
        if cid in self.clips:
            return self.clips[cid]
        if cid in self.mounts:
            ids = self.mounts[cid]
            if whole:
                start = min(self.clips[i]["start"] for i in ids)
                end = max(self.clips[i]["start"] + self.clips[i]["duration"] for i in ids)
                return {"id": cid, "start": start, "duration": end - start, "track": None}
            if len(ids) == 1:
                return self.clips[ids[0]]
            self.fail("mount_has_clips", f"{where}.{name}", f"mount '{cid}' has {len(ids)} clips, and this assertion "
                      "checks one clip", f"Set {where}.{name} to one of {', '.join(ids)}.")
            return None
        self.problems.append(_unknown("clip", cid, f"{where}.{name}", sorted(self.clips) + sorted(self.mounts)))
        return None

    # -- kinds ---------------------------------------------------------------------------

    def appearsBy(self, a: dict, where: str) -> None:
        clip, by = self.clip(a, "clip", where), self.time(a, "by", where)
        level = self.number(a, "min_opacity", 0.9, where, 0.0, 1.0)
        if clip is None or by is None or level is None:
            return
        first = next((s.frame for s in self.samples(clip["id"]) if s.opacity >= level - _EPS), None)
        if first is not None and first <= by:
            return
        cid = clip["id"]
        if first is None:
            peak = max(s.opacity for s in self.samples(cid))
            self.fail("not_visible", where, f"clip '{cid}' never reaches opacity {level:g} (its highest is {peak:.3f})",
                      f"Animate the opacity of '{cid}' up to at least {level:g}, or lower {where}.min_opacity.")
        elif clip["start"] > by:
            self.fail("appears_late", where, f"clip '{cid}' starts at {_t(clip['start'], self.fps)}, "
                      f"after the wanted {_t(by, self.fps)}",
                      f"Move '{cid}' to start {clip['start'] - by} frames earlier, or set {where}.by to {first} or later.")
        else:
            self.fail("appears_late", where, f"clip '{cid}' reaches opacity {level:g} at {_t(first, self.fps)}, "
                      f"{first - by} frames after the wanted {_t(by, self.fps)}",
                      f"Shorten or move the opacity tween of '{cid}' so it reaches {level:g} {first - by} frames "
                      "earlier, or move the clip earlier.")

    def before(self, a: dict, where: str) -> None:
        ca, cb = self.clip(a, "a", where, whole=True), self.clip(a, "b", where, whole=True)
        gap = self.time(a, "gap", where) if "gap" in a else None
        if ca is None or cb is None or ("gap" in a and gap is None):
            return
        need = gap if gap is not None else 1
        have = cb["start"] - ca["start"]
        if have >= need:
            return
        want = f"at least {gap} frames before" if gap is not None else "before"
        self.fail("order", where, f"'{ca['id']}' starts at frame {ca['start']} and '{cb['id']}' at frame "
                  f"{cb['start']}; wanted '{ca['id']}' {want} '{cb['id']}'",
                  f"Move '{cb['id']}' {need - have} frames later or '{ca['id']}' {need - have} frames earlier.")

    def staysInFrame(self, a: dict, where: str) -> None:
        clip = self.clip(a, "clip", where)
        margin = self.number(a, "margin", 0.0, where, 0.0, 0.49)
        if clip is None or margin is None:
            return
        width, height = self.size
        lo_x, lo_y, hi_x, hi_y = margin * width, margin * height, width - margin * width, height - margin * height
        for s in self.samples(clip["id"]):
            if s.opacity <= _EPS:
                continue
            left, top, right, bottom = _corners_box(s)
            over = {"left": lo_x - left, "top": lo_y - top, "right": right - hi_x, "bottom": bottom - hi_y}
            side, px = max(over.items(), key=lambda kv: kv[1])
            if px > 0.5:  # half a pixel: rounding of the rect, not a real overshoot
                worst = max(max(lo_x - b[0], lo_y - b[1], b[2] - hi_x, b[3] - hi_y)
                            for b in (_corners_box(x) for x in self.samples(clip["id"]) if x.opacity > _EPS))
                if "content" not in clip:
                    fix = (f"Add \"content\": {{'w', 'h', 'anchor'}} to '{clip['id']}' (text.content_box gives it "
                           "for a title) so only what is drawn is checked, or reduce its x/y/scale animation by "
                           f"{px:.0f} px.")
                elif len({(x.x, x.y, x.w, x.h, x.rotation) for x in self.samples(clip["id"])}) == 1:
                    away = {"left": "right", "right": "left", "top": "down", "bottom": "up"}[side]
                    fix = (f"Make the text of '{clip['id']}' smaller with text.fit_size, wrap it (text.wrap), or "
                           f"move its box {math.ceil(worst)} px {away}.")
                else:
                    fix = (f"Reduce the x/y/scale animation of '{clip['id']}' so it stays {px:.0f} px further "
                           f"from the {side} edge, or set its opacity to 0 while it is outside.")
                self.fail("leaves_frame", where,
                          f"{'the content of ' if 'content' in clip else ''}clip '{clip['id']}' leaves the frame"
                          f"{' less margin' if margin else ''} first at "
                          f"{_t(s.frame, self.fps)}, {px:.1f} px past the {side} edge (at most {worst:.1f} px)",
                          fix)
                return

    def stillAfter(self, a: dict, where: str) -> None:
        clip, after = self.clip(a, "clip", where), self.time(a, "after", where)
        if clip is None or after is None:
            return
        rest = [s for s in self.samples(clip["id"]) if s.frame >= after]
        if not rest:
            return
        ref = rest[0].values()
        for s in rest[1:]:
            changed = [k for k, v in s.values().items() if abs(v - ref[k]) > 1e-3]
            if changed:
                last = max(s2.frame for s1, s2 in zip(rest, rest[1:])
                           if any(abs(v - s1.values()[k]) > 1e-3 for k, v in s2.values().items()))
                self.fail("still_moving", where,
                          f"clip '{clip['id']}' still changes {', '.join(changed)} at {_t(s.frame, self.fps)}, "
                          f"after the wanted {_t(after, self.fps)}",
                          f"End the animation of '{clip['id']}' by timeline frame {after} (it moves until frame "
                          f"{last}), or set {where}.after to {last} or later.")
                return

    def onBeat(self, a: dict, where: str) -> None:
        clip = self.clip(a, "clip", where, whole=True)
        tol = self.number(a, "tolerance", 1, where)
        if clip is None or tol is None:
            return
        bpm = self.context.get("bpm")
        if not isinstance(bpm, (int, float)) or isinstance(bpm, bool) or bpm <= 0:
            self.fail("no_beat_grid", where, "onBeat needs a beat grid, but context has no bpm",
                      "Pass context={'bpm': ..., 'beat_offset': ...}, for example from audio_analysis.spec_context.")
            return
        offset = self.context.get("beat_offset", 0)
        start = clip["start"]
        try:
            n0 = math.floor((start / float(self.fps) - float(parse_seconds(offset, self.fps))) * bpm / 60)
        except TimeFormatError as exc:
            self.fail("bad_beat_grid", "context.beat_offset", str(exc), "Set context.beat_offset to a time such as '0.25s'.")
            return
        corrections = self.context.get("beat_corrections")
        beats = [beat_frame(n, self.fps, bpm, offset, corrections) for n in range(max(0, n0 - 1), n0 + 3)]
        nearest = min(beats, key=lambda b: abs(b - start))
        if abs(nearest - start) > tol:
            n = max(0, n0 - 1) + beats.index(nearest)
            self.fail("off_beat", where, f"clip '{clip['id']}' starts at frame {start}, {start - nearest:+d} frames "
                      f"from beat {n} (frame {nearest}); tolerance is {tol:g}",
                      f"Set the start of '{clip['id']}' to 'beat:{n}' (frame {nearest}).")

    def holdsFor(self, a: dict, where: str) -> None:
        clip, need = self.clip(a, "clip", where), self.time(a, "min", where)
        level = self.number(a, "min_opacity", 0.9, where, 0.0, 1.0)
        if clip is None or need is None or level is None:
            return
        best = run = 0
        for s in self.samples(clip["id"]):
            run = run + 1 if s.opacity >= level - _EPS else 0
            best = max(best, run)
        if best < need:
            self.fail("too_short", where, f"clip '{clip['id']}' is at opacity {level:g} or more for {best} frames "
                      f"({best / float(self.fps):.2f}s); wanted at least {need} ({need / float(self.fps):.2f}s)",
                      f"Make '{clip['id']}' {need - best} frames longer, or shorten its fade in or fade out "
                      f"by {need - best} frames.")

    def noOverlap(self, a: dict, where: str) -> None:
        track = a["track"]
        if track not in self.tracks:
            self.problems.append(_unknown("track", track, f"{where}.track", self.tracks))
            return
        clips = sorted((c for c in self.doc["clips"] if c["track"] == track), key=lambda c: (c["start"], c["id"]))
        for c1, c2 in zip(clips, clips[1:]):
            end = c1["start"] + c1["duration"]
            if c2["start"] < end:
                self.fail("overlap", where, f"'{c1['id']}' (frames {c1['start']}-{end - 1}) overlaps '{c2['id']}' "
                          f"(from frame {c2['start']}) by {end - c2['start']} frames on track '{track}'",
                          f"Move '{c2['id']}' {end - c2['start']} frames later or shorten '{c1['id']}' by "
                          f"{end - c2['start']} frames.")

    def endsBy(self, a: dict, where: str) -> None:
        clip, by = self.clip(a, "clip", where, whole=True), self.time(a, "by", where)
        if clip is None or by is None:
            return
        end = clip["start"] + clip["duration"]
        if end > by:
            self.fail("ends_late", where, f"clip '{clip['id']}' ends at {_t(end, self.fps)}, {end - by} frames after "
                      f"the wanted {_t(by, self.fps)}",
                      f"Shorten '{clip['id']}' by {end - by} frames or move it {end - by} frames earlier.")


def check_motion(spec: dict, assertions: list[dict], fps: float, frame_size: tuple[int, int] | None = None,
                 context: dict | None = None, library: Any = None) -> list[Problem]:
    """Evaluate motion assertions against the spec. Empty list means all hold.

    For a spec with component mounts, each component's own ``assertions`` are checked too,
    with clip ids, track roles and times turned into the mount's timeline terms.
    """
    try:
        doc = _doc(spec, fps, frame_size or spec.get("frame_size") or DEFAULT_FRAME_SIZE, context, library)
    except SpecError as exc:
        return list(exc.problems)
    checker = _Checker(doc, fps, context)
    if not isinstance(assertions, list):
        return [Problem("bad_type", "assertions", "assertions must be a list",
                        "Pass a list of objects such as {'kind': 'appearsBy', 'clip': 'title', 'by': '2s'}.")]
    from ..edit.components import expand, has_components, mount_assertions
    from ..edit.positions import resolve_positions
    listed = [(f"assertions[{i}]", a) for i, a in enumerate(assertions)]
    if has_components(spec):
        expanded, _ = expand(spec, library, fps=fps, context=context, frame_size=frame_size)
        resolved, _ = resolve_positions(expanded, fps, context)
        for j, a in enumerate(mount_assertions(spec, resolved, library, fps)):
            mount = a.pop("_mount")
            listed.append((f"mount '{mount}' assertions[{j}]", a))
    for where, a in listed:
        if not isinstance(a, dict) or a.get("kind") not in KINDS:
            kind = a.get("kind") if isinstance(a, dict) else None
            checker.fail("unknown_kind", f"{where}.kind", f"assertion kind {kind!r} is unknown",
                         f"Set {where}.kind to one of: {', '.join(KINDS)}.")
            continue
        kind = a["kind"]
        required, optional = KINDS[kind]
        missing = [f for f in required if f not in a]
        extra = [f for f in a if f not in ("kind", *required, *optional)]
        if missing:
            checker.fail("missing_field", where, f"{kind} needs {', '.join(missing)}",
                         f"Add {', '.join(f'{where}.{m}' for m in missing)}.")
        if extra:
            checker.fail("unknown_field", where, f"{kind} has no field {', '.join(extra)}",
                         f"Remove {', '.join(extra)}; {kind} takes {', '.join((*required, *optional))}.")
        if missing or extra:
            continue
        getattr(checker, kind)(a, where)
    return checker.problems
