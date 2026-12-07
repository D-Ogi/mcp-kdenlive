"""Subtitle files for melt's ``avfilter.subtitles``: paths that draw on Windows.

Measured with melt on 2026-12-07 (Windows, CraftRoot build) with a path that has a drive letter
and spaces (``F:/.../sub esc/a b/w x.ass``):

- ``av.filename`` takes the plain absolute path, ``/`` or ``\\``: the filter draws.
- A colon escaped as for an ffmpeg filter graph (``F\\:/...``), escaped spaces or a quoted path:
  melt runs, exits 0 and draws NOTHING. Never escape the path.
- On the melt command line a path with a non-ASCII letter (``Zażółć``) draws nothing (melt
  reads its arguments in the ANSI code page); the same path inside an MLT XML file draws. So the
  filter goes into an MLT XML file (``subtitle_filter``), never on the command line (``melt_paths``).
- ``'``, ``[``, ``,``, ``;`` and ``=`` in the path draw.
"""

from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape


def subtitle_filename(path: str | Path) -> str:
    """The ``av.filename`` value: the absolute path with ``/``, unescaped (for an MLT XML file)."""
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"subtitle file not found: {p}")
    return p.as_posix()


def subtitle_filter(path: str | Path) -> str:
    """An MLT XML ``<filter>`` element that draws the ``.ass`` or ``.srt`` file at ``path``; put it
    inside a producer, a playlist or the tractor of an XML file."""
    return ('<filter><property name="mlt_service">avfilter.subtitles</property>'
            f'<property name="av.filename">{escape(subtitle_filename(path))}</property></filter>')


__all__ = ["subtitle_filename", "subtitle_filter"]
