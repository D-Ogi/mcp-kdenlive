"""Shared parts of the row scripts (``live_effects.py``, ``live_mixes.py`` ...): not a live script itself.

A row script registers one function per check with ``Steps.add(rows, name)``; the function returns
``(ok, detail)``. ``Steps.run()`` runs them in order, prints one ``PASS``/``FAIL`` line per step that names
its LIVE_TEST.md rows (``live_all.py`` reads them into ``live-results.md``), and returns the exit code.
A step that raises fails with the last lines of the traceback; the run goes on with the next step.
Every step can fail: there are no INFO-only checks.

``LIVE_FAKE=1`` runs a script against ``tests/fake_kdenlive.py`` (``live_smoke.connect``); steps on
calls the fake does not model fail there with the missing method.
"""

from __future__ import annotations

import argparse
import os
import sys
import traceback
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke as base  # noqa: E402  (sets sys.path for mcp_kdenlive and kdenlive_api)
from live_smoke_av import make_av, tracks  # noqa: E402,F401  (re-exported for the row scripts)

from mcp_kdenlive.edit import apply_edit, describe  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend  # noqa: E402


def said(result) -> str:
    """An apply result in one line: the summary, or the problems with their fix lines."""
    from mcp_kdenlive.edit import format_problems
    return (result.summary if result.ok else format_problems(result.problems)).replace("\n", " | ")


def row_label(rows: tuple[int, ...]) -> str:
    return f"(row {rows[0]})" if len(rows) == 1 else f"(rows {', '.join(str(r) for r in rows)})"


class Steps:
    """The steps of one row script, in the order they were added."""

    def __init__(self) -> None:
        self.steps: list[tuple[tuple[int, ...], str, Callable[[], tuple[bool, str]]]] = []

    def add(self, rows: int | tuple[int, ...], name: str):
        rows_ = (rows,) if isinstance(rows, int) else tuple(rows)

        def register(fn: Callable[[], tuple[bool, str]]):
            self.steps.append((rows_, name, fn))
            return fn
        return register

    def rows(self) -> list[int]:
        return sorted({r for rows, _, _ in self.steps for r in rows})

    def run(self, title: str) -> int:
        failed = 0
        for rows, name, fn in self.steps:
            try:
                ok, detail = fn()
            except Exception:  # noqa: BLE001 - every step reports, the run goes on
                tb = [line.strip() for line in traceback.format_exc().strip().splitlines()]
                ok, detail = False, " | ".join(tb[-3:])  # where it failed and why
            base.step(f"{name} {row_label(rows)}", bool(ok), str(detail)[:600])
            failed += not ok
        total = len(self.steps)
        print(f"{'PASS' if not failed else 'FAIL'}  {title}: {total - failed} of {total} step(s) passed", flush=True)
        return 0 if not failed else 1


class Live:
    """The connection of a row script and helpers its steps share."""

    def __init__(self, name: str, default_work: str) -> None:
        parser = argparse.ArgumentParser(description=f"Live rows: {name}")
        parser.add_argument("--work", default=os.environ.get("LIVE_ROWS_DIR", default_work))
        args = parser.parse_args()
        self.work = Path(args.work)
        self.work.mkdir(parents=True, exist_ok=True)
        self.client, self.backend, self.fps, self.size, self.project = base.connect(self.work, name)
        self.name = name

    def fresh(self) -> KdenliveBackend:
        """A backend that reads the timeline again (as a new session would)."""
        return KdenliveBackend(self.client)

    # Spec tracks are listed bottom first within a kind, and apply does not reorder tracks: a new Kdenlive
    # project keeps A2 at the bottom and A1 above it (A2, A1, V1, V2), so audio is "A2", "A1".
    def apply(self, clips: list[dict], track_ids=("V1", "V2", "A2", "A1"), context: dict | None = None,
              label: str | None = None):
        spec = {"tracks": tracks(*track_ids), "clips": clips}
        return apply_edit(self.backend, spec, self.fps, context, label=label or "apply_edit")

    def clear(self, track_ids=("V1", "V2", "A2", "A1")) -> None:
        """Remove every managed clip and every subtitle (the steps start from an empty timeline). Subtitles are
        not spec clips: one step's imported .ass stayed and drew over the frames of the later steps."""
        apply_edit(self.backend, {"tracks": tracks(*track_ids), "clips": []}, self.fps)
        for sub in self.client.get_subtitles() or []:
            self.client.delete_subtitle(int(sub["id"]))

    def kid(self, clip_id: str):
        return self.backend._kid.get(clip_id)

    def clips(self) -> dict[str, dict]:
        return {c["id"]: c for c in describe(self.fresh())["clips"]}

    def av(self) -> str:
        return make_av(self.work, self.fps, self.size)

    def tone(self, seconds: int = 12) -> str:
        """A 440 Hz sine as a WAV file (no ffmpeg)."""
        import math
        import struct
        import wave
        out = self.work / "tone.wav"
        if not out.exists():
            rate = 48000
            with wave.open(str(out), "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(rate)
                w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                                       for i in range(rate * seconds)))
        return out.as_posix()

    def counter(self, frames: int = 100) -> str:
        """A grey counter video without sound: source frame n has luma 16 + 2n (as the E9 probe),
        so a frame grab tells which source frame is shown (``shown_frame``)."""
        import shutil
        import subprocess
        out = self.work / f"counter_{frames}.mp4"
        if not out.exists():
            ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
            subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"nullsrc=s={self.size[0]}x{self.size[1]}:r={self.fps}:d={frames / self.fps},"
                            "geq=lum='16+2*N':cb=128:cr=128", "-an", "-c:v", "libx264", "-qp", "0",
                            "-pix_fmt", "yuv420p", str(out)], check=True, stdin=subprocess.DEVNULL)
        return out.as_posix()

    def shown_frames(self, spec: dict, frame: int, name: str) -> tuple[int | None, int]:
        """The counter frame (``counter``) Kdenlive shows at ``frame`` and the one the melt preview shows."""
        import numpy as np
        from PIL import Image

        from mcp_kdenlive.preview import render_frames
        folder = self.work / "frames" / name
        folder.mkdir(parents=True, exist_ok=True)
        got = self.client.render_timeline_frame(frame, 480, 270, (folder / f"kdenlive_{frame:05d}.jpg").as_posix())
        melt = render_frames(dict(spec, frame_size=list(self.size)), [frame], folder, self.fps,
                             frame_size=self.size).paths[frame]

        def number(path) -> int:
            a = np.asarray(Image.open(path).convert("L"), dtype=float)
            h, w = a.shape
            luma = float(np.median(a[h // 4:3 * h // 4, w // 4:3 * w // 4]))  # full range: (Y - 16) * 255 / 219
            return int(round(luma * 219 / 255 / 2))
        kd = number(got) if got and Path(str(got)).is_file() else None
        return kd, number(melt)

    def solid(self, name: str, colour: str, seconds: float = 8) -> str:
        """A colour video without sound, made with ffmpeg once."""
        import shutil
        import subprocess
        out = self.work / f"{name}.mp4"
        if not out.exists():
            ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
            subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"color=c={colour}:s={self.size[0]}x{self.size[1]}:r={self.fps}:d={seconds}", "-an",
                            "-pix_fmt", "yuv420p", str(out)], check=True, stdin=subprocess.DEVNULL)
        return out.as_posix()

    def frame_difference(self, spec: dict, frame: int, name: str, size: tuple[int, int] = (480, 270),
                         context: dict | None = None, subtitles: list[str] | None = None) -> tuple[float, str]:
        """The largest mean absolute luma difference (0 to 255) of a 16 x 9 grid of blocks between Kdenlive's
        frame (``render_timeline_frame``) and the melt preview of ``spec`` at ``frame``, both at ``size``."""
        import numpy as np
        from PIL import Image

        from mcp_kdenlive.preview import render_frames
        folder = self.work / "frames" / name
        folder.mkdir(parents=True, exist_ok=True)
        grab = folder / f"kdenlive_{frame:05d}.jpg"
        got = self.client.render_timeline_frame(frame, size[0], size[1], grab.as_posix())
        if not got or not Path(str(got)).is_file():
            return 255.0, f"render_timeline_frame gave {got!r}"
        spec = dict(spec, frame_size=list(self.size))
        melt = render_frames(spec, [frame], folder, self.fps, context=context, frame_size=self.size,
                             subtitles=subtitles).paths[frame]
        a = np.asarray(Image.open(got).convert("L").resize(size), dtype=float)
        b = np.asarray(Image.open(melt).convert("L").resize(size), dtype=float)
        d = np.abs(a - b)
        bh, bw = size[1] // 9, size[0] // 16  # 16 x 9 blocks: a missing title shows in its block, not in the mean
        blocks = d[:bh * 9, :bw * 16].reshape(9, bh, 16, bw).mean(axis=(1, 3))
        worst = float(blocks.max())
        return worst, (f"luma difference at frame {frame}: worst block {worst:.1f}, mean {float(d.mean()):.1f} "
                       f"({grab.name} against {Path(melt).name})")


__all__ = ["Live", "Steps", "make_av", "row_label", "said", "tracks"]
