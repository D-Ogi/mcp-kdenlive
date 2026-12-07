"""One call before handing a film over: every check the toolset has, sorted into errors and warnings.

``preflight(spec, fps, context)`` runs, in order:

1. ``apply_edit(..., dry_run=True)`` on ``backend`` (default: an empty ``MemoryBackend``), which
   validates the spec and plans it. When the spec has problems, preflight stops here: every later
   check normalizes the spec again and would repeat them. The dry run reads the length of every
   source file that exists (a map, an in point or a mix past its end is an error); files it cannot
   read are listed in ``skipped``.
2. Text, for each title clip (a ``.kdenlivetitle`` source; kinetic ``piece``/``part`` titles are
   left to their full title):
   - font and glyphs (``text.check_text``);
   - the drawn text box stays in the frame (error) and inside title-safe, 10 % of the frame
     on each side (warning), at every frame, moved with the clip's ``animate``;
   - the text box does not meet the ``content`` box of a clip on a track below it while both
     show (warning ``text_over_content``, naming both clips);
   - the hold time (``text.check_holds``);
   - contrast with the picture under the text: the preview frame in the middle of the title's
     fully visible stretch, rendered with melt without the title and without the tracks above
     it. The text colour is compared (WCAG ratio) with the 95th percentile of the background's
     luminance for light text, the 5th for dark text, so a busy background is not averaged
     away. Needed: 4.5, or 3 for text at least 4.5 % of the frame height. An outline of at least
     2 px whose colour has a ratio of 4.5 or more with the text colour counts as readable on any
     picture, so the check passes then.
3. Captions passed as ``captions`` (an .srt/.vtt path or ``Caption`` list): ``check_captions``.
4. The spec's ``"assertions"`` (motion assertions, ``checks.motion``).
5. Sound: the mix peak (part of the dry run; source peaks from ``context["source_peaks"]``, the
   backend, or measured with ffmpeg); with a render, its loudness against ``target_lufs``.
6. With ``render_path``: frame count and frame rate, black where the spec has picture and picture
   where it has a gap (``check_against_spec``), frozen stretches longer than ``max_frozen``
   seconds outside still images and titles. When the connected Kdenlive has a render job writing
   ``render_path`` (the ``render`` tool), preflight waits for it first (``render_wait`` seconds); a
   failed, aborted or unfinished job is an error and the file is not checked.

Severity (``Problem`` itself has none): errors are the dry run's problems, failed assertions, a
missing font or glyph, text outside the frame, a wrong frame count or rate, and black or picture
where the spec says otherwise. Everything else is a warning: dry-run notes (mix clipping, ...),
title-safe, hold, contrast, captions, loudness, frozen stretches. ``ready`` means no errors.
"""

from __future__ import annotations

import copy
import html
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import DEFAULT_FRAME_SIZE, Problem, SpecError, normalize

ERROR_CODES = {"font_missing", "glyph_missing", "text_outside_frame", "wrong_frames", "wrong_fps", "wrong_width",
               "wrong_height", "unexpected_black", "gap_not_black", "no_file", "unreadable", "render_failed",
               "render_aborted", "render_timeout", "render_not_done"}
TITLE_SAFE = 0.1
"""Title-safe margin: a fraction of the frame on each side (the inner 80 %)."""
SILENT_LUFS = -60.0
LARGE_TEXT = 0.045
"""Text at least this fraction of the frame height needs contrast 3 instead of 4.5."""


@dataclass
class PreflightResult:
    """``errors`` and ``warnings`` (each a ``Problem`` with a fix line), the checks that did not run
    and why (``skipped``), and ``summary``: "ready" or "not ready: N errors" plus what was skipped."""

    errors: list[Problem]
    warnings: list[Problem]
    skipped: list[str]
    summary: str
    preview_frames: dict[str, str] = field(default_factory=dict)
    """Title id: the background frame its contrast was measured on."""

    @property
    def ready(self) -> bool:
        return not self.errors


# -- titles ---------------------------------------------------------------------------------------

@dataclass
class TitleLook:
    """What a ``.kdenlivetitle`` draws: its text, the box around it (title pixels), font and colours."""

    text: str
    box: tuple[float, float, float, float]  # left, top, width, height
    family: str
    size: float
    weight: int
    colour: tuple[int, int, int]
    outline: float
    outline_colour: tuple[int, int, int]
    frame_size: tuple[int, int]


def _rgb(value: str | None, default=(255, 255, 255)) -> tuple[int, int, int]:
    try:
        parts = [int(float(v)) for v in str(value).split(",")]
        return (parts[0], parts[1], parts[2])
    except (ValueError, IndexError):
        return default


def title_look(path: str | Path) -> TitleLook | None:
    """The drawn text of a title file: the union of its text items' boxes, measured with the font.

    An item's box starts at its ``position``; with a ``box-width`` the text is centred (alignment
    4) or right-aligned (2) in it, as Kdenlive draws it. None when the title has no text item or
    the file cannot be read; a missing font gives a box of the item's position and box-width."""
    from ..text import measure
    try:
        root = ET.parse(str(path)).getroot()
    except (OSError, ET.ParseError):
        return None
    size = (int(root.get("width", DEFAULT_FRAME_SIZE[0])), int(root.get("height", DEFAULT_FRAME_SIZE[1])))
    boxes, first, words = [], None, []
    for item in root.iter("item"):
        content = item.find("content")
        if item.get("type") != "QGraphicsTextItem" or content is None or not (content.text or "").strip():
            continue
        text = html.unescape(content.text)
        pos = item.find("position")
        x, y = (float(pos.get("x", 0)), float(pos.get("y", 0))) if pos is not None else (0.0, 0.0)
        family = content.get("font", "Arial")
        px = float(content.get("font-pixel-size", 0) or 0) or float(content.get("font-size", 32)) * 96 / 72
        weight = int(content.get("font-weight", 400))
        m = measure(text, family, px, weight, float(content.get("letter-spacing", 0) or 0))
        box_w = float(content.get("box-width", 0) or 0)
        width = m.width if not m.problems else (box_w or px * len(text) * 0.5)
        height = m.height if not m.problems else px * 1.2 * (text.count("\n") + 1)
        align = int(content.get("alignment", 1) or 1)
        left = x
        if box_w > width:
            left = x + (box_w - width) / 2 if align & 4 else x + box_w - width if align & 2 else x
        boxes.append((left, y, left + width, y + height))
        words.append(text)
        if first is None:
            first = (family, px, weight, _rgb(content.get("font-color")), float(content.get("font-outline", 0) or 0),
                     _rgb(content.get("font-outline-color"), (0, 0, 0)))
    if not boxes:
        return None
    l, t = min(b[0] for b in boxes), min(b[1] for b in boxes)
    r, b = max(b[2] for b in boxes), max(b[3] for b in boxes)
    family, px, weight, colour, outline, oc = first
    return TitleLook(" ".join(words), (l, t, r - l, b - t), family, px, weight, colour, outline, oc, size)


def _luminance(rgb) -> Any:
    """WCAG relative luminance of sRGB values 0..255 (a tuple or a numpy array ... x 3)."""
    import numpy as np
    c = np.asarray(rgb, dtype=float) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return lin[..., 0] * 0.2126 + lin[..., 1] * 0.7152 + lin[..., 2] * 0.0722


def contrast_ratio(l1: float, l2: float) -> float:
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def _titles(doc: dict) -> list[tuple[dict, TitleLook]]:
    out = []
    for c in doc["clips"]:
        src = str(c["source"])
        if not src.lower().endswith(".kdenlivetitle"):
            continue
        try:
            role = ET.parse(src).getroot().get("kinetic", "")
        except (OSError, ET.ParseError):
            continue
        if role in ("piece", "part"):
            continue
        look = title_look(src)
        if look is not None:
            out.append((c, look))
    return out


def _content(look: TitleLook, frame_size: tuple[int, int]) -> dict:
    """The title's text box as a clip ``content`` field (sizes in frame pixels)."""
    sx, sy = frame_size[0] / look.frame_size[0], frame_size[1] / look.frame_size[1]
    l, t, w, h = look.box
    return {"w": w * sx, "h": h * sy, "anchor": [(l + w / 2) / look.frame_size[0], (t + h / 2) / look.frame_size[1]]}


def _frame_checks(spec: dict, doc: dict, titles, fps: float, context: dict | None) -> list[Problem]:
    """``text_outside_frame`` / ``text_outside_title_safe`` from staysInFrame on each title's text box."""
    from .motion import check_motion
    work = copy.deepcopy(spec)
    by_id = {c.get("id"): c for c in work.get("clips", [])}
    size = tuple(doc["frame_size"])
    out = []
    for c, look in titles:
        if c["id"] not in by_id:  # a clip from a component mount: its own box, if any, is checked there
            continue
        if "content" not in c:
            by_id[c["id"]]["content"] = _content(look, size)
        for margin, code, word in ((0.0, "text_outside_frame", "the frame"),
                                   (TITLE_SAFE, "text_outside_title_safe", "title-safe")):
            found = check_motion(work, [{"kind": "staysInFrame", "clip": c["id"], "margin": margin}], fps,
                                 size, context)
            if found:
                p = found[0]
                out.append(Problem(code, f"clip '{c['id']}'", f"the text '{look.text[:40]}' leaves {word}: "
                                   + p.message, p.fix))
                break  # outside the frame is also outside title-safe
    return out


def _overlap_checks(doc: dict, titles, fps: float) -> list[Problem]:
    """``text_over_content``: a title's text box meets the ``content`` box of a clip on a track below it
    (a vector scene, a picture in picture, another title) on frames where both show. Boxes move with
    the clips' animation (``motion._samples``)."""
    from .motion import _corners_box, _samples
    size = tuple(doc["frame_size"])
    order = {t["id"]: i for i, t in enumerate(doc.get("tracks", []))}  # bottom first
    looks = {c["id"]: look for c, look in titles}
    boxed = []
    for c in doc["clips"]:
        if "content" in c or c["id"] in looks:
            boxed.append(c if "content" in c else dict(c, content=_content(looks[c["id"]], size)))
    out = []
    for t in (c for c in boxed if c["id"] in looks):
        mine = {s.frame: s for s in _samples(t, fps, size) if s.opacity > 0}
        for o in boxed:
            if o["id"] == t["id"] or order.get(o["track"], 0) >= order.get(t["track"], 0):
                continue
            if o["start"] >= t["start"] + t["duration"] or t["start"] >= o["start"] + o["duration"]:
                continue
            hits = []
            for s in _samples(o, fps, size):
                m = mine.get(s.frame)
                if m is None or s.opacity <= 0:
                    continue
                a, b = _corners_box(m), _corners_box(s)
                if min(a[2], b[2]) - max(a[0], b[0]) > 0.5 and min(a[3], b[3]) - max(a[1], b[1]) > 0.5:
                    hits.append(s.frame)
            if hits:
                out.append(Problem("text_over_content", f"clip '{t['id']}'",
                                   f"the text '{looks[t['id']].text[:40]}' covers the content box of clip "
                                   f"'{o['id']}' (track {o['track']}, below it) on frames {hits[0]}-{hits[-1]}",
                                   f"Move the text of '{t['id']}' or the content of '{o['id']}' so the two boxes do "
                                   "not meet, or end one before the other starts."))
    return out


def _held_middle(c: dict, fps: float) -> int:
    from ..edit.animate import _value_at, track_keys
    track = next((t for t in c.get("animate") or [] if t.get("property") == "opacity"), None)
    full = list(range(c["duration"]))
    if track is not None:
        keys = track_keys(track, fps)
        full = [f for f in full if _value_at(keys, f, fps) >= 0.999] or full
    return c["start"] + full[len(full) // 2]


def _contrast(spec: dict, doc: dict, titles, fps: float, context: dict | None, out_dir: Path,
              melt: Any) -> tuple[list[Problem], list[str], dict[str, str]]:
    """Contrast problems, skip notes and the background frames, one melt run per title track."""
    import numpy as np
    from PIL import Image

    from ..preview import render_frames
    order = [t["id"] for t in doc["tracks"]]
    title_ids = {c["id"] for c, _ in titles}
    problems, skipped, frames_used = [], [], {}
    groups: dict[int, list] = {}
    for c, look in titles:
        groups.setdefault(order.index(c["track"]), []).append((c, look))
    size = tuple(doc["frame_size"])
    for level, members in sorted(groups.items()):
        below = {t for t in order[:level]}
        bg = {k: v for k, v in doc.items() if k not in ("clips",)}
        bg["clips"] = [c for c in doc["clips"] if c["track"] in below and c["id"] not in title_ids]
        bg.pop("components", None)
        bg.pop("mounts", None)
        need = {c["id"]: _held_middle(c, fps) for c, _ in members}
        try:
            got = render_frames(bg, sorted(set(need.values())), out_dir / f"under_{level}", fps, None, size,
                                scale=0.5, melt=melt)
        except Exception as exc:  # noqa: BLE001 - melt missing or failing: the rest of preflight still runs
            skipped.append(f"contrast of {', '.join(need)}: the preview frame did not render ({exc})")
            continue
        cards = set(got.preview.cards)
        for c, look in members:
            f = need[c["id"]]
            under = [x["id"] for x in bg["clips"] if x["start"] <= f < x["start"] + x["duration"]]
            if any(u in cards for u in under):
                skipped.append(f"contrast of '{c['id']}': a clip under it has no source file (shown as a card)")
                continue
            if f not in got.paths:
                skipped.append(f"contrast of '{c['id']}': frame {f} is outside the preview")
                continue
            frames_used[c["id"]] = got.paths[f]
            ratio_outline = contrast_ratio(_luminance(look.colour), _luminance(look.outline_colour))
            if look.outline * size[1] / look.frame_size[1] >= 2 and ratio_outline >= 4.5:
                continue
            img = np.asarray(Image.open(got.paths[f]).convert("RGB"))
            sx, sy = img.shape[1] / look.frame_size[0], img.shape[0] / look.frame_size[1]
            l, t, w, h = look.box
            x0, y0 = max(0, int(l * sx)), max(0, int(t * sy))
            x1, y1 = min(img.shape[1], int(math.ceil((l + w) * sx))), min(img.shape[0], int(math.ceil((t + h) * sy)))
            if x1 <= x0 or y1 <= y0:
                continue  # outside the frame: reported by the frame check
            lum = _luminance(img[y0:y1, x0:x1])
            text_l = float(_luminance(look.colour))
            light = text_l > float(np.median(lum))
            bad = float(np.percentile(lum, 95 if light else 5))
            ratio = contrast_ratio(text_l, bad)
            need_ratio = 3.0 if look.size / look.frame_size[1] >= LARGE_TEXT else 4.5
            if ratio < need_ratio:
                problems.append(Problem(
                    "low_contrast", f"clip '{c['id']}'",
                    f"the text '{look.text[:40]}' has contrast {ratio:.1f}:1 with the picture under it at frame {f} "
                    f"(needed {need_ratio:g}:1; background: {frames_used[c['id']]})",
                    f"Give '{c['id']}' a {'dark' if light else 'light'} outline of 2 px or more, a shadow or a "
                    f"box behind the text, or move it where the picture is {'darker' if light else 'lighter'}."))
    return problems, skipped, frames_used


# -- render ---------------------------------------------------------------------------------------

def _frozen(path: Path, doc: dict, fps: float, max_frozen: float, found: dict) -> list[Problem]:
    """Frozen stretches longer than ``max_frozen`` s that no still picture explains (any clip that
    is not a video file: images, titles, colour clips, vector files)."""
    from ..edit.validate import VIDEO_EXTENSIONS
    still = set()
    for c in doc["clips"]:
        if Path(str(c["source"])).suffix.lower() not in VIDEO_EXTENSIONS or float(c.get("speed", 1)) == 0:
            still.update(range(c["start"], c["start"] + c["duration"]))
    out = []
    for a, b in found.get("frozen", []):
        moving = [f for f in range(a, b + 1) if f not in still]
        if len(moving) > max_frozen * fps:
            out.append(Problem("frozen_run", "render", f"the picture does not change for {b - a + 1} frames "
                               f"({a}-{b}, {(b - a + 1) / fps:.2f} s)",
                               f"Check the clip at frames {a}-{b}: a held frame, a speed of 0 or an offline "
                               "source; ignore this if the shot is meant to be still."))
    return out


def _summary(errors: list, warnings: list, skipped: list) -> str:
    head = "ready" if not errors else f"not ready: {len(errors)} error{'s' if len(errors) != 1 else ''}"
    if warnings:
        head += f" ({len(warnings)} warning{'s' if len(warnings) != 1 else ''})"
    if skipped:
        head += "; not checked: " + "; ".join(skipped)
    return head


def preflight(spec: dict, fps: float, context: dict | None = None, render_path: str | Path | None = None,
              backend: Any = None, captions: Any = None, caption_family: str = "Arial", caption_size: float = 64,
              target_lufs: float = -14.0, max_frozen: float = 2.0, contrast: bool = True,
              out_dir: str | Path | None = None, melt: Any = None, library: Any = None,
              render_wait: float = 900.0) -> PreflightResult:
    """Every check before a film is handed over; see the module docstring for the list and severity."""
    import tempfile

    from ..edit.backend import MemoryBackend
    from ..edit.plan import apply_edit
    from ..text import check_holds, check_text
    from .motion import check_motion
    errors: list[Problem] = []
    warnings: list[Problem] = []
    skipped: list[str] = []
    context = dict(context or {})
    if "source_peaks" not in context and not callable(getattr(backend, "source_peak", None)):
        from ..edit.sound import source_peak
        context["source_peaks"] = lambda s: source_peak(s) if Path(str(s)).is_file() else None
    if backend is None:
        size = spec.get("frame_size") or DEFAULT_FRAME_SIZE
        backend = MemoryBackend(fps=fps, frame_size=tuple(size))
    result = apply_edit(backend, spec, fps, context, dry_run=True, library=library)
    errors += result.problems
    warnings += result.notes
    if result.problems:
        skipped.append("text, captions, assertions and the render: the spec has problems")
        return PreflightResult(errors, warnings, skipped, _summary(errors, warnings, skipped))
    try:
        doc = normalize(spec, fps, context, tuple(backend.snapshot().get("frame_size") or DEFAULT_FRAME_SIZE),
                        library)
    except SpecError as exc:  # the dry run passed, so this is not expected
        errors += exc.problems
        return PreflightResult(errors, warnings, skipped, _summary(errors, warnings, skipped))
    size = tuple(doc["frame_size"])
    work = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="preflight_"))

    # source lengths: the dry run checked every file it could read
    from ..sources import unreadable
    lost = unreadable([c.get("source", "") for c in doc["clips"] if c.get("managed", True)])
    if lost:
        skipped.append(f"source length of {', '.join(repr(s) for s in lost)}: the file is missing or cannot be "
                       "read, so in points, remaps and mixes past its end are not checked")

    # text
    titles = _titles(doc)
    for c, look in titles:
        for p in check_text(look.text, look.family, look.size * size[1] / look.frame_size[1], size,
                            weight=look.weight):
            if p.code in ("font_missing", "glyph_missing"):
                errors.append(Problem(p.code, f"clip '{c['id']}'", p.message, p.fix))
    for p in _frame_checks(spec, doc, titles, fps, context):
        (errors if p.code in ERROR_CODES else warnings).append(p)
    warnings += _overlap_checks(doc, titles, fps)
    from ..preview.pictures import thin_pictures
    warnings += thin_pictures(spec, fps, context, size)
    warnings += check_holds(doc, fps)
    frames_used: dict[str, str] = {}
    if titles and contrast:
        found, notes, frames_used = _contrast(spec, doc, titles, fps, context, work, melt)
        warnings += found
        skipped += notes
    elif titles:
        skipped.append("contrast: turned off (contrast=False)")

    # captions
    if captions is not None:
        from ..captions import check_captions, load_captions
        groups = load_captions(captions) if isinstance(captions, (str, Path)) else list(captions)
        warnings += check_captions(groups, fps, size, caption_family, caption_size)
    else:
        skipped.append("captions: none passed (captions=)")

    # motion assertions
    if spec.get("assertions"):
        errors += check_motion(spec, spec["assertions"], fps, size, context, library)

    # render: a Kdenlive render job writing render_path is waited for first
    waited: list[Problem] = []
    if render_path is not None:
        from .kdenlive_render import await_for_check
        waited = await_for_check(getattr(backend, "client", None), str(render_path), render_wait)
        errors += waited
    if render_path is not None and waited:
        skipped.append(f"the render's frames, rate, black, frozen and loudness: its Kdenlive job did not finish "
                       f"({waited[0].code})")
    elif render_path is not None:
        from ..audio_analysis.levels import check_levels
        from .technical import check_against_spec, detect, probe
        path = Path(render_path)
        try:
            info = probe(path)
            runs = detect(path, info)  # once: check_against_spec takes it too
        except Exception:  # noqa: BLE001 - check_against_spec reports the missing or broken file
            info = runs = None
        found_tech = check_against_spec(path, spec, fps, context, size, found=runs)
        for p in found_tech:
            (errors if p.code in ERROR_CODES else warnings).append(p)
        if runs is not None and not any(p.code in ("no_file", "unreadable") for p in found_tech):
            warnings += _frozen(path, doc, fps, max_frozen, runs)
            if info.get("audio"):
                from ..audio_analysis.levels import loudness
                if loudness(path).integrated < SILENT_LUFS:
                    warnings.append(Problem("silent_render", "render", "the render's sound is silent (below "
                                            f"{SILENT_LUFS:g} LUFS)", "If the film should have sound, check muted "
                                            "tracks and clips without sound; otherwise render without audio."))
                else:
                    warnings += check_levels(path, target_lufs)
            else:
                skipped.append("loudness: the render has no sound")
    else:
        skipped.append("the render (frames, rate, black, frozen, loudness): no render_path")
    return PreflightResult(errors, warnings, skipped, _summary(errors, warnings, skipped), frames_used)


def preflight_text(r: PreflightResult) -> str:
    """The result as lines: errors, warnings, each with its fix, then the summary line."""
    lines = []
    for word, group in (("ERROR", r.errors), ("WARNING", r.warnings)):
        for p in group:
            lines.append(f"{word} {p.code} at {p.where}: {p.message}\n  fix: {p.fix}")
    lines.append(r.summary)
    return "\n".join(lines)


__all__ = ["ERROR_CODES", "LARGE_TEXT", "TITLE_SAFE", "PreflightResult", "TitleLook", "contrast_ratio", "preflight",
           "preflight_text", "title_look"]
