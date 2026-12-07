"""Frames, a video and sheets of an edit spec through melt, and a comparison with Kdenlive's render."""

from __future__ import annotations

import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import Problem
from ..melt_paths import log_run, melt_output, run_folder
from .mlt import Preview, spec_to_mlt


def _melt_exe(melt: str | Path | None = None) -> Path:
    from ..vector.render import _melt
    return _melt(melt)


def _tail(text: str | bytes | None, n: int = 600) -> str:
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    return (text or "").strip()[-n:] or "(no stderr)"


def _run(args: list[str], melt: Path, timeout: float) -> None:
    """Run melt; a failure or a timeout raises RuntimeError with the exit code, the seconds and stderr."""
    import time
    env = dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ.get("PATH", ""))
    t0 = time.perf_counter()
    cmd = [str(melt), *args]
    try:
        r = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        log_run(cmd, None, exc.stderr, time.perf_counter() - t0)
        raise RuntimeError(f"melt timed out after {time.perf_counter() - t0:.1f} s (limit {timeout:g} s, "
                           f"stopped, no exit code): {_tail(exc.stderr)}") from None
    log_run(cmd, r.returncode, r.stderr, time.perf_counter() - t0)
    if r.returncode != 0:
        raise RuntimeError(f"melt failed (exit code {r.returncode}, after {time.perf_counter() - t0:.1f} s): "
                           f"{_tail(r.stderr)}")


# The image format the filters run in, given to every melt render. Without it the format of a frame
# depended on which of two threads came first (MLT on Windows starts the consumer's read-ahead
# thread before the avformat consumer, mlt_consumer.c ``#ifdef _WIN32`` in mlt_consumer_start; the
# read-ahead thread reads ``mlt_image_format`` once, and avformat sets it to ``rgb`` for PNG output
# a moment later). Usually the read-ahead thread came first and rendered in yuv422; on a loaded
# machine, now and then, avformat did and the frame was rendered in rgb: a fade at half drew luma 24
# in place of 14 (44 of 720 renders beside a full test run). yuv422 is the format of the usual case.
IMAGE_FORMAT = "mlt_image_format=yuv422"


def _threads(preview: Preview) -> str:
    """``real_time`` for a whole render: one thread for a spec with a placebo shader, else two."""
    text = Path(preview.path).read_text(encoding="utf-8", errors="replace")
    return "real_time=-1" if "placebo.shader" in text else "real_time=-2"


def _scaled(size: tuple[int, int], scale: float, step: int = 2) -> tuple[int, int]:
    """``size`` times ``scale``, each side a multiple of ``step`` (libx264 in melt needs 4)."""
    return tuple(max(step, int(size[i] * scale / step + 0.5) * step) for i in (0, 1))  # type: ignore[return-value]


def _work(out_dir: str | Path | None) -> Path:
    folder = Path(out_dir) if out_dir else Path(tempfile.gettempdir()) / "mcp_kdenlive_preview"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


@dataclass
class Frames:
    """PNG paths by frame number, the preview behind them and the seconds the render took."""

    paths: dict[int, str]
    preview: Preview
    seconds: float


def render_frames(spec: dict, frames: list[int], out_dir: str | Path | None, fps: float,
                  context: dict | None = None, frame_size: tuple[int, int] | None = None, scale: float = 1.0,
                  sources: dict[str, str] | None = None, subtitles: list[str] | None = None,
                  melt: str | Path | None = None, workers: int = 4, timeout: float = 120) -> Frames:
    """PNG files of the given frames of ``spec`` (``frame_00042.png``), one melt run per frame.

    The MLT XML and the cards of missing sources live in a run folder of the toolset's work
    folder (``melt_paths``) and are removed afterwards; only the PNG files stay."""
    import time
    folder = _work(out_dir)
    t0 = time.perf_counter()
    with run_folder(out_dir) as run:
        preview = spec_to_mlt(spec, fps, frame_size, context, sources, run / "preview.mlt", subtitles)
        paths = _frames(preview, frames, folder, scale, _melt_exe(melt), workers, timeout)
    return Frames(paths, preview, time.perf_counter() - t0)


def _frames(preview: Preview, frames: list[int], folder: Path, scale: float, exe: Path, workers: int,
            timeout: float) -> dict[int, str]:
    w, h = _scaled(preview.frame_size, scale)
    wanted = sorted({int(f) for f in frames if 0 <= int(f) < preview.frames})
    mlt = Path(preview.path).as_posix()

    def one(f: int) -> tuple[int, str]:
        png = folder / f"frame_{f:05d}.png"
        # at the profile size: a consumer width/height goes through YUV (red 255 -> 233)
        with melt_output(png) as target:
            _run([mlt, f"in={f}", f"out={f}", "-consumer", f"avformat:{target}", "vcodec=png",
                  "update=1", IMAGE_FORMAT], exe, timeout)
        if (w, h) != tuple(preview.frame_size):
            from PIL import Image
            Image.open(png).resize((w, h), Image.Resampling.LANCZOS).save(png)
        return f, str(png)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        return dict(pool.map(one, wanted))


def render_video(spec: dict, path: str | Path, fps: float, context: dict | None = None,
                 frame_size: tuple[int, int] | None = None, scale: float = 0.5, sources: dict[str, str] | None = None,
                 subtitles: list[str] | None = None, melt: str | Path | None = None, timeout: float = 900) -> Preview:
    """An H.264 file of the whole spec at ``scale`` of the frame size, every frame rendered.

    Two render threads (``real_time=-2``), one (``-1``) when the spec has a shader: with two, melt
    crashed now and then on a spec with a shader (placebo, Vulkan) on a loaded machine, 7 of 160
    renders, against 0 of 160 with one; without a shader one thread takes twice as long."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with run_folder(path.parent) as run:
        preview = spec_to_mlt(spec, fps, frame_size, context, sources, run / "preview.mlt", subtitles)
        w, h = _scaled(preview.frame_size, scale, 4)
        with melt_output(path) as target:
            _run([Path(preview.path).as_posix(), "-consumer", f"avformat:{target}", "vcodec=libx264",
                  "preset=veryfast", "crf=23", "acodec=aac", "pix_fmt=yuv420p", f"width={w}", f"height={h}",
                  "sample_aspect_num=1", "sample_aspect_den=1", _threads(preview), IMAGE_FORMAT],
                 _melt_exe(melt), timeout)
    return preview


@dataclass
class SpecSheet:
    """The preview video and the sheets made from it."""

    video: str
    contact: str
    cuts: str | None
    beats: str | None
    summary: str
    cards: list[str] = field(default_factory=list)
    frames: list[int] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)


def landing_frames(spec: dict, fps: float, context: dict | None = None,
                   frame_size: tuple[int, int] | None = None) -> list[int]:
    """The timeline frame where each clip's first move ends (an entrance lands): the second key of
    each motion track, on the clip's last frame at the latest."""
    from ..edit import normalize
    doc = normalize(spec, fps, context, frame_size)
    out = set()
    for c in doc["clips"]:
        for t in c.get("animate") or []:
            keys = t.get("keyframes") or []
            if len(keys) >= 2 and t.get("property") not in ("volume", "speed"):
                out.add(c["start"] + min(int(keys[1]["at"]), c["duration"] - 1))
    return sorted(out)


def spec_sheet(spec: dict, out_dir: str | Path, fps: float, context: dict | None = None,
               frame_size: tuple[int, int] | None = None, scale: float = 0.5, count: int = 12,
               beats: list[int] | None = None, sources: dict[str, str] | None = None,
               subtitles: list[str] | None = None, melt: str | Path | None = None, frames: list[int] | None = None,
               at: list | None = None) -> SpecSheet:
    """Render the preview video, then a contact sheet, a cut sheet and (with ``beats`` and a
    ``bpm`` in ``context``) a beat sheet from it (``checks.sheets``).

    The contact sheet shows ``frames`` (timeline frames) and ``at`` (positions such as ``"beat:4"``,
    ``"marker:drop"``, ``"after:intro+5"``) when either is given. Otherwise it shows ``count``
    evenly spaced frames plus the frame where each entrance lands (``landing_frames``), so a short
    moment between two even tiles is not missed. Positions that do not resolve are ``problems``, and
    so are pictures the transform draws faded or not at all (``thin_picture``, ``preview.pictures``):
    that comes from MLT's qtblend, not from the preview's size (Kdenlive's Transform is the same filter)."""
    from ..checks.sheets import SheetError, beat_sheet, contact_sheet, cut_sheet
    folder = _work(out_dir)
    video = folder / "preview.mp4"
    preview = render_video(spec, video, fps, context, frame_size, scale, sources, subtitles, melt)
    width = _scaled(preview.frame_size, scale)[0] * 2
    problems: list[Problem] = []
    if frames is not None or at is not None:
        from ..edit.positions import position_frames
        chosen, problems = position_frames(list(at or []), fps, context, spec)
        wanted = sorted(set(int(f) for f in (frames or [])) | set(chosen))
    else:
        total = max(1, preview.frames)
        n = max(1, min(int(count), total))
        even = {round(i * (total - 1) / max(1, n - 1)) for i in range(n)}
        wanted = sorted(even | {f for f in landing_frames(spec, fps, context, frame_size) if f < total})
    contact = contact_sheet(video, frames=wanted or [0], width=width, out_dir=folder)
    try:
        cuts = cut_sheet(video, spec, fps, context, width=width, out_dir=folder).path
    except SheetError:
        cuts = None
    beat = None
    if beats and context and "bpm" in context:
        beat = beat_sheet(video, context, fps, beats, width=width, out_dir=folder).path
    summary = (f"Preview of {preview.frames} frames ({preview.frames / fps:.2f} s) at {scale:g} size; an estimate, "
               "Kdenlive's render is the film.")
    if preview.cards:
        summary += f" {len(preview.cards)} clip(s) shown as cards (source missing): {', '.join(preview.cards[:8])}."
    from .pictures import thin_pictures
    thin = thin_pictures(spec, fps, context, frame_size)
    if thin:
        summary += (f" {len(thin)} thin picture(s) the transform draws faded or not at all (probably in "
                    f"Kdenlive too): {', '.join(p.where for p in thin[:8])} (see problems).")
        problems = problems + thin
    return SpecSheet(str(video), str(contact.path), str(cuts) if cuts else None, str(beat) if beat else None,
                     summary, preview.cards, list(contact.frames), problems)


@dataclass
class Comparison:
    """Mean absolute difference (0..255) per compared frame between preview and Kdenlive render.

    ``boxes``: per frame, the cell of a 16 x 9 grid that differs most, as ``(x, y, w, h)`` in
    render pixels and its mean difference (a grid cell, not a threshold box, so that H.264 noise
    does not spread it). ``worst_box`` is that cell on the worst frame; ``heatmap`` a PNG of the
    worst frame: preview, render and the difference side by side."""

    frames: dict[int, float]
    mean: float
    worst: tuple[int, float]
    summary: str
    problems: list[Problem] = field(default_factory=list)
    boxes: dict[int, tuple[tuple[int, int, int, int], float]] = field(default_factory=dict)
    worst_box: tuple[int, int, int, int] | None = None
    heatmap: str | None = None


GRID = (16, 9)


def worst_cell(diff, grid: tuple[int, int] = GRID) -> tuple[tuple[int, int, int, int], float]:
    """The grid cell of a difference image (H x W, 0..255) with the largest mean."""
    h, w = diff.shape[:2]
    best = ((0, 0, w, h), -1.0)
    for j in range(grid[1]):
        for i in range(grid[0]):
            x0, x1 = i * w // grid[0], (i + 1) * w // grid[0]
            y0, y1 = j * h // grid[1], (j + 1) * h // grid[1]
            if x1 > x0 and y1 > y0:
                m = float(diff[y0:y1, x0:x1].mean())
                if m > best[1]:
                    best = ((x0, y0, x1 - x0, y1 - y0), round(m, 2))
    return best


def compare_with_render(spec: dict, kdenlive_render_path: str | Path, fps: float, frames: list[int] | None = None,
                        context: dict | None = None, frame_size: tuple[int, int] | None = None, count: int = 12,
                        sources: dict[str, str] | None = None, out_dir: str | Path | None = None,
                        melt: str | Path | None = None) -> Comparison:
    """How close the preview is to a file Kdenlive rendered: per-frame mean absolute difference
    at the render's size (``frames`` default: ``count`` evenly spaced)."""
    import numpy as np
    from PIL import Image

    from ..checks.sheets import _grab, _info
    info = _info(kdenlive_render_path)
    total = info["frames"]
    if frames is None:
        frames = sorted({round(i * (total - 1) / max(1, count - 1)) for i in range(count)})
    size = (int(info["width"]), int(info["height"]))
    folder = _work(out_dir)
    pre = render_frames(spec, frames, folder, fps, context, frame_size, sources=sources, melt=melt)
    theirs = _grab(kdenlive_render_path, list(pre.paths), size)
    diffs, boxes, pairs = {}, {}, {}
    for f, png in pre.paths.items():
        a = np.asarray(Image.open(png).convert("RGB").resize(size)).astype(float)
        b = np.asarray(theirs[f].convert("RGB")).astype(float) if f in theirs else None
        if b is not None:
            d = np.abs(a - b).mean(axis=2)
            diffs[f] = round(float(d.mean()), 2)
            boxes[f] = worst_cell(d)
            pairs[f] = (a, b, d)
    if not diffs:
        p = Problem("no_frames", str(kdenlive_render_path), "no frame could be compared",
                    "Pass frames inside both the spec and the render.")
        return Comparison({}, 0.0, (0, 0.0), "Nothing compared.", [p])
    worst = max(diffs.items(), key=lambda kv: kv[1])
    mean = round(sum(diffs.values()) / len(diffs), 2)
    (x, y, w, h), cell = boxes[worst[0]]
    a, b, d = pairs[worst[0]]
    heat = folder / f"compare_{worst[0]}.png"
    strip = np.concatenate([a, b, np.repeat(np.clip(d * 4, 0, 255)[:, :, None], 3, axis=2)], axis=1)
    img = Image.fromarray(strip.astype("uint8"))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(img)
    for k in range(3):
        draw.rectangle((x + k * size[0], y, x + k * size[0] + w - 1, y + h - 1), outline=(255, 255, 0))
    img.save(heat)
    return Comparison(diffs, mean, worst, f"{len(diffs)} frame(s): mean difference {mean} of 255, worst {worst[1]} "
                      f"at frame {worst[0]}, most in the box x {x} y {y} w {w} h {h} (mean {cell}); "
                      f"side by side: {heat}.", [], boxes, (x, y, w, h), str(heat))
