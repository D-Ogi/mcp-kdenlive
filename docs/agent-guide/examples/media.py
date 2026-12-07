"""Small media files for the examples, made once per folder: footage, footage with sound, a tone,
a click track and pictures. Footage needs ffmpeg (``FFMPEG`` or on PATH)."""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import wave
from pathlib import Path

FPS = 25
SIZE = (1920, 1080)


def tracks(*ids: str) -> list[dict]:
    """Tracks bottom first; an id that starts with A is an audio track."""
    return [{"id": t, "kind": "audio" if t.startswith("A") else "video"} for t in ids]


def _ffmpeg() -> str:
    found = os.environ.get("FFMPEG") or shutil.which("ffmpeg")
    if not found:
        raise RuntimeError("the examples with footage need ffmpeg: put it on PATH or set FFMPEG")
    return found


def _run(args: list[str]) -> None:
    subprocess.run([_ffmpeg(), "-v", "error", "-y", *args], check=True, stdin=subprocess.DEVNULL)


def footage(out: Path, name: str = "shot", seconds: float = 6, pattern: str = "testsrc2") -> str:
    """A 640 x 360 video without sound (``testsrc2``, ``smptebars`` or ``mandelbrot``)."""
    path = Path(out) / f"{name}.mp4"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _run(["-f", "lavfi", "-i", f"{pattern}=s=640x360:r={FPS}:d={seconds}", "-an", "-pix_fmt", "yuv420p",
              str(path)])
    return path.as_posix()


def footage_with_sound(out: Path, name: str = "talk", seconds: float = 6) -> str:
    """A 640 x 360 video with a 330 Hz sine."""
    path = Path(out) / f"{name}.mp4"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        _run(["-f", "lavfi", "-i", f"testsrc2=s=640x360:r={FPS}:d={seconds}", "-f", "lavfi", "-i",
              f"sine=frequency=330:duration={seconds}", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac",
              str(path)])
    return path.as_posix()


def _wav(path: Path, samples: list[float], rate: int = 48000) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(max(-1.0, min(1.0, s)) * 32000)) for s in samples))
    return path.as_posix()


def tone(out: Path, name: str = "tone", seconds: float = 6, level: float = 0.25) -> str:
    """A 440 Hz sine as a WAV file."""
    path = Path(out) / f"{name}.wav"
    if not path.exists():
        rate = 48000
        _wav(path, [level * math.sin(2 * math.pi * 440 * i / rate) for i in range(int(rate * seconds))], rate)
    return path.as_posix()


def clicks(out: Path, bpm: float = 120, seconds: float = 16, name: str = "clicks") -> str:
    """A click on every beat (a decaying 1 kHz burst of 40 ms), the first one at 0 s."""
    path = Path(out) / f"{name}_{bpm:g}.wav"
    if not path.exists():
        rate = 48000
        period = 60.0 / bpm
        samples = []
        for i in range(int(rate * seconds)):
            t = (i / rate) % period
            samples.append(0.8 * math.exp(-t * 60) * math.sin(2 * math.pi * 1000 * t) if t < 0.04 else 0.0)
        _wav(path, samples, rate)
    return path.as_posix()


def hit(out: Path, name: str = "hit") -> str:
    """A sound effect whose peak is 0.2 s after its start."""
    path = Path(out) / f"{name}.wav"
    if not path.exists():
        rate = 48000
        samples = []
        for i in range(int(rate * 0.8)):
            t = i / rate
            env = (t / 0.2) ** 2 if t < 0.2 else math.exp(-(t - 0.2) * 12)
            samples.append(0.9 * env * math.sin(2 * math.pi * 180 * t))
        _wav(path, samples, rate)
    return path.as_posix()


def picture(out: Path, name: str = "still", size: tuple[int, int] = (1600, 900), colour: str = "#2b5d8a",
            stripes: bool = True) -> str:
    """A PNG picture: a colour with lighter stripes, so motion shows."""
    from PIL import Image, ImageDraw
    path = Path(out) / f"{name}.png"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        im = Image.new("RGBA", size, colour)
        if stripes:
            draw = ImageDraw.Draw(im)
            for x in range(0, size[0], 80):
                draw.rectangle([x, 0, x + 20, size[1]], fill="#e0e0e0")
        im.save(path)
    return path.as_posix()


def bar(out: Path, name: str, box: tuple[int, int, int, int], colour: str) -> str:
    """A PNG of the frame size, transparent except a bar at ``box`` (x, y, w, h): a picture clip is
    scaled to fit the frame, so a bar picture of the bar's own size would fill the frame's width."""
    from PIL import Image, ImageDraw
    path = Path(out) / f"{name}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", SIZE, (0, 0, 0, 0))
    x, y, w, h = box
    ImageDraw.Draw(im).rectangle([x, y, x + w - 1, y + h - 1], fill=colour)
    im.save(path)
    return path.as_posix()


def ink_box(png: str | Path, keep) -> tuple[int, int, int, int] | None:
    """(left, top, right, bottom) of the pixels of ``png`` for which ``keep(r, g, b)`` is true, or None."""
    import numpy as np
    from PIL import Image
    a = np.asarray(Image.open(png).convert("RGB")).astype(int)
    ys, xs = np.nonzero(keep(a[..., 0], a[..., 1], a[..., 2]))
    return (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())) if len(xs) else None


__all__ = ["FPS", "SIZE", "bar", "clicks", "footage", "footage_with_sound", "hit", "ink_box", "picture", "tone",
           "tracks"]
