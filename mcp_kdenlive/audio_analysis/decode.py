"""Decoding through the ffmpeg and ffprobe programs.

Rules implemented here:

- ``ffmpeg`` and ``ffprobe`` are taken from PATH; a missing program raises
  ``ToolMissingError`` with the program name.
- ``decode_mono`` returns 32-bit float samples (``array('f')``) through a pipe, never a
  temporary file. Channels are averaged to mono. ``rate=None`` keeps the file's own rate.
- The input file is only read.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from array import array
from pathlib import Path


class ToolMissingError(RuntimeError):
    """ffmpeg or ffprobe is not on PATH."""


def tool(name: str) -> str:
    """Full path of ``ffmpeg`` or ``ffprobe`` from PATH."""
    found = shutil.which(name)
    if not found:
        raise ToolMissingError(f"{name} not found on PATH; install FFmpeg or add its bin folder to PATH")
    return found


def run_ffmpeg(args: list[str], timeout: float = 600) -> subprocess.CompletedProcess:
    """Run ffmpeg with ``args``; stdout as bytes, stderr as text. Raise on a non-zero exit."""
    proc = subprocess.run([tool("ffmpeg"), "-hide_banner", "-nostdin", *args], capture_output=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip().splitlines()[-3:]
        raise RuntimeError("ffmpeg failed: " + " | ".join(err))
    return proc


def probe(path: str | Path) -> dict:
    """``{"duration": seconds, "sample_rate": int, "channels": int}`` of the first audio stream."""
    proc = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "a:0",
                           "-show_entries", "stream=sample_rate,channels:format=duration", "-of", "json", str(path)],
                          capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise RuntimeError(f"ffprobe failed on {path}: {proc.stderr.decode('utf-8', errors='replace').strip()}")
    data = json.loads(proc.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"{path} has no audio stream")
    return {"duration": float(data.get("format", {}).get("duration", 0.0)),
            "sample_rate": int(streams[0]["sample_rate"]), "channels": int(streams[0]["channels"])}


def decode_mono(path: str | Path, rate: int | None = 11025) -> tuple[array, int]:
    """Return ``(samples, rate)``: mono float samples in -1..1 at ``rate`` Hz (file rate if None)."""
    if rate is None:
        rate = probe(path)["sample_rate"]
    proc = run_ffmpeg(["-v", "error", "-i", str(path), "-map", "a:0", "-ac", "1", "-ar", str(rate),
                       "-f", "f32le", "-acodec", "pcm_f32le", "-"])
    samples = array("f")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 4 * 4])
    if sys.byteorder != "little":
        samples.byteswap()
    return samples, rate
