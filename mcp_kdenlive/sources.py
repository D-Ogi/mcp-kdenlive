"""The source index: facts about media files, read once per file (Z1; E17 h).

``index(paths, fps)`` gives per file the streams (video size, rate, codec, pixel format; sound rate,
channels, codec), the length in frames at ``fps`` (the file's own rate when ``fps`` is None), the shots
(cuts found by decoding the file with ffmpeg) and one contact sheet: the first frame of each shot, each
tile labelled ``shot n  frame  timecode``. In an edit spec, ``"in": "shot:3"`` starts a clip on the first
frame of shot 3 of its source (``shot_start``).

Three layers share one cache, so a check never pays for more than it asks:

- the probe (one ffprobe run: streams and the container duration). ``source_length``, which
  ``validate``, the offline apply (``MemoryBackend``) and ``preflight`` call, reads only this;
- the shots: decoded once, when ``"in": "shot:n"`` or ``index`` first asks;
- the sheet: drawn only by ``index`` (and the MCP tool ``index_sources``).

The cache is kept in memory and as one JSON file per source in the cache folder:
``MCP_KDENLIVE_SOURCE_CACHE``, else ``sources`` in the toolset's work folder (``melt_paths.work_dir``,
a temp folder unless ``MCP_KDENLIVE_WORK_DIR`` names one), never beside the media. A file's entry is
used while its path, modification time and size are the same.

Rules:

- Length: the container duration times ``fps``, rounded down (as before the index).
- A cut is a frame whose mean RGB change from the frame before (both at 64 x 36) is at least
  ``CUT_LEVEL`` (12 of 255) and at least ``CUT_RATIO`` (4) times the median change of the 10 frames
  around it: a flat colour after another flat colour is a cut, a steady pan or noise is not.
  ffmpeg's own scene score was not used: it gives 0.04 for a cut from green to grey.
- Shots count from 0, as beats do: ``shot:0`` is the first shot. A cut time becomes a frame at
  ``fps`` rounded up, so the shot's first frame never shows the last frame of the shot before
  (a 30 fps source in a 25 fps project).
- Stills, titles, vector clips, colours and generators have no length and no shots (``has_length``
  is False). A file that should have a length but cannot be read gives None and a problem.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path
from typing import Any

from .edit.spec import Problem

SCHEMA = 1
CUT_LEVEL = 12.0
CUT_RATIO = 4.0
SHEET_TILES = 48  # at most this many shots on one sheet
_SCHEMES = ("color:", "colour:", "kdenlive:")
_NO_LENGTH = frozenset({".mlt", ".kdenlive"})  # playlists: ffprobe cannot read them; Kdenlive knows
_CACHE: dict[tuple[str, int, int], dict] = {}
_THUMB = (64, 36)


# -- the cache ---------------------------------------------------------------------------------------

def cache_dir() -> Path:
    """The folder of the index's JSON files and sheets (see the module docstring)."""
    if os.environ.get("MCP_KDENLIVE_SOURCE_CACHE"):
        folder = Path(os.environ["MCP_KDENLIVE_SOURCE_CACHE"])
    else:
        from .melt_paths import work_dir
        folder = work_dir() / "sources"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _key(source: str) -> tuple[str, int, int] | None:
    try:
        path = Path(str(source)).resolve()
        st = path.stat()
    except OSError:
        return None
    if not path.is_file():
        return None
    return str(path), st.st_mtime_ns, st.st_size


def _file(key: tuple[str, int, int]) -> Path:
    return cache_dir() / (hashlib.sha1(key[0].encode("utf-8")).hexdigest()[:16] + ".json")


def _record(key: tuple[str, int, int]) -> dict:
    """The cached facts of one file version: memory, then disk, else a new empty record."""
    if key in _CACHE:
        return _CACHE[key]
    rec: dict = {}
    try:
        data = json.loads(_file(key).read_text(encoding="utf-8"))
        if data.get("schema") == SCHEMA and [data.get("path"), data.get("mtime_ns"), data.get("size")] == list(key):
            rec = data
    except (OSError, ValueError):
        pass
    rec.update(schema=SCHEMA, path=key[0], mtime_ns=key[1], size=key[2])
    _CACHE[key] = rec
    return rec


def _save(key: tuple[str, int, int], rec: dict) -> None:
    target = _file(key)
    tmp = target.with_name(f"{target.stem}.{os.getpid()}.tmp")
    try:
        tmp.write_text(json.dumps(rec, sort_keys=True), encoding="utf-8")
        os.replace(tmp, target)
    except OSError:  # a cache that cannot be written only costs time
        tmp.unlink(missing_ok=True)


# -- layer 1: the probe ------------------------------------------------------------------------------

def has_length(source: str) -> bool:
    """True for a video or sound file (by extension): a source whose end a clip can run past."""
    from .edit.validate import source_kind
    text = str(source)
    if not text or text.startswith(_SCHEMES) or Path(text).suffix.lower() in _NO_LENGTH:
        return False
    return source_kind(text) in ("audio", "video")


def _probe_file(path: str) -> dict:
    from .audio_analysis.decode import tool
    proc = subprocess.run([tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", path],
                          capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
    data = json.loads(proc.stdout or b"{}")
    duration = (data.get("format") or {}).get("duration")
    if proc.returncode != 0 or duration is None:
        return {"error": (proc.stderr or b"").decode("utf-8", "replace").strip()[-300:] or "no duration"}
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    return {"seconds": float(duration),
            "video": None if video is None else {
                "width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
                "fps": str(video.get("r_frame_rate") or "0/1"), "codec": video.get("codec_name"),
                "pix_fmt": video.get("pix_fmt")},
            "audio": [{"codec": s.get("codec_name"), "sample_rate": int(s.get("sample_rate") or 0),
                       "channels": int(s.get("channels") or 0)} for s in streams if s.get("codec_type") == "audio"]}


def probe(source: str) -> dict | None:
    """Streams and seconds of a file (layer 1, cached); None when it does not exist or cannot be read."""
    key = _key(source)
    if key is None:
        return None
    rec = _record(key)
    if "probe" not in rec:
        try:
            rec["probe"] = _probe_file(key[0])
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            rec["probe"] = {"error": str(exc)}
        _save(key, rec)
    return None if "error" in rec["probe"] else rec["probe"]


def source_seconds(source: str) -> float | None:
    """The container duration in seconds; None for a source without a length or a file that cannot be read."""
    if not has_length(source):
        return None
    facts = probe(source)
    return None if facts is None else facts["seconds"]


def source_length(source: str, fps: float) -> int | None:
    """Frames of a video or sound file at ``fps`` (the container duration, rounded down); None when unknown."""
    seconds = source_seconds(source)
    return None if seconds is None else int(seconds * float(fps) + 1e-6)


def unreadable(sources: list[str]) -> list[str]:
    """The sources that should have a length (``has_length``) but whose length cannot be read."""
    return sorted({str(s) for s in sources if has_length(s) and source_seconds(s) is None})


# -- layer 2: the shots ------------------------------------------------------------------------------

def find_cuts(changes: list[float]) -> list[int]:
    """Frame numbers that start a new shot, from ``changes[i]`` (the change from frame i-1 to frame i;
    ``changes[0]`` is 0). See the module docstring for the rule."""
    out = []
    for i in range(1, len(changes)):
        if changes[i] < CUT_LEVEL:
            continue
        around = sorted(changes[j] for j in range(max(1, i - 5), min(len(changes), i + 6)) if j != i)
        median = around[len(around) // 2] if around else 0.0
        if changes[i] >= CUT_RATIO * max(median, 1.0):
            out.append(i)
    return out


def _decode_changes(path: str) -> list[float]:
    import numpy as np

    from .audio_analysis.decode import tool
    w, h = _THUMB
    proc = subprocess.run([tool("ffmpeg"), "-v", "error", "-i", path, "-an", "-vf",
                           f"scale={w}:{h}:flags=area,format=rgb24", "-fps_mode", "passthrough", "-f", "rawvideo",
                           "-pix_fmt", "rgb24", "pipe:1"], capture_output=True, timeout=3600, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise OSError((proc.stderr or b"").decode("utf-8", "replace").strip()[-300:] or "ffmpeg failed")
    frames = np.frombuffer(proc.stdout, dtype=np.uint8)
    n = len(frames) // (w * h * 3)
    frames = frames[:n * w * h * 3].reshape(n, h, w, 3).astype(np.int16)
    changes = [0.0] + [float(np.abs(frames[i] - frames[i - 1]).mean()) for i in range(1, n)]
    return changes


def _shot_record(source: str) -> dict | None:
    """``{"frames": decoded frames, "cuts": [frame, ...], "fps": "25/1"}`` of a video file (cached), or
    ``{"error": ...}``; None for a file without a video stream or that does not exist."""
    key = _key(source)
    facts = probe(source) if key is not None else None
    if facts is None or not facts.get("video"):
        return None
    rec = _record(key)
    if "shots" not in rec:
        try:
            changes = _decode_changes(key[0])
            rec["shots"] = {"frames": len(changes), "cuts": find_cuts(changes), "fps": facts["video"]["fps"]}
        except (OSError, subprocess.TimeoutExpired) as exc:
            rec["shots"] = {"error": str(exc)}
        _save(key, rec)
    return rec["shots"]


def shots(source: str, fps: float | None = None) -> list[dict] | None:
    """The shots of a video file: ``{"shot", "start", "end", "seconds"}`` each, ``start`` and ``end``
    (the frame after its last) in frames at ``fps`` (the file's own rate when None), ``seconds`` its start
    time. None for a source without a video stream, or a file that cannot be read."""
    rec = _shot_record(source)
    if rec is None or "error" in rec:
        return None
    rate = Fraction(rec["fps"]) or Fraction(25)
    starts = [0.0] + [float(c / rate) for c in rec["cuts"]]
    total_s = float(rec["frames"] / rate)
    at = float(fps) if fps else float(rate)
    frames = [0] + [math.ceil(s * at - 1e-6) for s in starts[1:]]
    ends = frames[1:] + [int(total_s * at + 1e-6)]
    return [{"shot": k, "start": frames[k], "end": ends[k], "seconds": round(starts[k], 6)}
            for k in range(len(starts))]


def shot_start(source: str, text: Any, fps: float, where: str) -> tuple[int | None, Problem | None]:
    """The frame at ``fps`` where ``"shot:n"`` (``text``) starts in ``source``, or a problem."""
    import re
    m = re.fullmatch(r"\s*shot:(\d+)\s*", str(text))
    if m is None:
        return None, Problem("bad_shot", f"{where}.in", f"in {text!r} is not shot:<n>",
                             f"Set {where}.in to shot:0 for the first shot, shot:1 for the second, and so on.")
    n = int(m.group(1))
    from .edit.validate import source_kind
    if not isinstance(source, str) or source_kind(source) != "video" or not has_length(source):
        return None, Problem("shot_needs_video", f"{where}.in", f"'{text}' needs a video file, and the source is "
                             f"{source!r}", f"Set {where}.in to frames or a time; only a video file has shots.")
    found = shots(source, fps)
    if found is None:
        return None, Problem("shot_unreadable", f"{where}.in", f"the shots of '{source}' cannot be read (the file "
                             "is missing or ffmpeg cannot decode it)",
                             f"Check {where}.source; index_sources shows what it can read.")
    if n >= len(found):
        return None, Problem("unknown_shot", f"{where}.in", f"'{source}' has {len(found)} shot(s), so there is "
                             f"no shot {n}", f"Set {where}.in to one of shot:0 to shot:{len(found) - 1} (the "
                             "contact sheet of index_sources shows each shot).")
    return found[n]["start"], None


# -- the index ---------------------------------------------------------------------------------------

@dataclass
class SourceInfo:
    """What the index knows of one file."""

    path: str
    kind: str | None
    """``video``, ``audio``, ``image`` or None (by extension, as ``validate`` reads it)."""
    seconds: float | None = None
    frames: int | None = None
    """The length in frames at the index's ``fps``."""
    video: dict | None = None
    """``width``, ``height``, ``fps`` (the file's rate, as text such as ``25/1``), ``codec``, ``pix_fmt``."""
    audio: list[dict] = field(default_factory=list)
    shots: list[dict] = field(default_factory=list)
    sheet: str | None = None
    problems: list[Problem] = field(default_factory=list)


@dataclass
class SourceIndex:
    fps: float | None
    files: dict[str, SourceInfo]

    @property
    def problems(self) -> list[Problem]:
        return [p for info in self.files.values() for p in info.problems]


def _sheet(source: str, info: SourceInfo) -> str | None:
    from .checks.sheets import SheetError, contact_sheet, timecode
    key = _key(source)
    rec = _shot_record(source)
    if key is None or rec is None or "error" in rec:
        return None
    folder = cache_dir() / _file(key).stem
    rate = Fraction(rec["fps"]) or Fraction(25)
    starts = [0] + list(rec["cuts"])
    if len(starts) > 1:
        keep = starts if len(starts) <= SHEET_TILES else \
            [starts[round(i * (len(starts) - 1) / (SHEET_TILES - 1))] for i in range(SHEET_TILES)]
        labels = [f"shot {starts.index(f)}  {f}  {timecode(f, rate)}" for f in keep]
        frames: list[int] | None = keep
    else:
        frames, labels = None, None
    try:
        sheet = contact_sheet(source, frames=frames, labels=labels, out_dir=folder)
    except SheetError as exc:
        info.problems += exc.problems
        return None
    return str(sheet.path)


def _files(paths: Any) -> list[str]:
    if isinstance(paths, (str, Path)):
        paths = [paths]
    out = []
    for p in paths:
        path = Path(str(p))
        if path.is_dir():
            from .edit.validate import source_kind
            out += sorted(str(f) for f in path.iterdir() if f.is_file() and source_kind(str(f)) is not None)
        else:
            out.append(str(p))
    return out


def index(paths: Any, fps: float | None = None, sheet: bool = True) -> SourceIndex:
    """Index ``paths`` (files, or folders whose media files are taken): see the module docstring.
    ``fps`` is the project's rate; lengths and shot frames are counted at it (the file's own rate when
    None). Never raises: a file that is missing or cannot be read has a problem with a fix line."""
    from .edit.validate import source_kind
    out: dict[str, SourceInfo] = {}
    for source in _files(paths):
        info = SourceInfo(source, source_kind(source))
        out[source] = info
        if _key(source) is None:
            info.problems.append(Problem("no_file", source, f"{source} does not exist",
                                         "Pass the path of a media file that exists."))
            continue
        facts = probe(source)
        if facts is None:
            info.problems.append(Problem("unreadable", source, f"ffprobe cannot read {source}",
                                         "Pass another file, or convert this one with ffmpeg."))
            continue
        info.seconds, info.video, info.audio = facts["seconds"], facts["video"], facts["audio"]
        rate = float(fps) if fps else (float(Fraction(facts["video"]["fps"])) if facts["video"] else None)
        if has_length(source) and rate:
            info.frames = int(facts["seconds"] * rate + 1e-6)
        if facts["video"] and has_length(source):
            info.shots = shots(source, fps) or []
            if sheet:
                info.sheet = _sheet(source, info)
    return SourceIndex(float(fps) if fps else None, out)


def index_text(ix: SourceIndex) -> str:
    """The index as text: one block per file (streams, length, shots with their first frames), then problems."""
    from .checks.sheets import timecode
    from .edit import format_problems
    lines = []
    for info in ix.files.values():
        lines.append(info.path)
        if info.video:
            v = info.video
            lines.append(f"  video {v['width']}x{v['height']} at {v['fps']} fps, {v['codec']}, {v['pix_fmt']}")
        for a in info.audio:
            lines.append(f"  sound {a['codec']}, {a['sample_rate']} Hz, {a['channels']} channel(s)")
        if info.seconds is not None:
            at = f" at {ix.fps:g} fps" if ix.fps else ""
            lines.append(f"  length {info.seconds:.3f} s" + (f", {info.frames} frames{at}" if info.frames is not None
                                                             else " (no length in a spec)"))
        if info.shots:
            rate = ix.fps or float(Fraction(info.video["fps"]))
            lines.append(f"  {len(info.shots)} shot(s): " + ", ".join(
                f"shot:{s['shot']} at {s['start']} ({timecode(s['start'], rate)})" for s in info.shots[:40])
                + (" ..." if len(info.shots) > 40 else ""))
        if info.sheet:
            lines.append(f"  sheet: {info.sheet}")
    if ix.problems:
        lines += ["", format_problems(ix.problems)]
    return "\n".join(lines) or "no files"


__all__ = ["CUT_LEVEL", "CUT_RATIO", "SourceIndex", "SourceInfo", "cache_dir", "find_cuts", "has_length", "index",
           "index_text", "probe", "shot_start", "shots", "source_length", "source_seconds", "unreadable"]
