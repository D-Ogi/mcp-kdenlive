"""Render a vector file through melt and read pixels back; place it in an edit spec as a clip."""

from __future__ import annotations

import json
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np

from ..edit.spec import Problem
from ..shaders.shadertoy import DEFAULT_MELT
from .lottie import write

VECTOR_EXTENSIONS = (".json", ".rawr", ".svg")


@dataclass
class RenderCheck:
    """Frames rendered by melt's glaxnimate producer as RGBA arrays (straight alpha).

    ``images``: ``{frame: array (h, w, 4) uint8}``. ``problems``: melt missing, render failed,
    or a requested frame past the end. ``sample(frame, x, y)`` gives ``(r, g, b, a)``;
    ``box(frame)`` the box ``(x, y, w, h)`` of pixels with alpha above 128 (None when empty).
    """

    path: str
    size: tuple[int, int]
    images: dict[int, np.ndarray] = field(default_factory=dict)
    problems: list[Problem] = field(default_factory=list)

    def sample(self, frame: int, x: float, y: float) -> tuple[int, int, int, int]:
        img = self.images[frame]
        return tuple(int(v) for v in img[int(y), int(x)])

    def box(self, frame: int, threshold: int = 128) -> tuple[int, int, int, int] | None:
        on = self.images[frame][..., 3] > threshold
        if not on.any():
            return None
        ys, xs = np.nonzero(on)
        return (int(xs.min()), int(ys.min()), int(xs.max() - xs.min() + 1), int(ys.max() - ys.min() + 1))

    def alpha_outside(self, frame: int, box: tuple[float, float, float, float]) -> int:
        """Largest alpha outside ``box`` (x, y, w, h): 0 when nothing is drawn outside it."""
        a = self.images[frame][..., 3].copy()
        x, y, w, h = box
        a[max(0, int(y)):max(0, int(np.ceil(y + h))), max(0, int(x)):max(0, int(np.ceil(x + w)))] = 0
        return int(a.max())


def _melt(melt: str | Path | None) -> Path:
    return Path(melt or os.environ.get("MELT_BIN", DEFAULT_MELT))


def render_check(path: str | Path, frames: list[int], melt: str | Path | None = None,
                 work_dir: str | Path | None = None, timeout: float = 300) -> RenderCheck:
    """Render a Lottie ``.json`` file with melt at its own size and rate; keep ``frames``.

    melt reads the file through an MLT XML file and renders PNG in MOV with alpha into a run
    folder of the toolset's work folder (``work_dir``, default ``melt_paths.work_dir()``); the
    frames are read with ffmpeg and the run folder is removed. Nothing is written beside the file.
    """
    from ..checks.sheets import SheetError, _grab

    path = Path(path)
    exe = _melt(melt)
    check = RenderCheck(path.as_posix(), (0, 0))
    if not exe.exists():
        check.problems.append(Problem("melt_missing", "melt", f"melt is not at {exe}",
                                      "Set MELT_BIN to a melt.exe that has the glaxnimate producer."))
        return check
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
        w, h, fr, op = int(doc["w"]), int(doc["h"]), float(doc["fr"]), int(doc["op"])
    except (OSError, ValueError, KeyError) as exc:
        check.problems.append(Problem("unreadable", str(path), f"{path} is not a readable Lottie file: {exc}",
                                      "Write the file with vector.write(scene, path) and pass that path."))
        return check
    check.size = (w, h)
    num, den = (int(round(fr * 1000)), 1000) if fr != int(fr) else (int(fr), 1)
    env = dict(os.environ, PATH=str(exe.parent) + os.pathsep + os.environ.get("PATH", ""))
    from xml.sax.saxutils import escape

    from ..melt_paths import run_folder
    keep = [f for f in frames if 0 <= f < op]
    for f in frames:
        if f not in keep:
            check.problems.append(Problem("frame_outside", str(f), f"frame {f} is outside 0..{op - 1}",
                                          f"Ask for frames from 0 to {op - 1}."))
    with run_folder(work_dir) as run:
        mlt = run / "vector.mlt"
        mlt.write_text(
            f'<?xml version="1.0" encoding="utf-8"?>\n<mlt LC_NUMERIC="C" producer="v">'
            f'<profile width="{w}" height="{h}" frame_rate_num="{num}" frame_rate_den="{den}" progressive="1" '
            f'sample_aspect_num="1" sample_aspect_den="1" display_aspect_num="{w}" display_aspect_den="{h}" '
            f'colorspace="709"/><producer id="v" in="0" out="{op - 1}">'
            f'<property name="mlt_service">glaxnimate</property>'
            f'<property name="resource">{escape(path.resolve().as_posix())}</property></producer></mlt>\n',
            encoding="utf-8")
        out = run / "vector.mov"
        cmd = [str(exe), mlt.as_posix(), "-consumer", f"avformat:{out.as_posix()}", "vcodec=png", "pix_fmt=rgba",
               "mlt_image_format=rgba", "an=1"]
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(cmd, env=env, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL)
            code, raw = proc.returncode, proc.stdout + proc.stderr
        except subprocess.TimeoutExpired as exc:
            code, raw = None, (exc.stdout or b"") + (exc.stderr or b"")
        from ..melt_paths import log_run
        log_run(cmd, code, raw, time.perf_counter() - t0)
        if code != 0 or not out.exists():
            log = raw.decode("utf-8", "replace").strip()[-300:] or "(no output)"
            how = f"timed out, limit {timeout:g} s" if code is None else f"exit code {code}"
            check.problems.append(Problem(
                "render_failed", str(path),
                f"melt could not render {path.name} ({how}, after {time.perf_counter() - t0:.1f} s): {log}",
                "Check the file with check_vector and that melt has the glaxnimate producer."))
            return check
        try:
            grabbed = _grab(out, keep, (w, h))
        except SheetError as exc:
            check.problems.append(exc.problem)
            return check
    check.images = {f: np.asarray(img) for f, img in grabbed.items()}
    return check


def vector_clip(scene: dict, clip_id: str, track: str, start: Any, out_dir: str | Path, fps: float | None = None,
                frame_size: tuple[int, int] | None = None, **fields: Any) -> dict:
    """Write ``<out_dir>/<clip_id>.json`` and return the edit-spec clip for it.

    ``duration`` is the scene length in project frames (``fps``; default the scene's rate) and
    ``content`` is the drawing's box at rest as ``{"w", "h", "anchor"}``, so ``staysInFrame``
    checks the shapes, not the full frame. The producer scales a scene to fit the project
    frame, so with ``frame_size`` (the project size) the box is scaled the same way (a scene of
    another aspect is assumed centred: GUESS, measured only with the same aspect). Write the
    file where the project can keep it (next to the project file). Extra keyword fields (``animate``, ``x``, ...) are
    copied into the clip. Raise ``VectorError`` on problems in the scene.
    """
    vf = write(scene, Path(out_dir) / f"{clip_id}.json")
    project_fps = float(fps or vf.fps)
    frames = vf.duration if project_fps == vf.fps else round(vf.duration / vf.fps * project_fps)
    content = vf.content
    sw, sh = scene["size"]
    if frame_size and tuple(frame_size) != (sw, sh):
        fw, fh = frame_size
        k = min(fw / sw, fh / sh)
        ox, oy = (fw - sw * k) / 2, (fh - sh * k) / 2
        ax, ay = content["anchor"]
        content = {"w": round(content["w"] * k, 1), "h": round(content["h"] * k, 1),
                   "anchor": [round((ox + ax * sw * k) / fw, 4), round((oy + ay * sh * k) / fh, 4)]}
    clip = {"id": clip_id, "source": vf.path, "track": track, "start": start, "duration": frames,
            "content": content}
    clip.update(fields)
    return clip


def is_vector_source(source: str) -> bool:
    """True for a file the glaxnimate producer reads (``.json``, ``.rawr``, ``.svg``)."""
    return str(source).lower().endswith(VECTOR_EXTENSIONS)

