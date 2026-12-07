"""Facts about source files the offline checks need, read once per file (E17 h).

``source_length(source, fps)`` is the length of a video or sound file in frames at the project
rate (ffprobe's container duration times ``fps``, rounded down), cached by path, modification time
and size, so ``validate``, the offline apply (``MemoryBackend``) and ``preflight`` read each file once.
Stills, titles, vector clips, colours and generators have no end: ``has_length`` is False for them
and the checks skip them. A file that should have a length but cannot be read (missing, or
ffprobe fails) gives None; ``preflight`` lists it under what it did not check.

The source index of Z1 (``sources.index``) will answer the same question from its own cache.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

_SCHEMES = ("color:", "colour:", "kdenlive:")
_NO_LENGTH = frozenset({".mlt", ".kdenlive"})  # playlists: ffprobe cannot read them; Kdenlive knows
_CACHE: dict[tuple[str, int, int], float | None] = {}


def has_length(source: str) -> bool:
    """True for a video or sound file (by extension): a source whose end a clip can run past."""
    from .edit.validate import source_kind
    text = str(source)
    if not text or text.startswith(_SCHEMES) or Path(text).suffix.lower() in _NO_LENGTH:
        return False
    return source_kind(text) in ("audio", "video")


def source_seconds(source: str) -> float | None:
    """The container duration in seconds (ffprobe, cached); None when it has none or cannot be read."""
    if not has_length(source):
        return None
    path = Path(str(source))
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    if key not in _CACHE:
        from .audio_analysis.decode import tool
        try:
            proc = subprocess.run([tool("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of",
                                   "csv=p=0", str(path)], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
            _CACHE[key] = float(proc.stdout.strip())
        except (OSError, ValueError, subprocess.TimeoutExpired):
            _CACHE[key] = None
    return _CACHE[key]


def source_length(source: str, fps: float) -> int | None:
    """Frames of a video or sound file at ``fps`` (see the module docstring); None when unknown."""
    seconds = source_seconds(source)
    return None if seconds is None else int(seconds * float(fps) + 1e-6)


def unreadable(sources: list[str]) -> list[str]:
    """The sources that should have a length (``has_length``) but whose length cannot be read."""
    return sorted({str(s) for s in sources if has_length(s) and source_seconds(s) is None})


__all__ = ["has_length", "source_length", "source_seconds", "unreadable"]
