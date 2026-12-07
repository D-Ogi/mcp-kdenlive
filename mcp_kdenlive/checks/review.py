"""Review an edit in one call: validate, the plan of changes (dry run), frames at the key moments,
preflight and the phone sheet, for the spec and for every variant.

``review(spec, fps, out_dir, variants={"tall": (1080, 1920)})`` returns one ``Review``: one list of
problems (each with a fix line; ``errors`` stop the film, the rest are warnings), the sheets per
version, the key frames with the reason for each, and the plan's summary.

- The arguments first: a spec that is not an object, ``variants`` that is not an object, a variant that
  is neither [width, height] nor a spec, a variant named ``main`` (the name of the spec itself), and
  ``scale``, ``max_frames``, ``beats`` or ``subtitles`` of a wrong type are errors, and nothing else is run.
- Validate first. A version that does not validate gets only its validation problems: no melt run,
  no plan, no preflight. The other versions are still reviewed.
- The plan is a dry run: nothing is changed, not even on a live backend. The spec is planned against
  ``backend`` when one is given (the open Kdenlive project), else against an empty ``MemoryBackend``.
  A variant is always planned against an empty ``MemoryBackend``: its frame size is not the project's.
- Key frames: each video clip's first and last frame, both sides of each cut, the frame where each
  entrance lands (``lands title``), the frame of each clip's fastest move, and, when they are fast,
  the frame of its fastest turn (at least 45 degrees a second) and the middle of its fastest fade (the
  opacity of ``animate`` changing by at least 1.0 a second, a whole fade in 1 s or less). At most
  ``max_frames``, the most telling first (moves, turns and fades, landings, cuts, then starts and ends).
- A variant is a target frame size (``reframe`` makes it; its notes are warnings) or a spec of its own.
- Problems are named by version (``tall: clip 'title' ...``) when there is more than one version, and
  a problem two steps report (validate and the dry run, say) is listed once.
"""

from __future__ import annotations

import math
import numbers
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import DEFAULT_FRAME_SIZE, Problem

MAIN = "main"
ARGUMENTS_WRONG = "everything: the arguments of review are wrong"
MIN_MOVE_PX = 1.0  # a per-frame change below this is not a move
FAST_TURN_DEG_S = 45.0  # a turn is a key frame when it reaches this many degrees per second
FAST_FADE_S = 1.0  # a fade is a key frame when its opacity changes by this much per second (whole fade in 1 s)


def _fastest_turn(samples: list, fps: float) -> int | None:
    """Frame of the fastest change of rotation, when it reaches ``FAST_TURN_DEG_S``."""
    best, at = 0.0, None
    for a, b in zip(samples, samples[1:]):
        if abs(b.rotation - a.rotation) > best:
            best, at = abs(b.rotation - a.rotation), b.frame
    return at if best * fps >= FAST_TURN_DEG_S else None


def _fastest_fade(samples: list, fps: float) -> int | None:
    """The middle frame of the fade (a run of frames where the opacity keeps rising or keeps falling)
    that holds the fastest change of opacity, when that change reaches ``FAST_FADE_S``."""
    steps = [b.opacity - a.opacity for a, b in zip(samples, samples[1:])]
    if not steps:
        return None
    i = max(range(len(steps)), key=lambda k: abs(steps[k]))
    if abs(steps[i]) * fps < FAST_FADE_S:
        return None
    sign = 1 if steps[i] > 0 else -1
    first = last = i
    while first > 0 and steps[first - 1] * sign > 0:
        first -= 1
    while last + 1 < len(steps) and steps[last + 1] * sign > 0:
        last += 1
    # step k goes from samples[k] to samples[k + 1]: the fade runs from samples[first] to samples[last + 1]
    return samples[(first + last + 2) // 2].frame


@dataclass
class Version:
    """What the review found for one version (the spec, or one variant)."""

    name: str
    spec: dict
    valid: bool = False
    plan: str = ""
    operations: int = 0
    frames: dict[int, list[str]] = field(default_factory=dict)
    """Key frame: why it is one ("start a", "cut V1", "lands title", "fastest move dot")."""
    sheets: dict[str, str] = field(default_factory=dict)
    """``video``, ``contact``, ``cuts``, ``beats``: paths of the preview and its sheets."""
    skipped: list[str] = field(default_factory=list)


@dataclass
class Review:
    errors: list[Problem]
    warnings: list[Problem]
    versions: dict[str, Version]
    phone: str | None = None
    """The phone sheet (one PNG per version, the paths in ``Version.sheets["phone"]``)."""
    summary: str = ""

    @property
    def ready(self) -> bool:
        return not self.errors

    @property
    def problems(self) -> list[Problem]:
        """Errors first, then warnings."""
        return self.errors + self.warnings


# -- key frames ------------------------------------------------------------------------------------

def key_frames(spec: dict, fps: float, context: dict | None = None, frame_size: tuple[int, int] | None = None,
               max_frames: int = 16) -> dict[int, list[str]]:
    """Frame: reasons. Starts and last frames of video clips, both sides of each cut, landings and
    the fastest move, the fastest turn and the middle of the fastest fade of each clip (a turn and a
    fade only when fast: ``FAST_TURN_DEG_S``, ``FAST_FADE_S``); at most ``max_frames``, the most
    telling kept first."""
    from ..edit import normalize
    from .motion import _samples
    doc = normalize(spec, fps, context, frame_size)
    size = tuple(doc["frame_size"])
    kinds = {t["id"]: t.get("kind", "video") for t in doc["tracks"]}
    video = [c for c in doc["clips"] if kinds.get(c["track"]) != "audio"]
    end = max((c["start"] + c["duration"] for c in doc["clips"]), default=1)
    ranked: list[tuple[int, int, str]] = []  # (rank, frame, reason); rank 0 is kept first

    def add(rank: int, frame: int, reason: str) -> None:
        ranked.append((rank, min(max(int(frame), 0), end - 1), reason))

    for c in video:
        samples = _samples(c, fps, size)
        best, at = 0.0, None
        for a, b in zip(samples, samples[1:]):
            move = (math.hypot((b.x + b.w / 2) - (a.x + a.w / 2), (b.y + b.h / 2) - (a.y + a.h / 2))
                    + abs(b.w - a.w) + abs(b.h - a.h))
            if move > best:
                best, at = move, b.frame
        if at is not None and best >= MIN_MOVE_PX:
            add(0, at, f"fastest move {c['id']}")
        turn = _fastest_turn(samples, fps)
        if turn is not None:
            add(0, turn, f"fastest turn {c['id']}")
        fade = _fastest_fade(samples, fps)
        if fade is not None:
            add(0, fade, f"fade {c['id']}")
    for c in doc["clips"]:  # the rule of preview.render.landing_frames, with the clip named
        for t in c.get("animate") or []:
            keys = t.get("keyframes") or []
            if len(keys) >= 2 and t.get("property") not in ("volume", "speed"):
                add(1, c["start"] + min(int(keys[1]["at"]), c["duration"] - 1), f"lands {c['id']}")
    by_track: dict[str, list[dict]] = {}
    for c in video:
        by_track.setdefault(c["track"], []).append(c)
    for track, clips in by_track.items():
        clips.sort(key=lambda c: c["start"])
        for a, b in zip(clips, clips[1:]):
            if a["start"] + a["duration"] >= b["start"]:
                add(2, b["start"] - 1, f"before the cut on {track}")
                add(2, b["start"], f"cut on {track}")
    for c in video:
        add(3, c["start"], f"start {c['id']}")
        add(3, c["start"] + c["duration"] - 1, f"last frame {c['id']}")
    reasons: dict[int, list[str]] = {}
    for rank, frame, reason in sorted(ranked, key=lambda r: (r[0], r[1])):
        if frame not in reasons and len(reasons) >= max_frames:
            continue
        reasons.setdefault(frame, [])
        if reason not in reasons[frame]:
            reasons[frame].append(reason)
    return dict(sorted(reasons.items()))


# -- the review ------------------------------------------------------------------------------------

def _named(p: Problem, name: str, many: bool) -> Problem:
    return Problem(p.code, f"{name}: {p.where}" if many else p.where, p.message, p.fix)


def _whole(n: Any) -> bool:
    return isinstance(n, numbers.Integral) and not isinstance(n, bool)  # numpy integers count too


def _number(n: Any) -> bool:
    return isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n)


def _check_arguments(spec: Any, fps: float, variants: Any, subtitles: Any, beats: Any, scale: Any,
                     max_frames: Any) -> list[Problem]:
    """Problems with the arguments of ``review`` itself; when there are any, nothing else is run."""
    problems: list[Problem] = []
    if not isinstance(spec, dict):
        from ..edit import validate
        problems += validate(spec, fps)
    if variants is not None and not isinstance(variants, dict):
        problems.append(Problem("bad_type", "variants", f"variants {type(variants).__name__} is not an object",
                                "Pass variants as an object: a name to [width, height] or to a spec, such as "
                                "{'tall': [1080, 1920]}."))
    for name, v in (variants if isinstance(variants, dict) else {}).items():
        where = f"variants.{name}"
        if name == MAIN:
            problems.append(Problem("reserved_name", where, "'main' is the name of the spec itself",
                                    "Rename the variant 'main', for example to 'wide' or 'tall'."))
        elif not isinstance(name, str) or not name:
            problems.append(Problem("bad_type", "variants", f"variant name {name!r} is not a name",
                                    "Name each variant with a word such as 'tall'."))
        if isinstance(v, dict):
            continue
        if not (isinstance(v, (list, tuple)) and len(v) == 2 and all(_whole(n) and n > 0 for n in v)):
            problems.append(Problem("bad_type", where, f"{v!r} is not a frame size or a spec",
                                    f"Set {where} to [width, height] in pixels, such as [1080, 1920], or to a spec."))
    if not (_number(scale) and scale > 0):
        problems.append(Problem("bad_type", "scale", f"scale {scale!r} is not a positive number",
                                "Set scale to a part of the frame size, such as 0.5."))
    if not (_whole(max_frames) and max_frames >= 1):
        problems.append(Problem("bad_type", "max_frames", f"max_frames {max_frames!r} is not a whole number from 1",
                                "Set max_frames to the most key frames to render, such as 16."))
    if beats is not None and not (isinstance(beats, (list, tuple)) and all(_whole(b) and b >= 0 for b in beats)):
        problems.append(Problem("bad_type", "beats", f"beats {beats!r} is not a list of frames",
                                "Set beats to a list of frame numbers, such as [0, 12, 24], or leave it out."))
    if subtitles is not None and not (isinstance(subtitles, (list, tuple))
                                      and all(isinstance(s, (str, Path)) for s in subtitles)):
        problems.append(Problem("bad_type", "subtitles", f"subtitles {subtitles!r} is not a list of files",
                                "Set subtitles to a list of subtitle file paths, such as ['captions.srt'], "
                                "or leave it out."))
    return problems


def review(spec: dict, fps: float, out_dir: str | Path, context: dict | None = None,
           variants: dict[str, Any] | None = None, backend: Any = None, subtitles: list[str] | None = None,
           beats: list[int] | None = None, scale: float = 0.5, max_frames: int = 16, phone: bool = True,
           melt: Any = None) -> Review:
    """Review ``spec`` and its ``variants`` (name: target frame size, or name: spec); see the module
    docstring. Writes the sheets under ``out_dir/<version>/``; never changes ``backend``'s timeline."""
    from ..edit import MemoryBackend, apply_edit, validate
    from ..preview import PreviewError, spec_sheet
    from ..variants import reframe
    from .phone import phone_sheet
    from .preflight import preflight
    wrong = _check_arguments(spec, fps, variants, subtitles, beats, scale, max_frames)
    if wrong:
        main = Version(MAIN, spec if isinstance(spec, dict) else {}, skipped=[ARGUMENTS_WRONG])
        r = Review(wrong, [], {MAIN: main})
        r.summary = _summary(r)
        return r
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    errors: list[Problem] = []
    warnings: list[Problem] = []
    many = bool(variants)
    versions: dict[str, Version] = {MAIN: Version(MAIN, spec)}
    for name, v in (variants or {}).items():
        if isinstance(v, dict):
            versions[name] = Version(name, v)
            continue
        made = reframe(spec, tuple(v), fps=fps, out_dir=root / name / "reframe", context=context,
                       subtitles=subtitles)
        if not made.ok:  # the spec itself does not validate: its own entry says why
            versions[name] = Version(name, spec, skipped=["reframe: the spec does not validate"])
            continue
        versions[name] = Version(name, made.spec)
        warnings += [_named(p, name, many) for p in made.notes]
    for name, ver in versions.items():
        if ver.skipped:
            continue
        size = tuple(ver.spec["frame_size"]) if ver.spec.get("frame_size") else None
        problems = validate(ver.spec, fps, context, size)
        if problems:
            errors += [_named(p, name, many) for p in problems]
            ver.skipped.append("plan, frames and preflight: the version does not validate")
            continue
        ver.valid = True
        target = backend if (backend is not None and name == MAIN) else MemoryBackend(fps=fps, frame_size=size or DEFAULT_FRAME_SIZE)
        plan = apply_edit(target, ver.spec, fps, context, label="review", dry_run=True)
        ver.plan, ver.operations = plan.summary, len(plan.operations)
        (errors if not plan.ok else warnings).extend(_named(p, name, many) for p in plan.problems)
        warnings += [_named(p, name, many) for p in plan.notes]
        try:
            ver.frames = key_frames(ver.spec, fps, context, size, max_frames)
            sheet = spec_sheet(ver.spec, root / name, fps, context, size, scale, beats=beats, subtitles=subtitles,
                               melt=melt, frames=sorted(ver.frames))
            ver.sheets.update({k: v for k, v in (("video", sheet.video), ("contact", sheet.contact),
                                                  ("cuts", sheet.cuts), ("beats", sheet.beats)) if v})
            warnings += [_named(p, name, many) for p in sheet.problems]
        except PreviewError as exc:
            errors += [_named(p, name, many) for p in exc.problems]
        pf = preflight(ver.spec, fps, context, backend=backend if name == MAIN else None,
                       out_dir=root / name / "preflight", melt=melt)
        errors += [_named(p, name, many) for p in pf.errors]
        warnings += [_named(p, name, many) for p in pf.warnings]
        ver.skipped += pf.skipped
    sheet_path = None
    valid = {n: v.spec for n, v in versions.items() if v.valid}
    if phone and valid:
        ps = phone_sheet(valid, fps, root / "phone", context, melt=melt)
        for n, path in ps.paths.items():
            versions[n].sheets["phone"] = path
        sheet_path = next(iter(ps.paths.values()), None)
        warnings += ps.problems  # their ``where`` already names the version
    errors, warnings = _once(errors), _once(warnings)
    warnings = [w for w in warnings if (w.code, w.where, w.message) not in {(e.code, e.where, e.message) for e in errors}]
    r = Review(errors, warnings, versions, sheet_path)
    r.summary = _summary(r)
    return r


def _once(problems: list[Problem]) -> list[Problem]:
    seen, out = set(), []
    for p in problems:
        key = (p.code, p.where, p.message)
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def _summary(r: Review) -> str:
    parts = []
    for v in r.versions.values():
        size = "x".join(str(n) for n in v.spec.get("frame_size") or []) or "project size"
        state = "not reviewed" if ARGUMENTS_WRONG in v.skipped else "not valid"
        parts.append(f"{v.name} ({size}): " + (f"{v.operations} operation(s), {len(v.frames)} key frames"
                                               if v.valid else state))
    head = "ready" if r.ready else f"not ready: {len(r.errors)} error(s)"
    return f"{head}, {len(r.warnings)} warning(s); " + "; ".join(parts)


def review_text(r: Review) -> str:
    """The review as text: the summary, the sheets per version, the key frames, then every problem with
    its fix line (errors first). The last line is the summary again."""
    from ..edit import format_problems
    lines = [r.summary]
    for v in r.versions.values():
        lines.append(f"{v.name}: {v.plan}" if v.plan else f"{v.name}: no plan")
        lines += [f"  {k}: {p}" for k, p in v.sheets.items()]
        if v.frames:
            lines.append("  key frames: " + ", ".join(f"{f} ({'; '.join(why)})" for f, why in v.frames.items()))
        lines += [f"  not checked: {s}" for s in v.skipped]
    if r.errors:
        lines += ["", "Errors:", format_problems(r.errors)]
    if r.warnings:
        lines += ["", "Warnings:", format_problems(r.warnings)]
    lines += ["", r.summary]
    return "\n".join(lines)


__all__ = ["MAIN", "Review", "Version", "key_frames", "review", "review_text"]
