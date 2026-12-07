"""ffprobe / ffmpeg checks for external media files: frame count, alpha, pixel format."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path


def probe(path: str | Path) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=codec_name,pix_fmt,width,height,nb_read_frames,r_frame_rate",
         "-of", "json", str(path)], check=True, capture_output=True, text=True).stdout
    s = json.loads(out)["streams"][0]
    return {"codec": s["codec_name"], "pix_fmt": s["pix_fmt"], "width": s["width"], "height": s["height"],
            "frames": int(s["nb_read_frames"]), "rate": s["r_frame_rate"]}


def has_alpha_pixfmt(pix_fmt: str) -> bool:
    return any(k in pix_fmt for k in ("yuva", "rgba", "bgra", "argb", "abgr", "gbrap", "ya"))


def alpha_at(path: str | Path, x: int, y: int, frame: int = 0) -> int:
    """Alpha value (0-255) of one pixel of one frame, decoded by ffmpeg to raw RGBA."""
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-vf", f"select=eq(n\\,{frame}),crop=1:1:{x}:{y}",
         "-frames:v", "1", "-pix_fmt", "rgba", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
    if len(raw) != 4:
        raise RuntimeError(f"expected 4 bytes (RGBA), got {len(raw)}")
    return raw[3]
