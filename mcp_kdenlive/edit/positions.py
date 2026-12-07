"""Relative positions for clip ``start`` and marker ``at``, plus stagger groups.

Rules implemented here:

- A position is ``<anchor>`` optionally followed by ``+<time>`` or ``-<time>``.
- Anchors:
  - an absolute time value (see ``spec.parse_time``), e.g. ``"4s"``, ``120``, ``"4s+2f"``
  - ``after:<clip id>``: the end of that clip (``start + duration``, end exclusive, so the
    new clip touches it without overlap)
  - ``with:<clip id>``: the start of that clip
  - ``after:prev`` / ``with:prev``: the previous clip in the flattened ``clips`` list.
    For a stagger group, ``prev`` in the group's ``start`` is the clip before the group.
    ``prev`` is not valid in marker positions.
  - ``marker:<label>``: a marker with that label, from the spec's own markers first,
    then from ``context["markers"]`` (each ``{"label": ..., "at" | "frame": ...}``)
  - ``beat:<n>``: beat ``n`` (0-based) from ``context = {"bpm": ..., "beat_offset": ...}``,
    computed from the index every time in seconds, ``floor((offset_s + n * 60 / bpm) * fps + 0.5)``
    (half-up) on exact fractions, so rounding never accumulates and the offset keeps its
    sub-frame part (``"0.213s"`` is not rounded to a frame first).
- Names may contain ``+`` or ``-``. When a name such as ``shot-2`` exists as written, it
  wins over the reading ``shot`` with offset ``-2``. Otherwise the rightmost ``+``/``-``
  whose suffix is a valid time starts the offset.
- A clip may give ``end`` (any position, end exclusive) instead of ``duration``: its duration is
  ``end - start``, and ``end`` is removed from the resolved clip. ``after:<id>`` of such a clip is its
  ``end``.
- A stagger group ``{"group": [clip, ...], "start": <position>, "stagger": <time>}``
  expands to its clips with ``start = <position> + i * stagger``. Members must not have
  their own ``start``.
- Resolution runs in dependency order (depth first, memoised). Unknown ids, unknown or
  ambiguous markers, a missing beat grid and dependency cycles are reported as
  ``Problem`` values. A node that depends on a failed node fails silently, so one error
  is reported once.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable

from .spec import (Problem, TimeFormatError, deep_copy, exact_fps, is_group, parse_seconds, parse_time,
                   round_half_up)

_BEAT_RE = re.compile(r"^beat:(\d+)(?:([+-])(.+))?$")
_NAMED = ("after:", "with:", "marker:")


@dataclass
class FlatClip:
    """One clip after group expansion, with what its ``start`` needs for resolution."""

    data: dict
    where: str
    prev_id: str | None
    stagger_offset: int = 0
    prev_plain: str | None = None  # previous clip id, used when prev_id names a mount the spec has no table for


def _clip_where(index: int, clip: Any, member: int | None = None) -> str:
    base = f"clips[{index}]" if member is None else f"clips[{index}].group[{member}]"
    if isinstance(clip, dict) and isinstance(clip.get("id"), str):
        return f"{base} (id '{clip['id']}')"
    return base


def expand_groups(spec: dict, fps: float) -> tuple[list[FlatClip], list[Problem]]:
    """Flatten stagger groups into a list of clips in list order."""
    flat: list[FlatClip] = []
    problems: list[Problem] = []
    prev_id: str | None = None
    prev_plain: str | None = None
    clips = spec.get("clips", [])
    if not isinstance(clips, list):
        return flat, problems
    for i, entry in enumerate(clips):
        if not isinstance(entry, dict):
            continue
        if not is_group(entry):
            flat.append(FlatClip(entry, _clip_where(i, entry), prev_id, 0, prev_plain))
            prev_plain = entry.get("id") if isinstance(entry.get("id"), str) else prev_plain
            note = entry.get("from")
            if isinstance(note, dict) and isinstance(note.get("mount"), str):
                prev_id = note["mount"]  # 'prev' after a mount means the whole mount
            else:
                prev_id = entry.get("id") if isinstance(entry.get("id"), str) else prev_id
            continue
        members = entry.get("group")
        if not isinstance(members, list) or not members:
            problems.append(Problem("bad_group", f"clips[{i}].group", "group must be a non-empty list of clips",
                                    f"Set clips[{i}].group to a list of clip objects."))
            continue
        try:
            stagger = parse_time(entry.get("stagger", 0), fps)
        except TimeFormatError as exc:
            problems.append(Problem("bad_time", f"clips[{i}].stagger", str(exc),
                                    f"Set clips[{i}].stagger to a time such as '0.08s' or 2."))
            stagger = 0
        if "start" not in entry:
            problems.append(Problem("missing_field", f"clips[{i}].start", "group has no start",
                                    f"Add clips[{i}].start with a position such as 0 or 'after:prev'."))
        group_prev = prev_id
        for j, member in enumerate(members):
            where = _clip_where(i, member, j)
            if not isinstance(member, dict):
                continue
            if "start" in member:
                problems.append(Problem("start_in_group", f"{where}.start",
                                        "a clip inside a group takes its start from the group",
                                        f"Remove {where}.start; set clips[{i}].start and clips[{i}].stagger instead."))
            data = dict(member)
            data["start"] = entry.get("start", 0)
            flat.append(FlatClip(data, where, group_prev, j * stagger, group_prev))
            prev_id = member.get("id") if isinstance(member.get("id"), str) else prev_id
            prev_plain = prev_id
    return flat, problems


def _split_named(body: str, known: Callable[[str], bool], fps: float) -> tuple[str, int] | None:
    """Split ``name[+-time]`` into (name, signed offset). Return None if no reading is known."""
    if known(body):
        return body, 0
    for k in range(len(body) - 1, 0, -1):
        if body[k] not in "+-":
            continue
        name, suffix = body[:k], body[k + 1:]
        try:
            off = parse_time(suffix, fps)
        except TimeFormatError:
            continue
        if off >= 0 and known(name):
            return name, off if body[k] == "+" else -off
    return None


def _split_absolute(text: str, fps: float) -> int:
    """Parse ``<time>[+-<time>]``. Raise TimeFormatError if invalid."""
    for k in range(1, len(text)):
        if text[k] in "+-":
            base = parse_time(text[:k], fps)
            off = parse_time(text[k + 1:], fps)
            return base + off if text[k] == "+" else base - off
    return parse_time(text, fps)


def beat_frame(n: int, fps: float, bpm: Any, beat_offset: Any = 0, corrections: Any = None) -> int:
    """Frame of beat ``n``: ``floor((offset_s + n * 60 / bpm + c) * fps + 0.5)``, exact fractions.

    ``corrections`` is ``[[from_s, offset_s], ...]`` (``context["beat_corrections"]`` from
    ``audio_analysis.tempo_map``): ``c`` is the offset of the last step whose ``from_s`` is
    at or before the beat's constant-grid time, else 0.
    """
    offset_s = parse_seconds(beat_offset, fps)
    t = offset_s + n * Fraction(60) / Fraction(str(bpm))
    c = Fraction(0)
    for step in sorted(corrections or [], key=lambda s: float(s[0])):
        if Fraction(str(step[0])) <= t:
            c = Fraction(str(step[1]))
    return round_half_up((t + c) * exact_fps(fps))


class _Resolver:
    """Depth-first resolver over clip starts and marker positions."""

    def __init__(self, flat: list[FlatClip], markers: list, fps: float, context: dict | None):
        self.fps = fps
        self.context = context or {}
        self.clips: dict[str, FlatClip] = {}
        for fc in flat:
            cid = fc.data.get("id")
            if isinstance(cid, str) and cid not in self.clips:
                self.clips[cid] = fc
        self.markers = [m for m in markers if isinstance(m, dict)]
        self.marker_where = {id(m): f"markers[{i}]" for i, m in enumerate(markers) if isinstance(m, dict)}
        self.problems: list[Problem] = []
        self.done: dict[tuple, int | None] = {}
        self.stack: list[tuple] = []
        self.stack_names: list[str] = []
        self.reported_cycles: set[frozenset] = set()

    # -- helpers -------------------------------------------------------------

    def _add(self, code: str, where: str, message: str, fix: str) -> None:
        self.problems.append(Problem(code, where, message, fix))

    def _context_markers(self, label: str) -> list[int]:
        found = []
        for m in self.context.get("markers", []) or []:
            if isinstance(m, dict) and (m.get("label", m.get("comment")) == label):
                try:
                    found.append(parse_time(m.get("at", m.get("frame")), self.fps))
                except TimeFormatError:
                    continue
        return found

    def _known_label(self, label: str) -> bool:
        return any(m.get("label") == label for m in self.markers) or bool(self._context_markers(label))

    # -- node evaluation -------------------------------------------------------

    def clip_start(self, cid: str) -> int | None:
        return self._visit(("clip", cid), cid, lambda: self._eval_clip(self.clips[cid]))

    def clip_end(self, cid: str) -> int | None:
        """The ``end`` position of a clip that gives one instead of ``duration``."""
        fc = self.clips[cid]
        return self._visit(("end", cid), f"{cid} end", lambda: self._eval_expr(fc.data.get("end"), f"{fc.where}.end",
                                                                                fc.prev_plain or fc.prev_id, True))

    def marker_at(self, marker: dict) -> int | None:
        name = f"marker '{marker.get('label')}'"
        return self._visit(("marker", id(marker)), name, lambda: self._eval_marker(marker))

    def _visit(self, key: tuple, name: str, compute: Callable[[], int | None]) -> int | None:
        if key in self.done:
            return self.done[key]
        if key in self.stack:
            start = self.stack.index(key)
            cycle = self.stack_names[start:] + [name]
            members = frozenset(self.stack[start:])
            if members not in self.reported_cycles:
                self.reported_cycles.add(members)
                self._add("cycle", self.stack_names[start],
                          "positions depend on each other in a cycle: " + " -> ".join(cycle),
                          f"Change the start or at of {cycle[0]} to a position that does not depend on {cycle[-2]}.")
            return None
        self.stack.append(key)
        self.stack_names.append(name)
        try:
            value = compute()
        finally:
            self.stack.pop()
            self.stack_names.pop()
        self.done[key] = value
        return value

    def _eval_clip(self, fc: FlatClip) -> int | None:
        prev = fc.prev_id if fc.prev_id is None or fc.prev_id in self.clips else fc.prev_plain
        base = self._eval_expr(fc.data.get("start"), f"{fc.where}.start", prev, allow_prev=True)
        return None if base is None else base + fc.stagger_offset

    def _eval_marker(self, marker: dict) -> int | None:
        return self._eval_expr(marker.get("at"), f"{self.marker_where[id(marker)]}.at", None, allow_prev=False)

    def _eval_expr(self, expr: Any, where: str, prev_id: str | None, allow_prev: bool) -> int | None:
        if not isinstance(expr, str):
            try:
                return parse_time(expr, self.fps)
            except TimeFormatError as exc:
                self._add("bad_position", where, str(exc), f"Set {where} to a frame count, a time such as '4s', or a position such as 'after:intro'.")
                return None
        text = expr.strip()
        m = _BEAT_RE.match(text)
        if m:
            return self._eval_beat(int(m.group(1)), m.group(2), m.group(3), where)
        for prefix in _NAMED:
            if text.startswith(prefix):
                return self._eval_named(prefix, text[len(prefix):], where, prev_id, allow_prev)
        try:
            return _split_absolute(text, self.fps)
        except TimeFormatError as exc:
            self._add("bad_position", where, str(exc),
                      f"Set {where} to a time, or to 'after:<id>', 'with:<id>', 'marker:<label>' or 'beat:<n>' with an optional +/- offset.")
            return None

    def _eval_beat(self, n: int, sign: str | None, off_text: str | None, where: str) -> int | None:
        bpm = self.context.get("bpm")
        if bpm is None:
            self._add("no_beat_grid", where, f"beat:{n} needs a beat grid, but the context has no bpm",
                      f"Pass context={{'bpm': ..., 'beat_offset': ...}} or change {where} to a time.")
            return None
        try:
            if Fraction(str(bpm)) <= 0:
                raise ValueError
            frame = beat_frame(n, self.fps, bpm, self.context.get("beat_offset", 0),
                               self.context.get("beat_corrections"))
        except (ValueError, TimeFormatError) as exc:
            self._add("bad_beat_grid", "context", f"beat grid is invalid: bpm={bpm!r}, beat_offset={self.context.get('beat_offset')!r} ({exc})",
                      "Set context bpm to a positive number and context beat_offset to a time such as '0.2s'.")
            return None
        if sign is None:
            return frame
        try:
            off = parse_time(off_text, self.fps)
        except TimeFormatError as exc:
            self._add("bad_position", where, str(exc), f"Write the offset in {where} as a time, for example 'beat:{n}+2f'.")
            return None
        return frame + off if sign == "+" else frame - off

    def _eval_named(self, prefix: str, body: str, where: str, prev_id: str | None, allow_prev: bool) -> int | None:
        if prefix == "marker:":
            split = _split_named(body, self._known_label, self.fps)
            if split is None:
                self._add("unknown_marker", where, f"no marker with label '{body}' in the spec or the context",
                          f"Change the label in {where} to an existing marker label, or add that marker.")
                return None
            label, off = split
            base = self._marker_by_label(label, where)
            return None if base is None else base + off

        def known(name: str) -> bool:
            return (name == "prev" and allow_prev) or name in self.clips

        split = _split_named(body, known, self.fps)
        if split is None:
            if body.split("+")[0].split("-")[0] == "prev" or body == "prev":
                if not allow_prev:
                    self._add("prev_in_marker", where, "'prev' is only valid in clip start positions",
                              f"Change {where} to 'with:<clip id>' or 'after:<clip id>'.")
                else:
                    self._add("no_prev", where, "there is no previous clip in the clips list",
                              f"Change {where} to an absolute time such as 0.")
                return None
            self._add("unknown_id", where, f"no clip with id '{body}'",
                      f"Change the id in {where} to an existing clip id ({', '.join(sorted(self.clips)) or 'none defined'}).")
            return None
        name, off = split
        if name == "prev":
            if prev_id is None:
                self._add("no_prev", where, "there is no previous clip in the clips list",
                          f"Change {where} to an absolute time such as 0.")
                return None
            name = prev_id
        start = self.clip_start(name)
        if start is None:
            return None
        if prefix == "with:":
            return start + off
        if self.clips[name].data.get("end") is not None and self.clips[name].data.get("duration") is None:
            end = self.clip_end(name)
            return None if end is None else end + off
        if self.clips[name].data.get("_mount") and self.clips[name].data.get("duration") is None:
            end = self.mount_end(name)
            return None if end is None else end + off
        try:
            duration = parse_time(self.clips[name].data.get("duration"), self.fps)
        except TimeFormatError:
            return None  # reported by validate on that clip's duration
        return start + duration + off

    def mount_end(self, mount_id: str) -> int | None:
        """End of a mount without a duration: the end of its last clip."""
        ends = []
        for cid, fc in self.clips.items():
            if cid.startswith(mount_id + ".") and not fc.data.get("_mount"):
                start = self.clip_start(cid)
                try:
                    duration = parse_time(fc.data.get("duration"), self.fps)
                except TimeFormatError:
                    return None
                if start is None:
                    return None
                ends.append(start + duration)
        return max(ends) if ends else self.clip_start(mount_id)

    def _marker_by_label(self, label: str, where: str) -> int | None:
        own = [m for m in self.markers if m.get("label") == label]
        if len(own) > 1:
            self._add("ambiguous_marker", where, f"{len(own)} markers in the spec have label '{label}'",
                      f"Give each marker a unique label, then point {where} at one of them.")
            return None
        if own:
            return self.marker_at(own[0])
        found = self._context_markers(label)
        if len(found) > 1:
            self._add("ambiguous_marker", where, f"{len(found)} context markers have label '{label}'",
                      f"Rename the duplicate markers in the project, or change {where} to a time.")
            return None
        return found[0]


def position_frames(positions: list, fps: float, context: dict | None = None,
                    spec: dict | None = None) -> tuple[list[int], list[Problem]]:
    """Frames of ``positions`` (times, frame numbers or any position: ``"beat:4"``, ``"marker:drop"``,
    ``"after:intro"`` with ``spec`` for clip ids), and the problems of those that do not resolve."""
    base = deep_copy(spec) if isinstance(spec, dict) else {"clips": []}
    own = base.get("markers") if isinstance(base.get("markers"), list) else []
    label = "__position_frames {}"  # a label no spec uses
    base["markers"] = [*own, *({"label": label.format(i), "at": p} for i, p in enumerate(positions))]
    resolved, problems = resolve_positions(base, fps, context)
    frames, out = [], []
    for i, p in enumerate(positions):
        at = resolved["markers"][len(own) + i]["at"]
        mine = [q for q in problems if q.where == f"markers[{len(own) + i}].at"]
        if mine or not isinstance(at, int):
            q = (mine or [Problem("bad_position", "", f"{p!r} did not resolve", "")])[0]
            out.append(Problem(q.code, f"at[{i}]", f"{p!r}: {q.message}",
                               q.fix.replace(f"markers[{len(own) + i}].at", f"at[{i}]") or
                               "Give a time, a frame number or an edit-spec position."))
        else:
            frames.append(at)
    return frames, out


_BEATS_RE = re.compile(r"^\s*(\d+(?:\.\d+)?|\d+/\d+)\s*beats?\s*$")


class PositionError(ValueError):
    """A position or a length that did not resolve; ``problem`` has the fix line."""

    def __init__(self, problem: Problem):
        super().__init__(f"{problem.message}. {problem.fix}")
        self.problem = problem


def beats_of(value: Any) -> Fraction | None:
    """The number of beats in a length such as ``"1beat"``, ``"0.5beats"`` or ``"2 beats"``; None for
    any other value (a time or a frame count)."""
    m = _BEATS_RE.match(value) if isinstance(value, str) else None
    return Fraction(m.group(1)) if m else None


def _grid(context: dict | None, where: str, value: Any) -> Fraction:
    bpm = (context or {}).get("bpm")
    try:
        if bpm is not None and Fraction(str(bpm)) > 0:
            return Fraction(str(bpm))
    except ValueError:
        pass
    raise PositionError(Problem("no_beat_grid", where, f"{value!r} is a length in beats, but the context has no "
                                "valid bpm", f"Pass context={{'bpm': ..., 'beat_offset': ...}} (spec_context gives it) "
                                f"or give {where} as a time such as '0.5s'."))


def length_frames(value: Any, fps: float, context: dict | None = None, where: str = "length") -> int:
    """Frames of a length: a time or a frame count (``spec.parse_time``), or beats (``"1beat"``,
    ``"0.5beats"``), which need ``context["bpm"]``: ``round(beats * 60 / bpm * fps)``, half up."""
    beats = beats_of(value)
    if beats is None:
        try:
            return parse_time(value, fps)
        except TimeFormatError as exc:
            raise PositionError(Problem("bad_length", where, str(exc), f"Give {where} as a time such as '0.5s', "
                                        "a frame count, or beats such as '1beat'.")) from exc
    bpm = _grid(context, where, value)
    return round_half_up(beats * 60 / bpm * exact_fps(fps))


def beat_steps(anchor: Any, step: Any, count: int, fps: float, context: dict | None = None,
               spec: dict | None = None, where: str = "stagger") -> list[int]:
    """Frame offsets from ``anchor`` of ``count`` points ``step`` apart (step 0 is 0).

    ``step`` in beats keeps each point on the beat grid: for ``anchor`` ``"beat:N"`` (with or without
    an offset) point ``i`` is ``beat_frame(N + i * step) - beat_frame(N)``, so a 12.5-frame beat gives
    12, 25, 37, 50 and never a rounded step times ``i``. For another anchor it is
    ``round(i * step * 60 / bpm * fps)``. Any other ``step`` is a time: ``i * frames(step)``."""
    beats = beats_of(step)
    if beats is None:
        return [i * length_frames(step, fps, context, where) for i in range(count)]
    bpm = _grid(context, where, step)
    m = _BEAT_RE.match(anchor) if isinstance(anchor, str) else None
    if m:
        ctx = context or {}
        n0 = int(m.group(1))
        first = beat_frame(n0, fps, bpm, ctx.get("beat_offset", 0), ctx.get("beat_corrections"))
        return [beat_frame(n0 + i * beats, fps, bpm, ctx.get("beat_offset", 0), ctx.get("beat_corrections")) - first
                for i in range(count)]
    return [round_half_up(i * beats * 60 / bpm * exact_fps(fps)) for i in range(count)]


def frame_of(position: Any, fps: float, context: dict | None = None, spec: dict | None = None) -> int:
    """The timeline frame of one position: a time, a frame number, ``"beat:19+0.3s"``,
    ``"marker:drop"`` or ``"after:intro"`` (``context`` for beats and markers, ``spec`` for clip ids).
    Raises ``PositionError`` (a ``ValueError`` whose ``problem`` has the fix line)."""
    frames, problems = position_frames([position], fps, context, spec)
    if problems:
        p = problems[0]
        raise PositionError(Problem(p.code, "position", p.message, p.fix.replace("at[0]", "the position")))
    return frames[0]


def resolve_positions(spec: dict, fps: float, context: dict | None = None) -> tuple[dict, list[Problem]]:
    """Return ``(resolved_spec, problems)``.

    In ``resolved_spec`` groups are expanded into plain clips, every clip ``start`` and
    marker ``at`` is an absolute int frame, and the input spec is not changed. Positions
    that could not be resolved keep their original value and have a problem.
    """
    out = deep_copy(spec) if isinstance(spec, dict) else {}
    flat, problems = expand_groups(out, fps)
    markers = out.get("markers", [])
    if not isinstance(markers, list):
        markers = []
    resolver = _Resolver(flat, markers, fps, context)
    mounts = out.get("mounts") if isinstance(out.get("mounts"), list) else []
    for m in mounts:  # components: a mount is one span that anchors can name
        if isinstance(m, dict) and isinstance(m.get("id"), str) and m["id"] not in resolver.clips:
            data = {"id": m["id"], "start": m.get("start"), "duration": m.get("duration"), "_mount": True}
            resolver.clips[m["id"]] = FlatClip(data, f"mount '{m['id']}'", m.get("prev"))
    resolved_clips = []
    for fc in flat:
        clip = dict(fc.data)
        cid = clip.get("id")
        if isinstance(cid, str) and resolver.clips.get(cid) is fc:
            value = resolver.clip_start(cid)
        else:  # missing or duplicate id: resolve without memoisation by id
            value = resolver._visit(("anon", id(fc)), fc.where, lambda fc=fc: resolver._eval_clip(fc))
        if value is not None:
            clip["start"] = value
        if isinstance(clip.get("in"), str) and clip["in"].strip().startswith("shot:"):
            from ..sources import shot_start  # the first frame of a shot of the source (sources.index)
            frame, problem = shot_start(clip.get("source"), clip["in"], fps, fc.where)
            if problem is not None:
                resolver._add(problem.code, problem.where, problem.message, problem.fix)
            else:
                clip["in"] = frame
        if clip.get("end") is not None and clip.get("duration") is None and isinstance(cid, str) \
                and resolver.clips.get(cid) is fc:
            end = resolver.clip_end(cid)
            if end is not None and value is not None:
                if end <= value:
                    resolver._add("end_before_start", f"{fc.where}.end", f"end (frame {end}) is not after the "
                                  f"start (frame {value})", f"Set {fc.where}.end to a position after its start.")
                else:
                    clip["duration"] = end - value
                    del clip["end"]
        resolved_clips.append(clip)
    for marker in resolver.markers:
        value = resolver.marker_at(marker)
        if value is not None:
            marker["at"] = value
    out["clips"] = resolved_clips
    if mounts:
        resolved_mounts = []
        for m in mounts:
            start = resolver.clip_start(m["id"])
            if m.get("duration") is not None:
                duration = parse_time(m["duration"], fps)
            else:
                end = resolver.mount_end(m["id"])
                duration = None if end is None or start is None else end - start
            resolved_mounts.append({**m, "start": start, "duration": duration})
        out["mounts"] = resolved_mounts
    if "markers" in out and isinstance(out["markers"], list):
        out["markers"] = markers
    return out, problems + resolver.problems
