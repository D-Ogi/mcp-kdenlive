"""Review an edit in one call: validate, the plan of changes (dry run), frames at the key moments,
preflight and the phone sheet, for the spec and for every variant.

``review(spec, fps, out_dir, variants={"tall": (1080, 1920)})`` returns one ``Review``: one list of
problems (each with a fix line; ``errors`` stop the film, the rest are warnings), the sheets per
version, the key frames with the reason for each, and the plan's summary.

- Validate first. A version that does not validate gets only its validation problems: no melt run,
  no plan, no preflight. The other versions are still reviewed.
- The plan is a dry run: nothing is changed, not even on a live backend. The spec is planned against
  ``backend`` when one is given (the open Kdenlive project), else against an empty ``MemoryBackend``.
  A variant is always planned against an empty ``MemoryBackend``: its frame size is not the project's.
- Key frames: each video clip's first and last frame, both sides of each cut, the frame where each
  entrance lands (``landing_frames``) and the frame of each clip's fastest move. At most
  ``max_frames``, the most telling first (fastest moves, landings, cuts, then starts and ends).
- A variant is a target frame size (``reframe`` makes it; its notes are warnings) or a spec of its own.
- Problems are named by version (``tall: clip 'title' ...``) when there is more than one version, and
  a problem two steps report (validate and the dry run, say) is listed once.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import DEFAULT_FRAME_SIZE, Problem

MAIN = "main"
MIN_MOVE_PX = 1.0  # a per-frame change below this is not a move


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
    the fastest move of each clip; at most ``max_frames``, the most telling kept first."""
    from ..edit import normalize
    from ..preview.render import landing_frames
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
    for f in landing_frames(spec, fps, context, frame_size):
        add(1, f, "lands")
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
        parts.append(f"{v.name} ({size}): " + (f"{v.operations} operation(s), {len(v.frames)} key frames"
                                               if v.valid else "not valid"))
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
