"""Another frame size from the same edit: ``reframe(spec, target=(1080, 1920))`` (task 16C).

Rules, per clip of a video track:

- Footage (video files and pictures): scaled to cover the new frame, so no edge shows. The
  point ``focus`` (``[x, y]``, fractions of the source; the clip's ``"focus"`` field, the
  ``focus`` argument by clip id, default the centre) is kept as near the frame centre as the
  cover allows. Existing ``x``, ``y`` and ``scale`` tracks are kept: with ``s`` the cover
  scale, ``scale' = s * scale`` and ``x' = k * x`` (``k`` the change of the picture's size),
  so the eases stay. When the focus is off centre and ``scale`` moves, the focus offset is the
  one for the first scale key, and a note says so. Every frame is then checked: frames where
  an edge of the picture shows are a note.
- Picture in picture (a clip whose ``scale`` stays below 1): it keeps its width as a fraction of
  the frame and its centre as a fraction; a note when it no longer fits in the frame or in
  title-safe.
- Titles (``.kdenlivetitle``): a new title file for the new size in ``out_dir``. Each text item
  keeps its size relative to the shorter side of the frame, is wrapped (``text.wrap``) into the
  title-safe width and then fitted (``text.fit_size``, never larger than the kept size), and
  keeps its centre as a fraction of the frame, moved inside title-safe. A note when the size
  falls below ``min_text_px`` (default: 14 px at a 360 px wide phone preview, scaled to the new
  width). ``x``/``y`` motion is scaled by the shorter-side ratio; ``content`` is measured again.
- Kinetic text (titles that ``text.kinetic_text`` wrote, which record its arguments): the clips
  are written again by ``kinetic_text`` with the new frame size, a box with the same centre
  (title-safe width at most) and the size kept, or fitted so the longest word fits. When the new
  layout needs more tracks, they are added above the group's tracks (note ``tracks_added``);
  when it cannot be laid out, the clips stay (note ``kinetic_not_reframed``). Kinetic ``.ass``
  files (``mode="ass"``, arguments in a ``; kinetic-args:`` line) go in ``subtitles=`` or
  ``reframe_ass``.
- The input spec is validated first: with problems nothing is reframed (``Reframed.problems``).
- Vector clips (``.json``) made by a builder of ``vector.builders`` (they record their arguments in
  the file): built again for the new frame size into ``out_dir/vector``. Positions keep their
  fraction of the frame (a bar's or box's centre, a ring's centre, an arrow's ends, a chart's box);
  lengths and line widths scale with the shorter side, as title text does (note ``vector_rebuilt``).
  ``line_draw`` (free path data) and other vector files: the producer fits the scene into the
  frame; the clip stays and its ``content`` box is measured again; a note when it draws at under
  75 % of its old size.
- Generator clips (``shaders.generator_clip``): the base picture for the new size.
- Effects with pixel values (crop, mask, blur) are not changed: a note names them.

Positions and timing are not touched (``after:``, beats and markers stay as written). Component
mounts are not reframed (a note). Nothing in the input spec or its files changes: new files go to
``out_dir``.
"""

from __future__ import annotations

import copy
import html
import json
import math
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .edit.spec import DEFAULT_FRAME_SIZE, Problem

PHONE_WIDTH = 360
MIN_PHONE_PX = 14
"""Smallest text (font pixel size) readable in a 360 px wide phone preview: about the size of a
phone's own small interface text."""
PIXEL_EFFECTS = {"crop", "mask", "blur"}


@dataclass
class Reframed:
    """The new spec, notes (each with a fix line) for what could not be kept, and the files written.
    ``problems`` are the input spec's validation problems: then nothing was reframed (``ok`` False)."""

    spec: dict
    notes: list[Problem] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


_SIZES: dict[str, tuple[int, int] | None] = {}


def source_size(source: str) -> tuple[int, int] | None:
    """Width and height of a picture or video file (PIL, else ffprobe); None when unknown."""
    if source in _SIZES:
        return _SIZES[source]
    size = None
    p = Path(source)
    if p.is_file():
        try:
            from PIL import Image
            with Image.open(p) as img:
                size = img.size
        except Exception:  # noqa: BLE001 - not a picture: ask ffprobe
            try:
                from .checks.technical import probe
                info = probe(p)
                size = (int(info["width"]), int(info["height"])) if info.get("width") else None
            except Exception:  # noqa: BLE001
                size = None
    _SIZES[source] = size
    return size


def _num(v: float) -> float:
    return round(float(v), 3)


def _tracks(clip: dict, fps: float, old: tuple[int, int]) -> dict[str, list[dict]]:
    """x, y and scale keyframes of a clip (keyframe form, percent values in pixels of ``old``)."""
    from .edit.animate import _is_percent, canonical_track
    out = {}
    for t in clip.get("animate") or []:
        if t.get("property") not in ("x", "y", "scale"):
            continue
        keys = canonical_track(t, fps)["keyframes"]
        prop = t["property"]
        for k in keys:
            if _is_percent(k["value"]):
                size = old[0] if prop == "x" else old[1]
                k["value"] = float(str(k["value"]).strip()[:-1]) / 100 * size if prop != "scale" \
                    else float(str(k["value"]).strip()[:-1]) / 100
        out[prop] = keys
    return out


def _set_tracks(clip: dict, tracks: dict[str, list[dict]]) -> None:
    kept = [t for t in clip.get("animate") or [] if t.get("property") not in ("x", "y", "scale")]
    for prop in ("x", "y", "scale"):
        if prop in tracks:
            kept.append({"property": prop, "keyframes": tracks[prop]})
    if kept:
        clip["animate"] = kept
    else:
        clip.pop("animate", None)


def _const(value: float) -> list[dict]:
    return [{"at": 0, "value": _num(value)}]


def _scaled(keys: list[dict], factor: float, add: float = 0.0) -> list[dict]:
    return [dict(k, value=_num(float(k["value"]) * factor + add)) for k in keys]


def _value(keys: list[dict] | None, frame: int, fps: float, default: float) -> float:
    if not keys:
        return default
    from .edit.animate import _value_at, track_keys
    return _value_at(track_keys({"property": "x", "keyframes": keys}, fps), frame, fps)


def _runs(frames: list[int]) -> str:
    out, start, prev = [], None, None
    for f in frames:
        if start is None:
            start = prev = f
        elif f == prev + 1:
            prev = f
        else:
            out.append(f"{start}-{prev}" if prev != start else str(start))
            start = prev = f
    if start is not None:
        out.append(f"{start}-{prev}" if prev != start else str(start))
    return ", ".join(out)


# -- footage --------------------------------------------------------------------------------------

def _footage(clip: dict, fps: float, old: tuple[int, int], new: tuple[int, int], focus: list[float] | None,
             notes: list[Problem]) -> None:
    where = f"clip '{clip['id']}'"
    size = source_size(str(clip["source"]))
    if size is None:
        notes.append(Problem("source_size_unknown", where, "the source size is unknown (missing or unreadable file), "
                             "so the clip was left as it was", f"Make {clip['source']} readable and reframe again."))
        return
    sw, sh = size
    fit0, fit1 = min(old[0] / sw, old[1] / sh), min(new[0] / sw, new[1] / sh)
    tracks = _tracks(clip, fps, old)
    scales = [float(k["value"]) for k in tracks.get("scale", [])] or [1.0]
    if max(scales) < 0.999:  # picture in picture
        _pip(clip, tracks, fit0, fit1, size, old, new, notes)
        return
    cover = max(new[0] / (sw * fit1), new[1] / (sh * fit1))
    k = cover * fit1 / fit0
    fx, fy = focus or [0.5, 0.5]
    s0 = scales[0]
    pw, ph = sw * fit1 * cover * s0, sh * fit1 * cover * s0
    ox = max(-(pw - new[0]) / 2, min((pw - new[0]) / 2, pw * (0.5 - fx)))
    oy = max(-(ph - new[1]) / 2, min((ph - new[1]) / 2, ph * (0.5 - fy)))
    if (fx, fy) != (0.5, 0.5) and len(set(scales)) > 1:
        notes.append(Problem("focus_with_zoom", where, "the focus offset is set for the first scale key; the zoom "
                             "moves the focus point away from it", f"Check {where} in the preview; add x/y keys "
                             "that follow the focus, or set focus to the point the zoom ends on."))
    new_tracks = {"scale": _scaled(tracks["scale"], cover) if "scale" in tracks else _const(cover),
                  "x": _scaled(tracks["x"], k, ox) if "x" in tracks else _const(ox),
                  "y": _scaled(tracks["y"], k, oy) if "y" in tracks else _const(oy)}
    if not tracks and abs(ox) < 0.05 and abs(oy) < 0.05:
        new_tracks.pop("x")
        new_tracks.pop("y")
    _set_tracks(clip, new_tracks)
    # every frame: does an edge of the picture show?
    bad = []
    from .edit.spec import TimeFormatError, parse_time
    try:
        frames = parse_time(clip["duration"], fps)
    except TimeFormatError:
        frames = 0
    for f in range(frames):
        s = _value(new_tracks["scale"], f, fps, 1.0)
        x, y = _value(new_tracks.get("x"), f, fps, 0.0), _value(new_tracks.get("y"), f, fps, 0.0)
        w, h = sw * fit1 * s, sh * fit1 * s
        if new[0] / 2 + x - w / 2 > 0.5 or new[0] / 2 + x + w / 2 < new[0] - 0.5 or \
                new[1] / 2 + y - h / 2 > 0.5 or new[1] / 2 + y + h / 2 < new[1] - 0.5:
            bad.append(f)
    if bad:
        notes.append(Problem("edge_shows", where, f"an edge of the picture shows on frames {_runs(bad)}",
                             f"Raise the scale of {where} on those frames or bring its x/y motion closer to the centre."))
    if any(t.get("property") == "rotation" for t in clip.get("animate") or []):
        notes.append(Problem("rotation_kept", where, "the rotation was kept; the cover does not allow for it, so "
                             "corners can show", f"Raise the scale of {where} until no corner shows in the preview."))


def _pip(clip: dict, tracks: dict, fit0: float, fit1: float, size: tuple[int, int], old: tuple[int, int],
         new: tuple[int, int], notes: list[Problem]) -> None:
    sw, sh = size
    sk = (fit0 * new[0]) / (old[0] * fit1)
    new_tracks = {"scale": _scaled(tracks["scale"], sk),
                  "x": _scaled(tracks["x"], new[0] / old[0]) if "x" in tracks else None,
                  "y": _scaled(tracks["y"], new[1] / old[1]) if "y" in tracks else None}
    _set_tracks(clip, {k: v for k, v in new_tracks.items() if v is not None})
    where = f"clip '{clip['id']}'"
    for i, key in enumerate(new_tracks["scale"]):
        s = float(key["value"])
        x = float(new_tracks["x"][min(i, len(new_tracks["x"]) - 1)]["value"]) if new_tracks["x"] else 0.0
        y = float(new_tracks["y"][min(i, len(new_tracks["y"]) - 1)]["value"]) if new_tracks["y"] else 0.0
        w, h = sw * fit1 * s, sh * fit1 * s
        l, t = new[0] / 2 + x - w / 2, new[1] / 2 + y - h / 2
        if l < -0.5 or t < -0.5 or l + w > new[0] + 0.5 or t + h > new[1] + 0.5:
            notes.append(Problem("pip_does_not_fit", where, f"the picture in picture is {w:.0f} x {h:.0f} px at "
                                 f"({l:.0f}, {t:.0f}) and leaves the {new[0]} x {new[1]} frame",
                                 f"Lower the scale of {where} or move it inside the frame."))
            return
        m = 0.1
        if l < new[0] * m or t < new[1] * m or l + w > new[0] * (1 - m) or t + h > new[1] * (1 - m):
            notes.append(Problem("pip_outside_title_safe", where, "the picture in picture leaves title-safe "
                                 "(10 % of the frame on each side)", f"Lower the scale of {where} or move it "
                                 "towards the centre if its edge matters."))
            return


# -- titles ---------------------------------------------------------------------------------------

def _rewrite_title(src: str, dest: Path, old_size: tuple[int, int], new: tuple[int, int], min_px: float,
                   where: str, notes: list[Problem]) -> None:
    import copy

    from .text import fit_size, measure, wrap
    from .text.kinetic import ink_shift
    root = ET.parse(src).getroot()
    ts = (int(root.get("width", old_size[0])), int(root.get("height", old_size[1])))
    ratio = min(new) / min(ts)
    safe_w, safe_h = new[0] * 0.8, new[1] * 0.8
    for item in list(root.iter("item")):
        content = item.find("content")
        pos = item.find("position")
        if item.get("type") != "QGraphicsTextItem" or content is None or pos is None or not (content.text or "").strip():
            if pos is not None:  # shapes and pictures: keep their centre as a fraction
                pos.set("x", f"{float(pos.get('x', 0)) * new[0] / ts[0]:g}")
                pos.set("y", f"{float(pos.get('y', 0)) * new[1] / ts[1]:g}")
            continue
        text = html.unescape(content.text)
        family = content.get("font", "Arial")
        weight = int(content.get("font-weight", 400))
        px = float(content.get("font-pixel-size", 0) or 0) or float(content.get("font-size", 32)) * 96 / 72
        ls0 = float(content.get("letter-spacing", 0) or 0)  # pixels after each letter; scales with the size
        m0 = measure(text, family, px, weight, ls0)
        box_w0 = float(content.get("box-width", 0) or 0)
        align = int(content.get("alignment", 1) or 1)
        x0, y0 = float(pos.get("x", 0)), float(pos.get("y", 0))
        left0 = x0 + ((box_w0 - m0.width) / 2 if align & 4 else box_w0 - m0.width if align & 2 else 0) \
            if box_w0 > m0.width else x0
        # The ink centre is what keeps its place: title_clip moves a line by its ink shift, so the advance
        # centre of the old item is off by that shift, and keeping it put the ink up to 3 px off (E28).
        # An item of several lines has a shift per line; its advance centre is kept.
        shift0 = ink_shift(text, family, px, weight) if "\n" not in text.strip() else 0.0
        cx, cy = (left0 + m0.width / 2 + shift0) / ts[0], (y0 + m0.height / 2) / ts[1]
        keep = px * ratio
        lines = list(wrap(text, family, keep, safe_w, weight, ls0 * ratio))
        laid = "\n".join(lines) if lines else text
        fit = fit_size(laid, family, safe_w, safe_h, weight, min_size=1, max_size=keep, letter_spacing=ls0 * ratio)
        size = fit.size_px if not fit.problems else keep
        ls = int(round(ls0 * size / px)) if ls0 else 0
        m = measure(laid, family, size, weight, ls)
        if size < min_px:
            notes.append(Problem("text_too_small", where, f"the text '{text[:40]}' fits only at {size:.0f} px; "
                                 f"under {min_px:.0f} px it is hard to read on a phone",
                                 f"Shorten the text of {where} or split it over two titles."))
        w = min(m.width, safe_w)
        top = min(max(cy * new[1] - m.height / 2, new[1] * 0.1), new[1] * 0.9 - m.height)
        centred = len(lines) > 1 or bool(align & 4)
        content.set("font-pixel-size", str(int(round(size))))
        if ls0:
            content.set("letter-spacing", str(ls))
        if "font-outline" in content.attrib:
            content.set("font-outline", f"{float(content.get('font-outline') or 0) * ratio:g}")
        # A centred line is centred by its ink, as split_layout does (E25 a). Qt centres each line of
        # a wrapped item by its advance, so a wrapped title becomes one item per line.
        rows = lines if len(lines) > 1 else [laid]
        pitch = m.height / len(rows)
        parent = next((p for p in root.iter() if item in list(p)), root)
        at = list(parent).index(item)
        for n, line in enumerate(rows):
            one = item if n == 0 else copy.deepcopy(item)
            lw = min(measure(line, family, size, weight, ls).width, safe_w) if len(rows) > 1 else w
            shift = ink_shift(line, family, size, weight) if (centred or shift0) else 0.0
            # title-safe holds the line where its ink is: a line as wide as title-safe is not pushed
            # back by its ink shift (E28: "L'AVENIR" spaced was 5 px right of centre)
            left = min(max(cx * new[0] - lw / 2, new[0] * 0.1), new[0] * 0.9 - lw) - shift
            one.find("position").set("x", f"{left:.0f}")
            one.find("position").set("y", f"{top + n * pitch:.0f}")
            c = one.find("content")
            c.text = line
            # Qt adds the spacing after the last letter too and centres that wider line in the box
            c.set("box-width", f"{math.ceil(lw + ls)}")
            c.set("alignment", str((align & ~7) | 4 if centred else align))
            if n:
                parent.insert(at + n, one)
    root.set("width", str(new[0]))
    root.set("height", str(new[1]))
    for tag in ("startviewport", "endviewport"):
        for v in root.iter(tag):
            v.set("rect", f"0,0,{new[0]},{new[1]}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(dest, encoding="utf-8", xml_declaration=False)


def _title(clip: dict, fps: float, old: tuple[int, int], new: tuple[int, int], out: Path, min_px: float,
           notes: list[Problem], files: list[str]) -> None:
    from .checks.preflight import _content, title_look
    where = f"clip '{clip['id']}'"
    src = str(clip["source"])
    dest = out / "titles" / f"{Path(src).stem}_{new[0]}x{new[1]}.kdenlivetitle"
    _rewrite_title(src, dest, old, new, min_px, where, notes)
    files.append(dest.as_posix())
    clip["source"] = dest.as_posix()
    ratio = min(new) / min(old)
    tracks = _tracks(clip, fps, old)
    _set_tracks(clip, {p: _scaled(v, ratio) if p != "scale" else v for p, v in tracks.items()})
    if "content" in clip:
        look = title_look(dest)
        if look is not None:
            c = _content(look, new)
            clip["content"] = {"w": round(c["w"], 1), "h": round(c["h"], 1),
                               "anchor": [round(c["anchor"][0], 4), round(c["anchor"][1], 4)]}


def _kinetic_args(src: str) -> dict | None:
    try:
        root = ET.parse(src).getroot()
    except (OSError, ET.ParseError):
        return None
    raw = root.get("kinetic-args")
    return json.loads(raw) if raw else None


def _new_layout(args: dict, new: tuple[int, int], min_px: float, where: str,
                notes: list[Problem]) -> tuple[float, tuple[float, float, float, float]]:
    """Size and box of recorded kinetic text in the new frame: the box keeps its centre (title-safe
    width at most), the size is kept, or fitted so the longest word fits."""
    from .text import fit_size
    old = tuple(args["frame_size"])
    ratio = min(new) / min(old)
    bx, by, bw, bh = args["box"]
    cx, cy = (bx + bw / 2) / old[0], (by + bh / 2) / old[1]
    w = min(bw * ratio, new[0] * 0.8)
    h = min(bh * ratio * max(1.0, bw * ratio / w), new[1] * 0.8)
    box = (max(new[0] * 0.1, min(cx * new[0] - w / 2, new[0] * 0.9 - w)),
           max(new[1] * 0.1, min(cy * new[1] - h / 2, new[1] * 0.9 - h)), w, h)
    size = float(args["size_px"]) * ratio
    longest = max(args["text"].split(), key=len)
    fit = fit_size(longest, args["family"], w, None, args.get("weight", 400), min_size=1, max_size=size)
    if not fit.problems:
        size = min(size, fit.size_px)
    if size < min_px:
        notes.append(Problem("text_too_small", where, f"the kinetic text fits only at {size:.0f} px; under "
                             f"{min_px:.0f} px it is hard to read on a phone",
                             f"Shorten the text of {where} or split it."))
    return size, box


_NOT_ARGS = ("text", "family", "size_px", "box", "fps", "frame_size", "tracks", "start_frame", "mode", "beat_grid",
             "start_position")


def _replay_context(args: dict, context: dict | None) -> dict | None:
    """The context for laying recorded kinetic text out again: the caller's, with the recorded beat
    grid when the caller's has no bpm (lengths in beats and ``land_at`` need it)."""
    grid = args.get("beat_grid")
    if not grid or (context and context.get("bpm") is not None):
        return context
    return {**(context or {}), **grid}


def _replay_start(args: dict, start: Any) -> dict:
    """``start`` for the replay, or nothing when the text was placed by ``land_at`` (recorded)."""
    return {} if args.get("land_at") is not None else {"start": start}


def _ass_replay(args: dict, kw: dict) -> dict:
    """``start`` or ``land_at`` for laying a kinetic ``.ass`` file out again, with no spec and no markers:
    a recorded position is replayed when it resolves offline (a time, a frame, or ``beat:`` with the
    recorded grid), so a stagger in beats stays on the grid; else the resolved ``start_frame``."""
    from .edit.positions import _BEAT_RE
    from .edit.spec import parse_time

    def offline(position: Any) -> bool:
        try:
            parse_time(position, args["fps"])
            return True
        except Exception:  # noqa: BLE001 - a position, not a time
            return isinstance(position, str) and bool(_BEAT_RE.match(position)) and bool(args.get("beat_grid"))
    if kw.get("land_at") is not None:
        if offline(kw["land_at"]):
            return {}
        kw.pop("land_at")
    position = args.get("start_position")
    return {"start": position if position is not None and offline(position) else int(args["start_frame"])}


def _ass_args(path: str | Path) -> dict | None:
    from .text.kinetic_ass import ARGS_LINE
    try:
        for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
            if line.startswith(ARGS_LINE):
                return json.loads(line[len(ARGS_LINE):])
            if line.startswith("[Events]"):
                break
    except (OSError, ValueError):
        return None
    return None


def reframe_ass(path: str | Path, target: tuple[int, int] = (1080, 1920), out_dir: str | Path | None = None,
                min_text_px: float | None = None) -> Reframed:
    """A kinetic ``.ass`` file (``kinetic_text(mode="ass")``, which records its arguments in it) laid out
    again for ``target``: the new file is in ``files``; ``spec`` is empty (an ASS file is not in a spec)."""
    import tempfile

    from .text import kinetic_text
    new = (int(target[0]), int(target[1]))
    args = _ass_args(path)
    if args is None:
        return Reframed({}, [], [], [Problem("not_kinetic_ass", str(path), "the file has no kinetic-args line, so "
                                             "its layout cannot be made again (not written by text.kinetic_text "
                                             "in mode 'ass', or by an older version)",
                                             "Write it again with text.kinetic_text(..., mode='ass') and reframe "
                                             "the new file.")])
    out = (Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="reframe_"))).resolve()
    min_px = min_text_px if min_text_px is not None else MIN_PHONE_PX * new[0] / PHONE_WIDTH
    where = f"kinetic subtitles '{Path(path).name}'"
    notes: list[Problem] = []
    size, box = _new_layout(args, new, min_px, where, notes)
    kw = _kinetic_kw(args, size)
    try:
        kt = kinetic_text(args["text"], args["family"], size, box, out / "kinetic", args["fps"],
                          frame_size=new, mode="ass", context=_replay_context(args, None),
                          **_ass_replay(args, kw), **kw)
    except (ValueError, LookupError) as exc:  # FontNotFoundError is a LookupError
        return Reframed({}, notes, [], [Problem("kinetic_not_reframed", where, "the kinetic subtitles could not "
                                                f"be laid out for {new[0]} x {new[1]}: {exc}",
                                                f"Write {where} again with text.kinetic_text for the new frame "
                                                "size, then reframe again.")])
    return Reframed({}, notes + kt.notes, kt.files)


def _kinetic_kw(args: dict, size: float) -> dict:
    """The recorded kinetic_text arguments for a new layout; tracking scales with the new size."""
    kw = {k: v for k, v in args.items() if k not in _NOT_ARGS}
    if kw.get("letter_spacing") and args.get("size_px"):
        kw["letter_spacing"] = kw["letter_spacing"] * size / float(args["size_px"])
    return kw


def _spare_tracks(taken: set[str], prefix: str, count: int) -> list[str]:
    out, k = [], 1
    while len(out) < count:
        name = f"{prefix.upper()}{k}"
        if name not in taken:
            out.append(name)
        k += 1
    return out


def _kinetic(group: list[dict], args: dict, new: tuple[int, int], out: Path, min_px: float, context: dict | None,
             spec: dict, notes: list[Problem], files: list[str]) -> list[dict]:
    """The group written again by ``kinetic_text`` for the new frame. When the new layout needs more
    tracks than the group had, they are added to ``spec`` above the group's highest track (a note
    names them); when it cannot be laid out, the group stays as it was (a note)."""
    from .text import kinetic_text
    where = f"kinetic text '{args['prefix']}'"
    size, box = _new_layout(args, new, min_px, where, notes)
    first = next((c for c in group if not str(c.get("start", "")).startswith("with:")), group[0])
    kw = _kinetic_kw(args, size)
    order = [t["id"] for t in spec.get("tracks", [])]
    used = sorted({c["track"] for c in group}, key=lambda t: order.index(t) if t in order else len(order))
    spare = _spare_tracks(set(order), str(args.get("prefix", "kt")), 2 * len(args["text"]) + 2)
    try:
        kt = kinetic_text(args["text"], args["family"], size, box, out / "kinetic", args["fps"],
                          frame_size=new, context=_replay_context(args, context), spec=spec, tracks=used + spare,
                          mode="titles", **_replay_start(args, first["start"]), **kw)
    except (ValueError, LookupError) as exc:  # FontNotFoundError is a LookupError
        notes.append(Problem("kinetic_not_reframed", where, f"the kinetic text could not be laid out for "
                             f"{new[0]} x {new[1]}, so its clips stay as they were: {exc}",
                             f"Write {where} again with text.kinetic_text for the new frame size (a smaller "
                             "size_px or a longer stagger), then reframe again."))
        return group
    added = [t for t in kt.tracks if t not in order]
    if added:
        kinds = {t["id"]: t for t in spec.get("tracks", [])}
        at = (max(order.index(t) for t in used if t in order) + 1) if any(t in order for t in used) else len(order)
        spec["tracks"][at:at] = [{"id": t, "kind": "video"} for t in added]
        above = used[-1] if used and used[-1] in kinds else "the top"
        notes.append(Problem("tracks_added", where, f"the kinetic text needs {kt.tracks_needed} track(s) in the "
                             f"{new[0]} x {new[1]} layout and had {len(used)}: added {', '.join(added)} above "
                             f"{above}",
                             "Nothing to do; rename the added tracks in the spec if you want other ids."))
    files += kt.files
    notes += kt.notes
    return kt.clips


def _builder_args(name: str, args: dict, old: tuple[int, int], new: tuple[int, int]) -> dict | None:
    """A builder's arguments for the new frame size, or None when it cannot be moved (``line_draw``)."""
    fx, fy, k = new[0] / old[0], new[1] / old[1], min(new) / min(old)
    a = dict(args, size=list(new))

    def pos(p):
        return None if p is None else [p[0] * fx, p[1] * fy]

    def scaled(*keys):
        for key in keys:
            if a.get(key) is not None:
                a[key] = a[key] * k

    if name in ("underline", "box_reveal"):
        w_old = args["width"] if name == "underline" else args["w"]
        h_old = args.get("thickness", 0) if name == "underline" else args["h"]
        scaled("width", "thickness") if name == "underline" else scaled("w", "h")
        w_new = a["width"] if name == "underline" else a["w"]
        h_new = a.get("thickness", 0) if name == "underline" else a["h"]
        if args.get("x") is not None:
            a["x"] = (args["x"] + w_old / 2) * fx - w_new / 2  # the centre keeps its place
        if args.get("y") is not None:
            a["y"] = args["y"] * fy if name == "underline" else (args["y"] + h_old / 2) * fy - h_new / 2
        return a
    if name == "progress_ring":
        a["center"] = pos(args.get("center"))
        scaled("radius", "stroke_width")
        return a
    if name == "arrow":
        a["start"], a["end"] = pos(args["start"]), pos(args["end"])
        scaled("stroke_width", "head")
        return a
    if name == "bar_chart":
        if args.get("box") is not None:
            x, y, w, h = args["box"]
            a["box"] = [x * fx, y * fy, w * fx, h * fy]
        scaled("radius")
        return a
    return None


def _rebuilt(clip: dict, doc: dict, old: tuple[int, int], new: tuple[int, int], out: Path, notes: list[Problem],
             files: list[str]) -> bool:
    """Build a recorded builder's scene again for the new size; False when it cannot."""
    from .vector import builders
    from .vector.lottie import VectorError, write
    rec = (doc.get("meta") or {}).get("builder") or {}
    fn = getattr(builders, str(rec.get("name", "")), None)
    args = _builder_args(rec.get("name", ""), rec.get("args") or {}, old, new) if callable(fn) else None
    if args is None:
        return False
    try:
        vf = write(fn(**args), out / "vector" / f"{clip['id']}.json")
    except (VectorError, TypeError, ValueError) as exc:
        notes.append(Problem("vector_not_rebuilt", f"clip '{clip['id']}'", f"the {rec['name']} scene could not be "
                             f"built again for {new[0]} x {new[1]}: {exc}", "Build it again with the builder for the "
                             "new frame size and put the clip in by hand."))
        return False
    clip["source"] = Path(vf.path).resolve().as_posix()
    clip["content"] = vf.content
    files.append(clip["source"])
    notes.append(Problem("vector_rebuilt", f"clip '{clip['id']}'", f"{rec['name']} built again for {new[0]} x "
                         f"{new[1]}: positions keep their fraction of the frame, sizes scale by {min(new) / min(old):.2f}",
                         f"Check clip '{clip['id']}' against the text near it in the preview."))
    return True


def _vector(clip: dict, src: str, old: tuple[int, int], new: tuple[int, int], notes: list[Problem],
            out: Path | None = None, files: list[str] | None = None) -> None:
    """A recorded builder scene is built again; otherwise the producer fits the Lottie scene into the
    frame: measure the content box again; note a shrink."""
    try:
        doc = json.loads(Path(src).read_text(encoding="utf-8"))
        sw, sh = float(doc["w"]), float(doc["h"])
    except (OSError, ValueError, KeyError):
        notes.append(Problem("source_size_unknown", f"clip '{clip['id']}'", "the vector file could not be read, so "
                             "the clip was left as it was", f"Make {src} readable and reframe again."))
        return
    if out is not None and _rebuilt(clip, doc, old, new, out, notes, files if files is not None else []):
        return
    k_old, k_new = min(old[0] / sw, old[1] / sh), min(new[0] / sw, new[1] / sh)
    f = k_new / k_old
    if f < 0.75:
        notes.append(Problem("vector_smaller", f"clip '{clip['id']}'", f"the vector clip draws at {f:.0%} of its "
                             "old size (the producer fits the scene into the frame)",
                             "Write the scene again for the new frame size (vector_clip with frame_size) if its "
                             "details get too small."))
    if "content" in clip:
        c = clip["content"]
        ax, ay = c["anchor"]
        sx = (ax * old[0] - (old[0] - sw * k_old) / 2) / k_old  # anchor in scene pixels
        sy = (ay * old[1] - (old[1] - sh * k_old) / 2) / k_old
        ox, oy = (new[0] - sw * k_new) / 2, (new[1] - sh * k_new) / 2
        clip["content"] = {"w": round(c["w"] * f, 1), "h": round(c["h"] * f, 1),
                           "anchor": [round((ox + sx * k_new) / new[0], 4), round((oy + sy * k_new) / new[1], 4)]}


# -- the whole spec -------------------------------------------------------------------------------

def reframe(spec: dict, target: tuple[int, int] = (1080, 1920), focus: dict[str, list[float]] | None = None,
            fps: float | None = None, out_dir: str | Path | None = None, context: dict | None = None,
            min_text_px: float | None = None, subtitles: list[str] | None = None) -> Reframed:
    """The spec for ``target`` (width, height); see the module docstring for the rules.
    ``subtitles``: kinetic ``.ass`` files (not part of a spec) to lay out again too (``reframe_ass``)."""
    import tempfile

    from .edit.validate import AUDIO_EXTENSIONS, IMAGE_EXTENSIONS, VIDEO_EXTENSIONS
    from .edit.validate import validate
    fps = float(fps or spec.get("fps") or 25)
    old = tuple(spec.get("frame_size") or DEFAULT_FRAME_SIZE)
    new = (int(target[0]), int(target[1]))
    problems = validate(spec, fps, context, old)
    if problems:  # an unknown field or a bad value: reframing it would hide the mistake
        return Reframed(copy.deepcopy(spec), [], [], problems)
    # absolute: the new files' paths go into the spec, which must not depend on the working folder
    out = (Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="reframe_"))).resolve()
    min_px = min_text_px if min_text_px is not None else MIN_PHONE_PX * new[0] / PHONE_WIDTH
    work = copy.deepcopy(spec)
    work["frame_size"] = list(new)
    notes: list[Problem] = []
    files: list[str] = []
    if work.get("mounts") or work.get("components"):
        notes.append(Problem("components_not_reframed", "mounts", "component mounts are not reframed",
                             "Expand the components (edit.components.expand) and reframe the result."))
    kinds = {t["id"]: t.get("kind") for t in work.get("tracks", [])}
    kinetic: dict[str, tuple[dict, list[dict]]] = {}

    def one(clip: dict, in_group: bool) -> list[dict]:
        """The clip reframed (in place), or [] when it joins a kinetic group written later."""
        src = str(clip.get("source", ""))
        suffix = Path(src).suffix.lower()
        if kinds.get(clip.get("track")) != "video" or clip.get("streams") == "audio" or suffix in AUDIO_EXTENSIONS:
            return [clip]
        if suffix == ".kdenlivetitle":
            args = _kinetic_args(src)
            if args is not None and not in_group:
                key = f"{args['prefix']}|{Path(src).parent}"
                kinetic.setdefault(key, (args, []))[1].append(clip)
                return [{"\x00kinetic": key}] if len(kinetic[key][1]) == 1 else []
            _title(clip, fps, old, new, out, min_px, notes, files)
        elif suffix in (".json", ".rawr"):
            _vector(clip, src, old, new, notes, out, files)
        elif suffix in IMAGE_EXTENSIONS or suffix in VIDEO_EXTENSIONS:
            if any(e.get("effect") == "placebo.shader" for e in clip.get("effects") or []) \
                    and Path(src).name.startswith("base_"):
                from .shaders.library import base_picture
                clip["source"] = base_picture(new, out).resolve().as_posix()
                files.append(clip["source"])
            else:
                _footage(clip, fps, old, new, (focus or {}).get(clip["id"]) or clip.get("focus"), notes)
        pixel = sorted({e.get("effect") for e in clip.get("effects") or []} & PIXEL_EFFECTS)
        if pixel:
            notes.append(Problem("pixel_effect_kept", f"clip '{clip['id']}'", f"{', '.join(pixel)} keep their pixel "
                                 f"values from the {old[0]} x {old[1]} frame",
                                 f"Check {', '.join(pixel)} on clip '{clip['id']}' in the preview and set new values."))
        return [clip]

    clips = []
    for entry in work.get("clips", []):
        if isinstance(entry, dict) and "group" in entry:
            entry["group"] = [c for member in entry["group"] for c in one(member, True)]
            clips.append(entry)
        else:
            clips += one(entry, False)
    final = []
    for c in clips:
        if "\x00kinetic" in c:
            args, group = kinetic[c["\x00kinetic"]]
            final += _kinetic(group, args, new, out, min_px, context, work, notes, files)
        else:
            final.append(c)
    work["clips"] = final
    for path in subtitles or []:
        r = reframe_ass(path, new, out, min_px)
        notes += r.notes + r.problems
        files += r.files
    return Reframed(work, notes, files)


__all__ = ["MIN_PHONE_PX", "PHONE_WIDTH", "Reframed", "reframe", "reframe_ass", "source_size"]
