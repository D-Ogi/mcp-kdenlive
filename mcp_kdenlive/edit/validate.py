"""Validation of an edit spec. Every problem carries a one-sentence fix naming the field.

Checks, in this order:

1. Structure: unknown field names (reported with the nearest valid name, so ``durration``
   gives "Rename ... to 'duration'"), missing required fields, wrong types.
2. ``version`` other than 1 (a missing ``version`` means 1).
3. ``fps`` in the spec that differs from the project fps (a missing ``fps`` means the
   project fps).
4. Duplicate track ids, duplicate clip ids (after group expansion), unknown track kind.
5. Position resolution problems (see ``positions``).
6. Per clip: unknown track, wrong track kind for the source, non-positive ``duration``,
   negative ``in``, zero or non-numeric ``speed``, negative ``start``.
   Source kind comes from the file extension: an audio file on a video track and an
   image on an audio track are wrong. A video file may sit on either kind (Kdenlive uses
   its audio or its picture). Unknown extensions are not checked.
7. Two clips that overlap on the same track. A clip occupies ``[start, start + duration)``,
   so touching clips do not overlap. The message names both ids and the overlapping
   frames.
8. ``animate`` on a clip: a list of tracks with known properties (x, y, scale, rotation,
   opacity), known eases, valid times, keyframes in order and inside the clip, no
   property animated twice (see ``animate.check_track``).
9. ``frame_size`` in the spec that differs from the project frame size, when given.
10. Markers: outside the sequence (``at < 0`` or ``at`` after the end of the last clip),
   and two markers on the same frame (Kdenlive keeps one marker per frame).
"""

from __future__ import annotations

import difflib
import math
from fractions import Fraction
from pathlib import PurePath
from typing import Any

from .animate import TRANSFORM_PROPERTIES, check_track
from .positions import resolve_positions
from .spec import (CLIP_FIELDS, CLIP_REQUIRED, GROUP_FIELDS, MARKER_FIELDS, MARKER_REQUIRED, SPEC_VERSION,
                   TOP_FIELDS, TRACK_FIELDS, TRACK_KINDS, Problem, TimeFormatError, is_group, parse_time)

__all__ = ["Problem", "validate", "format_problems", "source_kind", "find_overlaps", "source_length_problems"]

AUDIO_EXTENSIONS = frozenset({".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac", ".aif",
                              ".aiff", ".wma", ".ac3"})
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tif", ".tiff", ".webp", ".svg",
                              ".exr", ".kra", ".kdenlivetitle",
                              ".json", ".rawr"})  # picture without sound; .json/.rawr: glaxnimate vector clips
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".mxf", ".m4v", ".mpg", ".mpeg",
                              ".ts", ".mts", ".m2ts", ".wmv", ".flv", ".ogv", ".dv", ".mlt", ".kdenlive"})


def source_kind(source: str) -> str | None:
    """Return "audio", "image", "video" or None from a file extension; a colour (``color:#rrggbb``) is an image."""
    from .colour import is_colour
    if is_colour(source):
        return "image"
    ext = PurePath(source).suffix.lower()
    if ext in AUDIO_EXTENSIONS:
        return "audio"
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return None


def _unknown_fields(obj: dict, allowed: tuple[str, ...], where: str) -> list[Problem]:
    problems = []
    for key in obj:
        if key in allowed:
            continue
        close = difflib.get_close_matches(str(key), allowed, n=1, cutoff=0.6)
        if close:
            fix = f"Rename {where}.{key} to '{close[0]}'."
        else:
            fix = f"Remove {where}.{key}; valid fields are {', '.join(allowed)}."
        problems.append(Problem("unknown_field", f"{where}.{key}", f"unknown field '{key}'", fix))
    return problems


def _where(base: str, obj: Any) -> str:
    if isinstance(obj, dict) and isinstance(obj.get("id"), str):
        return f"{base} (id '{obj['id']}')"
    return base


def _check_structure(spec: dict, fps: float, frame_size: tuple[int, int] | None) -> list[Problem]:
    problems = _unknown_fields(spec, TOP_FIELDS, "spec")
    version = spec.get("version", SPEC_VERSION)
    if version != SPEC_VERSION or isinstance(version, bool):
        problems.append(Problem("unsupported_version", "spec.version", f"version {version!r} is not supported",
                                f"Set spec.version to {SPEC_VERSION}."))
    if "fps" in spec:
        try:
            same = Fraction(str(spec["fps"])) == Fraction(str(fps))
        except (ValueError, TypeError):
            same = False
        if not same:
            problems.append(Problem("fps_mismatch", "spec.fps",
                                    f"spec fps {spec['fps']!r} differs from the project fps {fps}",
                                    f"Set spec.fps to {fps} or remove it; times are counted in project frames."))
    if "frame_size" in spec:
        size = spec["frame_size"]
        if (not isinstance(size, (list, tuple)) or len(size) != 2
                or not all(isinstance(n, int) and not isinstance(n, bool) and n > 0 for n in size)):
            problems.append(Problem("bad_type", "spec.frame_size", f"frame_size {size!r} is not [width, height]",
                                    "Set spec.frame_size to [width, height] in pixels, such as [1920, 1080]."))
        elif frame_size is not None and tuple(size) != tuple(frame_size):
            problems.append(Problem("frame_size_mismatch", "spec.frame_size",
                                    f"spec frame_size {list(size)} differs from the project {list(frame_size)}",
                                    f"Set spec.frame_size to {list(frame_size)} or remove it."))
    for name in ("tracks", "clips", "markers"):
        if name in spec and not isinstance(spec[name], list):
            problems.append(Problem("bad_type", f"spec.{name}", f"{name} must be a list",
                                    f"Set spec.{name} to a list."))

    seen_tracks: set[str] = set()
    for i, track in enumerate(spec.get("tracks", []) if isinstance(spec.get("tracks"), list) else []):
        where = _where(f"tracks[{i}]", track)
        if not isinstance(track, dict):
            problems.append(Problem("bad_type", where, "a track must be an object",
                                    f"Set {where} to an object with 'id' and 'kind'."))
            continue
        problems += _unknown_fields(track, TRACK_FIELDS, where)
        tid = track.get("id")
        if not isinstance(tid, str) or not tid:
            problems.append(Problem("missing_field", f"{where}.id", "track has no string id",
                                    f"Set {where}.id to a name such as 'V1'."))
        elif tid in seen_tracks:
            problems.append(Problem("duplicate_id", f"{where}.id", f"track id '{tid}' is used twice",
                                    f"Change {where}.id to a unique name."))
        else:
            seen_tracks.add(tid)
        if track.get("kind") not in TRACK_KINDS:
            problems.append(Problem("bad_track_kind", f"{where}.kind", f"track kind {track.get('kind')!r} is unknown",
                                    f"Set {where}.kind to 'video' or 'audio'."))

    seen_clips: dict[str, str] = {}
    for i, entry in enumerate(spec.get("clips", []) if isinstance(spec.get("clips"), list) else []):
        if not isinstance(entry, dict):
            problems.append(Problem("bad_type", f"clips[{i}]", "a clip must be an object",
                                    f"Set clips[{i}] to an object with id, source, track, start and duration."))
            continue
        if is_group(entry):
            problems += _unknown_fields(entry, GROUP_FIELDS, f"clips[{i}]")
            members = entry["group"] if isinstance(entry["group"], list) else []
            items = [(f"clips[{i}].group[{j}]", m) for j, m in enumerate(members)]
            required = tuple(f for f in CLIP_REQUIRED if f != "start")
        else:
            items = [(f"clips[{i}]", entry)]
            required = CLIP_REQUIRED
        for base, clip in items:
            where = _where(base, clip)
            if not isinstance(clip, dict):
                problems.append(Problem("bad_type", base, "a clip must be an object",
                                        f"Set {base} to an object with id, source, track and duration."))
                continue
            problems += _unknown_fields(clip, CLIP_FIELDS, where)
            if "end" in clip and "duration" in clip:
                problems.append(Problem("end_and_duration", f"{where}.end", "the clip has both end and duration",
                                        f"Keep {where}.duration or {where}.end (a position, end exclusive), not both."))
            for name in required:
                if name not in clip and not (name == "duration" and "end" in clip):
                    problems.append(Problem("missing_field", f"{where}.{name}", f"clip has no '{name}'",
                                            f"Add {where}.{name}."))
            cid = clip.get("id")
            if "id" in clip and (not isinstance(cid, str) or not cid):
                problems.append(Problem("bad_type", f"{where}.id", "clip id must be a non-empty string",
                                        f"Set {where}.id to a name such as 'intro'."))
            elif isinstance(cid, str):
                if cid in seen_clips:
                    problems.append(Problem("duplicate_id", f"{where}.id",
                                            f"clip id '{cid}' is also used by {seen_clips[cid]}",
                                            f"Change {where}.id to a unique name."))
                else:
                    seen_clips[cid] = base
            if "source" in clip and (not isinstance(clip["source"], str) or not clip["source"]):
                problems.append(Problem("bad_type", f"{where}.source", "source must be a non-empty file path",
                                        f"Set {where}.source to the media file path."))
            else:
                from .colour import colour_problem
                bad = colour_problem(clip.get("source"), f"{where}.source")
                if bad:
                    problems.append(bad)

    for i, marker in enumerate(spec.get("markers", []) if isinstance(spec.get("markers"), list) else []):
        where = f"markers[{i}]"
        if not isinstance(marker, dict):
            problems.append(Problem("bad_type", where, "a marker must be an object",
                                    f"Set {where} to an object with 'at' and 'label'."))
            continue
        problems += _unknown_fields(marker, MARKER_FIELDS, where)
        for name in MARKER_REQUIRED:
            if name not in marker:
                problems.append(Problem("missing_field", f"{where}.{name}", f"marker has no '{name}'",
                                        f"Add {where}.{name}."))
        if "label" in marker and not isinstance(marker["label"], str):
            problems.append(Problem("bad_type", f"{where}.label", "label must be a string",
                                    f"Set {where}.label to a text label."))
    return problems


def find_overlaps(clips: list[dict]) -> list[tuple[dict, dict, int, int]]:
    """Return (a, b, first_frame, last_frame) for each overlapping pair on the same track.

    Clips need int ``start`` and ``duration``. Ranges are half-open; the reported last
    frame is inclusive.
    """
    found = []
    by_track: dict[str, list[dict]] = {}
    for c in clips:
        by_track.setdefault(c["track"], []).append(c)
    for items in by_track.values():
        items = sorted(items, key=lambda c: (c["start"], c["id"]))
        for i, a in enumerate(items):
            a_end = a["start"] + a["duration"]
            for b in items[i + 1:]:
                if b["start"] >= a_end:
                    break
                b_end = b["start"] + b["duration"]
                found.append((a, b, b["start"], min(a_end, b_end) - 1))
    return found


def _int_field(clip: dict, name: str, default: Any, fps: float, where: str,
               problems: list[Problem]) -> int | None:
    value = clip.get(name)
    if name == "in" and isinstance(value, str) and value.strip().startswith("shot:"):
        return None  # a shot that did not resolve: resolve_positions gave its problem
    try:
        return parse_time(clip.get(name, default), fps)
    except TimeFormatError as exc:
        problems.append(Problem("bad_time", f"{where}.{name}", str(exc),
                                f"Set {where}.{name} to frames like 12 or seconds like '0.5s'."))
        return None


def _listed(spec: dict, name: str) -> list:
    """``spec[name]`` when it is a list, else an empty list (the structure check gives its ``bad_type``)."""
    value = spec.get(name)
    return value if isinstance(value, list) else []


def _check_semantics(resolved: dict, fps: float) -> list[Problem]:
    problems: list[Problem] = []
    tracks = {t["id"]: t.get("kind") for t in _listed(resolved, "tracks")
              if isinstance(t, dict) and isinstance(t.get("id"), str)}
    placed: list[dict] = []
    seq_end = 0
    for i, clip in enumerate(resolved.get("clips", [])):
        if not isinstance(clip, dict):
            continue
        # Index i counts clips after group expansion, so the id is the reliable locator.
        where = f"clip '{clip['id']}'" if isinstance(clip.get("id"), str) else f"clips[{i}]"
        if "animate" in clip and not isinstance(clip["animate"], list):
            problems += _check_animate(clip, fps, where, None)  # the checks below read animate as a list
            continue
        track = clip.get("track")
        if "track" in clip and not isinstance(track, str):
            problems.append(Problem("bad_type", f"{where}.track", f"track {track!r} is not a track id",
                                    f"Set {where}.track to one track id as a string, one of "
                                    f"{', '.join(tracks) or '(none)'}."))
            track = None
        elif "track" in clip and track not in tracks:
            problems.append(Problem("unknown_track", f"{where}.track", f"track {track!r} is not in tracks",
                                    f"Set {where}.track to one of {', '.join(tracks) or '(none)'}, or add it to tracks."))
        source = clip.get("source")
        if isinstance(source, str) and track in tracks:
            kind = source_kind(source)
            if kind == "audio" and tracks[track] == "video":
                problems.append(Problem("wrong_track_kind", f"{where}.track",
                                        f"audio file '{source}' is on video track '{track}'",
                                        f"Set {where}.track to an audio track."))
            elif kind == "image" and tracks[track] == "audio":
                problems.append(Problem("wrong_track_kind", f"{where}.track",
                                        f"image '{source}' is on audio track '{track}'",
                                        f"Set {where}.track to a video track."))
        duration = _int_field(clip, "duration", None, fps, where, problems) if "duration" in clip else None
        if duration is not None and duration <= 0:
            problems.append(Problem("bad_duration", f"{where}.duration", f"duration is {duration} frames",
                                    f"Set {where}.duration to a positive time such as 25 or '1s'."))
            duration = None
        in_point = _int_field(clip, "in", 0, fps, where, problems)
        if in_point is not None and in_point < 0:
            problems.append(Problem("bad_in", f"{where}.in", f"in is {in_point} frames",
                                    f"Set {where}.in to 0 or more."))
        speed = clip.get("speed", 1.0)
        if isinstance(speed, bool) or not isinstance(speed, (int, float)) or speed == 0:
            problems.append(Problem("bad_speed", f"{where}.speed", f"speed {speed!r} is not a non-zero number",
                                    f"Set {where}.speed to a number such as 1.0 (negative plays in reverse)."))
        start = clip.get("start")
        if isinstance(start, int) and not isinstance(start, bool):
            if start < 0:
                problems.append(Problem("negative_start", f"{where}.start", f"start resolves to frame {start}",
                                        f"Set {where}.start to a position at frame 0 or later."))
            if start >= 0 and duration is not None and track in tracks and isinstance(clip.get("id"), str):
                placed.append({"id": clip["id"], "track": track, "start": start, "duration": duration,
                               "where": where})
                seq_end = max(seq_end, start + duration)

        problems += _check_animate(clip, fps, where, duration)
        from .mixes import check_mix
        from .sound import check_sound
        problems += check_sound(clip, fps, where, duration) + check_mix(clip, fps, where)
        from .remap import check_remap
        problems += check_remap(clip, fps, where, duration,
                                source_kind(clip["source"]) if isinstance(clip.get("source"), str) else None)
        if "effects" in clip:
            from .effects import check_effects
            problems += check_effects(clip["effects"], fps, where, duration)
        problems += _check_content(clip, where)
        problems += _check_focus(clip, where)
        if clip.get("streams", "both") not in ("both", "video", "audio"):
            problems.append(Problem("bad_streams", f"{where}.streams", f"streams {clip.get('streams')!r} is not "
                                    "both, video or audio",
                                    f"Set {where}.streams to 'both', 'video' (picture only) or 'audio' (sound only)."))
        elif track in tracks and clip.get("streams") in ("video", "audio") and tracks[track] != clip["streams"]:
            other = "an audio" if clip["streams"] == "audio" else "a video"
            problems.append(Problem("streams_track_mismatch", f"{where}.streams",
                                    f"streams '{clip['streams']}' on {tracks[track]} track '{track}'",
                                    f"Put '{clip.get('id')}' on {other} track, or set {where}.streams to 'both'."))

    for a, b, first, last in find_overlaps(placed):
        problems.append(Problem("overlap", f"{b['where']}.start",
                                f"clips '{a['id']}' and '{b['id']}' overlap on track '{a['track']}' "
                                f"at frames {first}-{last}",
                                f"Set the start of '{b['id']}' to 'after:{a['id']}' or move it to another track."))

    frames: dict[int, int] = {}
    for i, marker in enumerate(_listed(resolved, "markers")):
        if not isinstance(marker, dict):
            continue
        at = marker.get("at")
        if not isinstance(at, int) or isinstance(at, bool):
            continue
        where = f"markers[{i}]"
        if at < 0 or at > seq_end:
            problems.append(Problem("marker_outside", f"{where}.at",
                                    f"marker '{marker.get('label')}' at frame {at} is outside the sequence (0-{seq_end})",
                                    f"Set {where}.at to a frame between 0 and {seq_end}."))
        if at in frames:
            problems.append(Problem("duplicate_marker_frame", f"{where}.at",
                                    f"markers[{frames[at]}] is already at frame {at}; Kdenlive keeps one marker per frame",
                                    f"Move {where}.at to another frame or merge the two labels."))
        else:
            frames[at] = i
    return problems


def _content_problem(where: str, field: str, message: str) -> Problem:
    return Problem("bad_content", field, message,
                   f"Set {where}.content to {{'w': px, 'h': px, 'anchor': [0.5, 0.5]}}, for example from "
                   "text.content_box.")


def _check_focus(clip: dict, where: str) -> list[Problem]:
    if "focus" not in clip:
        return []
    f = clip["focus"]
    if not (isinstance(f, list) and len(f) == 2 and all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                       and 0 <= v <= 1 for v in f)):
        return [Problem("bad_value", f"{where}.focus", f"focus {f!r} is not [x, y] fractions from 0 to 1",
                        f"Set {where}.focus to [x, y] with x and y from 0 to 1 (0.5, 0.5 is the centre of the source).")]
    return []


def _check_content(clip: dict, where: str) -> list[Problem]:
    if "content" not in clip:
        return []
    c = clip["content"]
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)  # noqa: E731
    if not isinstance(c, dict) or set(c) - {"w", "h", "anchor"}:
        return [_content_problem(where, f"{where}.content", "content must be {w, h, anchor}")]
    if not (num(c.get("w")) and num(c.get("h")) and c["w"] > 0 and c["h"] > 0):
        return [_content_problem(where, f"{where}.content", "content w and h must be numbers above 0")]
    anchor = c.get("anchor", [0.5, 0.5])
    if not (isinstance(anchor, list) and len(anchor) == 2 and all(num(v) for v in anchor)):
        return [_content_problem(where, f"{where}.content.anchor", "anchor must be [x, y] fractions of the frame")]
    return []


def _check_animate(clip: dict, fps: float, where: str, duration: int | None) -> list[Problem]:
    if "animate" not in clip:
        return []
    animate = clip["animate"]
    if not isinstance(animate, list):
        return [Problem("bad_type", f"{where}.animate", "animate must be a list of tracks",
                        f"Set {where}.animate to a list such as [{{'property': 'opacity', 'from': 0, 'to': 1, "
                        "'duration': '0.5s'}].")]
    problems: list[Problem] = []
    seen: set[str] = set()
    for j, track in enumerate(animate):
        problems += check_track(track, fps, f"{where}.animate[{j}]", duration, TRANSFORM_PROPERTIES + ("volume", "speed"))
        prop = track.get("property") if isinstance(track, dict) else None
        if isinstance(prop, str):
            if prop in seen:
                problems.append(Problem("duplicate_property", f"{where}.animate[{j}].property",
                                        f"property '{prop}' is animated twice",
                                        f"Merge the '{prop}' tracks of {where}.animate into one keyframes list."))
            seen.add(prop)
    return problems


def validate(spec: Any, fps: float, context: dict | None = None,
             frame_size: tuple[int, int] | None = None, library: Any = None) -> list[Problem]:
    """Return every problem in ``spec`` for a project at ``fps``. An empty list means valid.

    ``frame_size`` is the project's (width, height); when given, a different
    ``spec.frame_size`` is a problem. Component mounts are expanded first; a problem in a
    produced clip names the mount, the component and the local clip id.
    """
    if not isinstance(spec, dict):
        return [Problem("bad_type", "spec", "the spec must be a JSON object",
                        "Pass a dict with version, tracks, clips and markers.")]
    from .components import expand, has_components
    from .spec import drop_partners
    spec = drop_partners(spec)
    if has_components(spec):
        expanded, problems = expand(spec, library, fps=fps, context=context, frame_size=frame_size)
        if problems:
            return problems
        return [_name_mount(p, expanded) for p in validate(expanded, fps, context, frame_size)]
    problems = _check_structure(spec, fps, frame_size)
    resolved, resolve_problems = resolve_positions(spec, fps, context)
    problems += resolve_problems
    problems += _check_semantics(resolved, fps)
    if not problems:
        problems += source_length_problems(spec, fps, context, frame_size)
    return problems


def source_length_problems(spec: dict, fps: float, context: dict | None = None,
                           frame_size: tuple[int, int] | None = None, lengths: Any = None) -> list[Problem]:
    """Clips that run past the end of their source file: ``in`` plus the played length, a remap or
    speed lane, or a mix's tail handle. ``lengths`` gives a source's frames (dict or callable),
    default ``sources.source_length`` (files that exist, read once); unknown lengths are skipped."""
    from .mixes import mix_problems
    from .remap import remap_problems, remap_state
    from .spec import SpecError, normalize
    if lengths is None:
        from ..sources import source_length
        given = (context or {}).get("source_lengths") or {}  # as the plan checks read them

        def lengths(source: str) -> int | None:
            if isinstance(given, dict) and given.get(source) is not None:
                return int(given[source])
            return source_length(source, fps)
    lookup = lengths.get if isinstance(lengths, dict) else lengths
    try:
        doc = normalize(spec, fps, context, frame_size)
    except (SpecError, ValueError):
        return []
    problems = []
    for c in doc["clips"]:
        if not c.get("managed", True) or remap_state(c) or "source" not in c:
            continue
        speed = float(c.get("speed", 1.0))
        if speed <= 0:
            continue
        length = lookup(c["source"])
        need = int(c.get("in", 0)) + math.ceil(c["duration"] * speed - 1e-9)
        if length is not None and need > length:
            w = f"clip '{c['id']}'"
            room = max(0, int((length - int(c.get("in", 0))) / speed))
            or_in = ", or lower its in" if int(c.get("in", 0)) > 0 else ""  # at in 0 there is nothing to lower
            problems.append(Problem("in_past_source", w, f"the clip plays source frames {c.get('in', 0)} to "
                                    f"{need - 1}, and '{c['source']}' has {length} frames (last {length - 1})",
                                    f"Shorten {w} to at most {room} frames{or_in}."))
    if any(remap_state(c) for c in doc["clips"]):
        problems += [p for p in remap_problems(doc, fps, lookup) if p.code == "remap_past_source"]
    if any(c.get("mix") for c in doc["clips"]):
        without = {(p.code, p.where, p.message) for p in mix_problems(doc, None)}
        found = mix_problems(doc, lookup)
        if any((p.code, p.where, p.message) not in without for p in found):
            problems += found  # all of them: validate stops here, so the plan check would not add the rest
    return problems


def format_problems(problems: list[Problem]) -> str:
    """Return one text block per problem, each ending in a line that starts with ``Fix:``."""
    blocks = [f"[{p.code}] {p.where}: {p.message}\nFix: {p.fix}" for p in problems]
    return "\n\n".join(blocks)


def _name_mount(problem: Problem, expanded: dict) -> Problem:
    """Say 'mount m (component c, clip x)' instead of the produced id in a problem."""
    import re
    where, message, fix = problem.where, problem.message, problem.fix
    for c in expanded.get("clips", []):
        note = c.get("from") if isinstance(c, dict) else None
        if not isinstance(note, dict):
            continue
        name = f"mount '{note['mount']}' (component '{note['component']}', clip '{note['clip']}')"
        gid = re.escape(c["id"])
        where = re.sub(rf"clips\[\d+\] \(id '{gid}'\)|clip '{gid}'", name, where)
        message = re.sub(rf"'{gid}'", f"'{c['id']}' in {name}", message)
    return Problem(problem.code, where, message, fix)
