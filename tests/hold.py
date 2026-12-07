"""The hold, enforced by the test run: no melt, ffmpeg or ffprobe while a measurement runs.

A hold file says when the shared disk must stay quiet (a measurement runs). Its first line is:

- ``HH:MM``: hold until that time today (``00:00``: no hold);
- ``HH:MM-HH:MM``: hold only inside that range.

Where the hold file is: ``MCP_KDENLIVE_HOLD_FILE``, or else the first line of the untracked file
``tests/.hold_file_path``. With neither, there is no hold logic at all.

During a hold every test that starts melt, ffmpeg or ffprobe is skipped with the reason
"hold until HH:MM": ``subprocess.Popen`` is hooked, so every helper that starts such a process is
covered. A run with held tests prints their number and exits with code 1. A full run (no file or
test named, or the whole ``tests`` folder) refuses to start during a hold and when a hold range
starts within ``FULL_RUN_MINUTES``.
"""

from __future__ import annotations

import datetime as dt
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
POINTER = HERE / ".hold_file_path"
ENV = "MCP_KDENLIVE_HOLD_FILE"
HEAVY = ("melt", "ffmpeg", "ffprobe")
FULL_RUN_MINUTES = 5
REASON = "hold until {until}"

_LINE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?:\s*-\s*(\d{1,2}):(\d{2}))?\s*$")


@dataclass(frozen=True)
class Hold:
    """``start`` None: hold until ``end`` (from any earlier time today). Times are minutes of the day."""

    start: int | None
    end: int

    def active(self, now: dt.datetime) -> bool:
        m = now.hour * 60 + now.minute
        if self.end == 0 and self.start is None:
            return False
        if self.start is None:
            return m < self.end
        return self.start <= m < self.end

    def starts_within(self, now: dt.datetime, minutes: int) -> bool:
        """True when the hold is on now or starts within ``minutes``."""
        if self.active(now):
            return True
        if self.start is None:
            return False
        m = now.hour * 60 + now.minute
        return 0 <= self.start - m <= minutes

    @property
    def until(self) -> str:
        return f"{self.end // 60:02d}:{self.end % 60:02d}"


def parse(text: str) -> Hold | None:
    """The hold of the file's first line; None for no hold (``00:00``, an empty or unreadable line)."""
    first = (text.splitlines() or [""])[0]
    m = _LINE.match(first)
    if not m:
        return None
    a = int(m.group(1)) * 60 + int(m.group(2))
    if m.group(3) is None:
        return None if a == 0 else Hold(None, a)
    return Hold(a, int(m.group(3)) * 60 + int(m.group(4)))


def hold_file(environ=os.environ, pointer: Path = POINTER) -> Path | None:
    """Where the hold file is, or None (no hold logic)."""
    if environ.get(ENV):
        return Path(environ[ENV])
    if pointer.is_file():
        lines = pointer.read_text(encoding="utf-8").splitlines()
        if lines and lines[0].strip():
            return Path(lines[0].strip())
    return None


def current(path: Path | None) -> Hold | None:
    """The hold the file says now (read each time: the file changes during a run)."""
    if path is None:
        return None
    try:
        return parse(path.read_text(encoding="utf-8"))
    except OSError:
        return None


def is_heavy(args) -> bool:
    """True when ``args`` (a Popen argument) starts melt, ffmpeg or ffprobe."""
    if isinstance(args, (str, bytes, os.PathLike)):
        text = os.fsdecode(args)
        first = text.split()[0] if text.split() else ""
        if os.path.exists(text):
            first = text
    else:
        args = list(args)
        first = os.fsdecode(args[0]) if args else ""
    name = os.path.basename(first.strip('"')).lower()
    if name.endswith(".exe"):
        name = name[:-4]
    return any(name == h or name.startswith(h + "-") for h in HEAVY)


def is_full_run(args: list[str], rootdir: Path, tests: Path = HERE) -> bool:
    """No file or test named, or only the tests folder itself. ``args`` are the raw command-line
    arguments (an option's value, as in ``-k expr``, is not a path: it does not exist as one)."""
    named = [a for a in args if not a.startswith("-") and ("::" in a or (rootdir / a).exists())]
    if not named:
        return True
    return all("::" not in a and (rootdir / a).resolve() == tests.resolve() for a in named)


class Gate:
    """Hooks ``subprocess.Popen`` while a test runs and counts the held tests."""

    def __init__(self, path: Path, clock=dt.datetime.now):
        self.path = path
        self.clock = clock
        self.held: list[str] = []
        self._original = None

    def check(self, args) -> None:
        hold = current(self.path)
        if hold is not None and hold.active(self.clock()) and is_heavy(args):
            import pytest
            # allow_module_level: a module that starts melt while it is imported is held as a whole
            pytest.skip(REASON.format(until=hold.until), allow_module_level=True)

    def install(self) -> None:
        if self._original is not None:
            return
        gate, original = self, subprocess.Popen.__init__

        def __init__(self, args, *a, **k):
            gate.check(args)
            original(self, args, *a, **k)

        self._original = original
        subprocess.Popen.__init__ = __init__

    def remove(self) -> None:
        if self._original is not None:
            subprocess.Popen.__init__ = self._original
            self._original = None
