"""Contact sheets: one PNG per question instead of a video (plan item Q4).

An agent that reads images can look at a render cheaply. Each function grabs frames with
ffmpeg (frame numbers count decoded frames from 0, as ``check_render`` counts them), lays
them out with Pillow and writes one PNG to ``out_dir`` (default: ``sheets`` next to the
video). Every tile has a label under it.

- ``contact_sheet``: evenly spaced frames, or the frames you name, with frame number and
  timecode.
- ``cut_sheet``: every cut of an edit spec as a pair, the last frame before it and the first
  after it, labelled with the clip ids, so a wrong cut or a flash frame shows.
- ``motion_strip``: samples of one stretch in a row, optionally cropped to a box (a title's
  content box), to judge an entrance.
- ``beat_sheet``: the frame at each beat and the frame before it, with the measured change.
- ``compare_sheet``: the same frames of two renders and their difference, amplified, with the
  mean difference per frame.

Alpha is drawn over a grey checkerboard. Sheets stay under ``MAX_SIDE`` pixels on the long
side so they are cheap to read. A frame past the end of the file is left out and the
summary names it. A file that cannot be read raises ``SheetError`` with ``.problem``.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from ..audio_analysis.decode import tool
from ..edit.positions import beat_frame
from ..edit.spec import Problem, normalize, parse_time
from .technical import probe

MAX_SIDE = 1999
GAP = 4
BACKGROUND = (32, 32, 32, 255)
LABEL_COLOR = (235, 235, 235, 255)
CHECKER = ((204, 204, 204), (153, 153, 153))


class SheetError(ValueError):
    """A sheet could not be made; ``.problem`` holds the code, message and fix line."""

    def __init__(self, problem: Problem):
        super().__init__(problem.message)
        self.problem = problem


@dataclass
class Sheet:
    """A written sheet.

    ``frames``: the frames shown, in reading order (for ``compare_sheet`` once per row).
    ``cells``: ``{"frame", "box": (x, y, w, h), "label", "source"}`` per tile, in reading order;
    ``box`` is the picture inside the sheet, without its label.
    ``values``: the measured numbers (``beat_sheet``: change at each beat; ``compare_sheet``:
    mean difference per frame), on a 0..255 scale.
    ``skipped``: requested frames past the end of the file.
    """

    path: str
    frames: list[int]
    summary: str
    cells: list[dict] = field(default_factory=list)
    values: list[float] = field(default_factory=list)
    skipped: list[int] = field(default_factory=list)


# -- frames --------------------------------------------------------------------------------

def _info(path: str | Path) -> dict:
    if not Path(path).is_file():
        raise SheetError(Problem("no_file", str(path), f"{path} does not exist",
                                 "Pass the path of a rendered file that exists."))
    try:
        info = probe(path)
    except Exception as exc:  # noqa: BLE001 - any probe failure is the same problem here
        raise SheetError(Problem("unreadable", str(path), f"ffprobe cannot read {path}: {exc}",
                                 "Render the file again or pass another file.")) from exc
    if not info.get("video") or not info.get("frames"):
        raise SheetError(Problem("no_video", str(path), f"{path} has no video frames",
                                 "Pass a file with a video stream."))
    return info


def _grab(path: str | Path, frames: list[int], size: tuple[int, int],
          crop: tuple[int, int, int, int] | None = None) -> dict[int, Image.Image]:
    """RGBA images of ``frames`` (decoded-frame numbers), scaled to ``size``."""
    wanted = sorted(set(frames))
    if not wanted:
        return {}
    select = "+".join(f"eq(n\\,{f})" for f in wanted)
    chain = [f"select='{select}'"]
    if crop:
        x, y, w, h = crop
        chain.append(f"crop={w}:{h}:{x}:{y}")
    chain.append(f"scale={size[0]}:{size[1]}:flags=area")
    chain.append("format=rgba")
    cmd = [tool("ffmpeg"), "-v", "error", "-i", str(path), "-an", "-vf", ",".join(chain), "-fps_mode", "passthrough",
           "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"]
    proc = subprocess.run(cmd, capture_output=True, timeout=1800, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise SheetError(Problem("ffmpeg_failed", str(path), "ffmpeg could not read frames: "
                                 + proc.stderr.decode("utf-8", "replace").strip()[-300:],
                                 "Check that ffmpeg reads the file (render it again if it is cut short)."))
    n = size[0] * size[1] * 4
    data = proc.stdout
    images = [Image.frombytes("RGBA", size, data[i * n:(i + 1) * n]) for i in range(len(data) // n)]
    return dict(zip(wanted, images))


def _in_range(frames: list[int], total: int) -> tuple[list[int], list[int]]:
    keep = [int(f) for f in frames if 0 <= int(f) < total]
    return keep, [int(f) for f in frames if not 0 <= int(f) < total]


def timecode(frame: int, fps: Any) -> str:
    """``HH:MM:SS:FF`` of a frame number (frames counted at the rounded rate)."""
    base = max(1, round(float(fps)))
    ff = frame % base
    s = frame // base
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{ff:02d}"


# -- layout --------------------------------------------------------------------------------

def _tile_size(src: tuple[int, int], columns: int, rows: int, width: int, label_h_of) -> tuple[int, int]:
    """Largest tile that keeps the sheet within ``width`` and ``MAX_SIDE``."""
    width = min(int(width), MAX_SIDE)
    tw = max(16, (width - GAP * (columns + 1)) // columns)
    while tw > 16:
        th = max(2, round(tw * src[1] / src[0]))
        total_h = rows * (th + label_h_of(tw)) + GAP * (rows + 1)
        if total_h <= MAX_SIDE:
            break
        tw -= 8
    th = max(2, round(tw * src[1] / src[0]))
    return tw - tw % 2, th - th % 2


def _label_h(tw: int) -> int:
    return max(14, min(28, tw // 11))


def _font(px: int):
    try:
        return ImageFont.load_default(size=px)
    except TypeError:  # Pillow before 10.1
        return ImageFont.load_default()


def _checker(size: tuple[int, int], square: int = 8) -> Image.Image:
    w, h = size
    yy, xx = np.mgrid[0:h, 0:w]
    mask = ((xx // square + yy // square) % 2).astype(bool)
    arr = np.empty((h, w, 4), np.uint8)
    arr[...] = (*CHECKER[0], 255)
    arr[mask] = (*CHECKER[1], 255)
    return Image.fromarray(arr, "RGBA")


def _flat(img: Image.Image) -> Image.Image:
    """The tile as it is drawn: over the checkerboard when it has transparency."""
    if img.getextrema()[3][0] == 255:
        return img
    return Image.alpha_composite(_checker(img.size), img)


def _compose(rows: list[list[tuple[Image.Image | None, str, int | None, str]]], tile: tuple[int, int],
             out: Path) -> list[dict]:
    """Write a sheet of rows of ``(image, label, frame, source)``; return the cells."""
    tw, th = tile
    lh = _label_h(tw)
    columns = max(len(r) for r in rows)
    sheet = Image.new("RGBA", (columns * tw + GAP * (columns + 1), len(rows) * (th + lh) + GAP * (len(rows) + 1)),
                      BACKGROUND)
    draw = ImageDraw.Draw(sheet)
    font = _font(lh - 4)
    cells = []
    for r, row in enumerate(rows):
        for c, (img, label, frame, source) in enumerate(row):
            x = GAP + c * (tw + GAP)
            y = GAP + r * (th + lh + GAP)
            if img is not None:
                sheet.paste(_flat(img), (x, y))
            draw.text((x + 2, y + th + 1), _clip_text(draw, label, font, tw - 4), fill=LABEL_COLOR, font=font)
            cells.append({"frame": frame, "box": (x, y, tw, th), "label": label, "source": source})
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.convert("RGB").save(out)
    return cells


def _clip_text(draw: ImageDraw.ImageDraw, text: str, font, width: int) -> str:
    while text and draw.textlength(text, font=font) > width:
        text = text[:-2] + "…" if len(text) > 2 else ""
    return text


def _out(path: str | Path, out_dir: str | Path | None, name: str) -> Path:
    base = Path(out_dir) if out_dir else Path(path).parent / "sheets"
    return base / f"{Path(path).stem}.{name}.png"


def _skipped_note(skipped: list[int], total: int) -> str:
    return f"; left out {len(skipped)} frame(s) past the end ({total} frames): {skipped[:8]}" if skipped else ""


# -- sheets --------------------------------------------------------------------------------

def contact_sheet(path: str | Path, frames: list[int] | None = None, count: int = 12, columns: int = 4,
                  width: int = 1920, out_dir: str | Path | None = None, labels: list[str] | None = None) -> Sheet:
    """Evenly spaced frames (first to last), or the given frame numbers, labelled ``frame  timecode``
    (or by ``labels``, one per given frame)."""
    info = _info(path)
    total = info["frames"]
    if frames is None:
        count = max(1, min(int(count), total))
        frames = sorted({round(i * (total - 1) / max(1, count - 1)) for i in range(count)})
    keep, skipped = _in_range(list(frames), total)
    if not keep:
        raise SheetError(Problem("no_frames", str(path), f"none of the frames {list(frames)[:8]} is in the file "
                                 f"({total} frames)", f"Pass frame numbers from 0 to {total - 1}."))
    columns = max(1, min(int(columns), len(keep)))
    rows_n = -(-len(keep) // columns)
    tile = _tile_size((info["width"], info["height"]), columns, rows_n, width, _label_h)
    images = _grab(path, keep, tile)
    named = dict(zip(frames, labels)) if labels is not None else {}
    items = [(images.get(f), named.get(f) or f"{f}  {timecode(f, info['fps'])}", f, "a") for f in keep]
    rows = [items[i:i + columns] for i in range(0, len(items), columns)]
    out = _out(path, out_dir, "contact")
    cells = _compose(rows, tile, out)
    summary = f"{len(keep)} frame(s) of {total} in {rows_n}x{columns} tiles of {tile[0]}x{tile[1]}" + \
        _skipped_note(skipped, total)
    return Sheet(out.as_posix(), keep, summary, cells, skipped=skipped)


def _video_clips(spec: dict, fps: float, context: dict | None):
    doc = normalize(spec, fps, context)
    order = [t["id"] for t in doc["tracks"] if t["kind"] == "video"]
    clips = [c for c in doc["clips"] if c["track"] in order]
    return clips, order


def _top(clips: list[dict], order: list[str], frame: int) -> str:
    on = [c for c in clips if c["start"] <= frame < c["start"] + c["duration"]]
    if not on:
        return "gap"
    return max(on, key=lambda c: order.index(c["track"]))["id"]


def cut_sheet(path: str | Path, spec: dict, fps: float, context: dict | None = None, width: int = 1920,
              out_dir: str | Path | None = None) -> Sheet:
    """Every cut: the last frame before it and the first after it, side by side, two cuts per row.

    A cut is a frame where a clip on a video track starts or ends (not frame 0 and not the
    end). The labels name the clip that ends and the clip that starts there; with none, the
    topmost clip shown (``gap`` for none). Raise ``SpecError`` when the spec cannot be resolved.
    """
    info = _info(path)
    total = info["frames"]
    clips, order = _video_clips(spec, fps, context)
    end = max((c["start"] + c["duration"] for c in clips), default=0)
    cuts = sorted({c["start"] for c in clips} | {c["start"] + c["duration"] for c in clips})
    cuts = [b for b in cuts if 0 < b < end]
    keep = [b for b in cuts if b < total]
    skipped = [b for b in cuts if b >= total]
    if not keep:
        raise SheetError(Problem("no_cuts", str(path), f"the spec has no cut inside the file ({total} frames)",
                                 "Pass the edit spec of this render, with at least two shots."))
    per_row = 2 if len(keep) > 1 else 1
    rows_n = -(-len(keep) // per_row)
    tile = _tile_size((info["width"], info["height"]), 2 * per_row, rows_n, width, _label_h)
    images = _grab(path, [f for b in keep for f in (b - 1, b)], tile)
    items = []
    for b in keep:
        ending = [c["id"] for c in clips if c["start"] + c["duration"] == b]
        starting = [c["id"] for c in clips if c["start"] == b]
        before = ",".join(ending) or _top(clips, order, b - 1)
        after = ",".join(starting) or _top(clips, order, b)
        items += [(images.get(b - 1), f"{b - 1} before: {before}", b - 1, "a"),
                  (images.get(b), f"{b} after: {after}", b, "a")]
    rows = [items[i:i + 2 * per_row] for i in range(0, len(items), 2 * per_row)]
    out = _out(path, out_dir, "cuts")
    cells = _compose(rows, tile, out)
    summary = f"{len(keep)} cut(s) at frames {keep[:12]}" + (
        f"; {len(skipped)} cut(s) past the end of the file ({total} frames): {skipped[:8]}" if skipped else "")
    return Sheet(out.as_posix(), [f for b in keep for f in (b - 1, b)], summary, cells, skipped=skipped)


def _crop_box(crop: Any, size: tuple[int, int]) -> tuple[int, int, int, int] | None:
    """``(x, y, w, h)`` in pixels from a tuple, ``{"x","y","w","h"}`` or a content box ``{"w","h","anchor"}``."""
    if crop is None:
        return None
    if isinstance(crop, dict):
        if "anchor" in crop:
            ax, ay = crop["anchor"]
            w, h = float(crop["w"]), float(crop["h"])
            x, y = ax * size[0] - w / 2, ay * size[1] - h / 2
        else:
            x, y, w, h = (float(crop[k]) for k in ("x", "y", "w", "h"))
    else:
        x, y, w, h = (float(v) for v in crop)
    x0, y0 = max(0, int(x)), max(0, int(y))
    x1, y1 = min(size[0], int(round(x + w))), min(size[1], int(round(y + h)))
    if x1 - x0 < 2 or y1 - y0 < 2:
        raise SheetError(Problem("bad_crop", "crop", f"the crop box {crop} is outside the {size[0]}x{size[1]} frame",
                                 "Pass a box (x, y, w, h) in pixels inside the frame."))
    return x0, y0, (x1 - x0) & ~1, (y1 - y0) & ~1


def motion_strip(path: str | Path, start: Any, end: Any, count: int = 8, crop: Any = None, width: int = 1920,
                 out_dir: str | Path | None = None) -> Sheet:
    """``count`` evenly spaced frames from ``start`` to ``end`` (both shown) in one row.

    ``start`` and ``end`` are frames, ``"2s"`` or timecode. ``crop`` is ``(x, y, w, h)`` in
    pixels, ``{"x","y","w","h"}`` or a content box from ``text.content_box``.
    """
    info = _info(path)
    total, fps = info["frames"], float(info["fps"])
    a, b = sorted((parse_time(start, fps), parse_time(end, fps)))
    count = max(2, min(int(count), b - a + 1)) if b > a else 1
    frames = sorted({round(a + i * (b - a) / max(1, count - 1)) for i in range(count)})
    keep, skipped = _in_range(frames, total)
    if not keep:
        raise SheetError(Problem("no_frames", str(path), f"frames {a}..{b} are past the end ({total} frames)",
                                 f"Pass a stretch inside 0..{total - 1}."))
    box = _crop_box(crop, (info["width"], info["height"]))
    src = (box[2], box[3]) if box else (info["width"], info["height"])
    tile = _tile_size(src, len(keep), 1, width, _label_h)
    images = _grab(path, keep, tile, box)
    items = [(images.get(f), f"{f}  +{f - keep[0]}", f, "a") for f in keep]
    out = _out(path, out_dir, f"motion_{a}-{b}")
    cells = _compose([items], tile, out)
    summary = f"{len(keep)} frame(s) from {keep[0]} to {keep[-1]}" + (f", crop {box}" if box else "") + \
        _skipped_note(skipped, total)
    return Sheet(out.as_posix(), keep, summary, cells, skipped=skipped)


def _diff(a: Image.Image, b: Image.Image) -> np.ndarray:
    return np.abs(np.asarray(_flat(a).convert("RGB"), np.int16) - np.asarray(_flat(b).convert("RGB"), np.int16))


def beat_sheet(path: str | Path, context: dict, fps: float, beats: list[int], width: int = 1920,
               out_dir: str | Path | None = None) -> Sheet:
    """For each beat index: the frame before the beat and the beat frame, two beats per row.

    Beat frames come from ``context`` (``bpm``, ``beat_offset``, ``beat_corrections``) as in
    ``beat:<n>`` positions. ``values`` is the mean change (0..255) from the frame before to
    the beat frame: a cut on the beat shows as a large number.
    """
    info = _info(path)
    total = info["frames"]
    if not context or "bpm" not in context:
        raise SheetError(Problem("no_bpm", "context", "the context has no bpm",
                                 "Pass the context from spec_context(song, fps) or {\"bpm\": ..., \"beat_offset\": ...}."))
    pairs = [(n, beat_frame(int(n), fps, context["bpm"], context.get("beat_offset", 0),
                            context.get("beat_corrections"))) for n in beats]
    keep = [(n, f) for n, f in pairs if 1 <= f < total]
    skipped = [f for n, f in pairs if not 1 <= f < total]
    if not keep:
        raise SheetError(Problem("no_frames", str(path), f"no listed beat falls inside the file ({total} frames)",
                                 "Pass beat indexes whose frames are inside the render."))
    per_row = 2 if len(keep) > 1 else 1
    rows_n = -(-len(keep) // per_row)
    tile = _tile_size((info["width"], info["height"]), 2 * per_row, rows_n, width, _label_h)
    images = _grab(path, [g for _, f in keep for g in (f - 1, f)], tile)
    items, values = [], []
    for n, f in keep:
        a, b = images.get(f - 1), images.get(f)
        change = float(_diff(a, b).mean()) if a is not None and b is not None else 0.0
        values.append(round(change, 2))
        items += [(a, f"{f - 1} before beat {n}", f - 1, "a"),
                  (b, f"{f} beat {n} change {change:.1f}", f, "a")]
    rows = [items[i:i + 2 * per_row] for i in range(0, len(items), 2 * per_row)]
    out = _out(path, out_dir, "beats")
    cells = _compose(rows, tile, out)
    summary = f"{len(keep)} beat(s); change at each beat (0..255): {values[:12]}" + _skipped_note(skipped, total)
    return Sheet(out.as_posix(), [g for _, f in keep for g in (f - 1, f)], summary, cells, values, skipped)


def compare_sheet(path_a: str | Path, path_b: str | Path, frames: list[int], amplify: float = 4.0,
                  width: int = 1920, out_dir: str | Path | None = None) -> Sheet:
    """One row per frame: render A, render B, and ``|A - B|`` times ``amplify``.

    ``values`` is the mean absolute difference per frame (0..255, RGB, measured on the tiles
    after alpha is drawn over the checkerboard). B is scaled to A's tile size.
    """
    ia, ib = _info(path_a), _info(path_b)
    total = min(ia["frames"], ib["frames"])
    keep, skipped = _in_range(list(frames), total)
    if not keep:
        raise SheetError(Problem("no_frames", str(path_a), f"none of the frames is in both files ({total} frames)",
                                 f"Pass frame numbers from 0 to {total - 1}."))
    tile = _tile_size((ia["width"], ia["height"]), 3, len(keep), width, _label_h)
    ga, gb = _grab(path_a, keep, tile), _grab(path_b, keep, tile)
    rows, values = [], []
    for f in keep:
        a, b = ga.get(f), gb.get(f)
        d = _diff(a, b) if a is not None and b is not None else np.zeros((tile[1], tile[0], 3), np.int16)
        mean = round(float(d.mean()), 2)
        values.append(mean)
        diff_img = Image.fromarray(np.clip(d * float(amplify), 0, 255).astype(np.uint8), "RGB").convert("RGBA")
        rows.append([(a, f"{f} A {Path(path_a).stem}", f, "a"), (b, f"{f} B {Path(path_b).stem}", f, "b"),
                     (diff_img, f"{f} diff x{amplify:g} mean {mean:.2f}", f, "diff")])
    base = Path(out_dir) if out_dir else Path(path_a).parent / "sheets"
    out = base / f"{Path(path_a).stem}_vs_{Path(path_b).stem}.compare.png"
    cells = _compose(rows, tile, out)
    worst = max(zip(values, keep))
    summary = f"{len(keep)} frame(s); mean difference (0..255) {values[:12]}; largest {worst[0]} at frame " \
              f"{worst[1]}" + _skipped_note(skipped, total)
    return Sheet(out.as_posix(), keep, summary, cells, values, skipped)


__all__ = ["MAX_SIDE", "Sheet", "SheetError", "beat_sheet", "compare_sheet", "contact_sheet", "cut_sheet",
           "motion_strip", "timecode"]
