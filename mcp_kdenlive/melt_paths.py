"""How the toolset hands files to melt without creating anything in the user's folders.

Measured on 2026-12-07 on this Windows build (ANSI code page 1250) with a folder named
``Zażółć gęślą``:

- On melt's command line a non-ASCII path fails for a picture, a video, an ``.mlt`` file, a
  subtitle file and the consumer target (melt reads its arguments in the ANSI code page): melt
  exits 0 and draws or writes nothing.
- Inside an MLT XML file the same path works for pictures, video, titles and subtitles, but NOT
  for ``placebo.shader``'s ``shader_path`` (black frame).
- ffmpeg and ffprobe take the path whole (they read wide arguments).

So:

- Sources are referenced only inside an MLT XML file, never on melt's command line. The XML,
  the profile and every other file the toolset makes for a run go to the work folder
  (``work_dir``): the caller's ``out_dir`` when its path is ASCII, else ``MCP_KDENLIVE_WORK_DIR``,
  else ``mcp_kdenlive_work`` in the system temp folder. Never beside the user's media.
- Shaders go to melt as text (``shader_text=base64:...``, ``shader_text``), not as a path.
- Output is rendered into a run folder inside the work folder and moved to the asked place
  (``melt_output``); the run folder is removed afterwards.
- No alias, link or copy of a user's file is made.
"""

from __future__ import annotations

import base64
import os
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


def is_ascii(path: str | Path) -> bool:
    return str(path).isascii()


def work_dir(out_dir: str | Path | None = None) -> Path:
    """The toolset's own folder for files melt reads or writes (see the module docstring)."""
    if out_dir is not None and is_ascii(Path(out_dir).resolve()):
        root = Path(out_dir)
    elif os.environ.get("MCP_KDENLIVE_WORK_DIR"):
        root = Path(os.environ["MCP_KDENLIVE_WORK_DIR"])
    else:
        root = Path(tempfile.gettempdir()) / "mcp_kdenlive_work"
    if not is_ascii(root.resolve()):
        raise OSError(f"the work folder {root} is not an ASCII path, which melt cannot open; set "
                      "MCP_KDENLIVE_WORK_DIR to an ASCII folder")
    root.mkdir(parents=True, exist_ok=True)
    return root


@contextmanager
def run_folder(out_dir: str | Path | None = None) -> Iterator[Path]:
    """A new folder inside the work folder for one melt run; removed with everything in it afterwards."""
    folder = Path(tempfile.mkdtemp(prefix="run_", dir=work_dir(out_dir)))
    try:
        yield folder
    finally:
        shutil.rmtree(folder, ignore_errors=True)


@contextmanager
def melt_output(path: str | Path) -> Iterator[str]:
    """An ASCII path for melt to write; afterwards the file is moved to ``path``.

    An ASCII ``path`` is used as it is; otherwise melt writes into a run folder of the work folder."""
    target = Path(path).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if is_ascii(target):
        yield target.as_posix()
        return
    with run_folder() as folder:
        tmp = folder / ("out" + "".join(target.suffixes[-1:]) if target.suffix.isascii() else "out")
        yield tmp.as_posix()
        if tmp.exists():
            shutil.move(str(tmp), str(target))


def shader_text(hook: str | Path) -> str:
    """The ``shader_text`` value for ``placebo.shader``: the hook text, base64 (a path or the text itself)."""
    text = Path(hook).read_text(encoding="utf-8") if isinstance(hook, Path) or (
        "\n" not in str(hook) and str(hook).lower().endswith(".hook")) else str(hook)
    return "base64:" + base64.b64encode(text.encode("utf-8")).decode("ascii")


__all__ = ["is_ascii", "melt_output", "run_folder", "shader_text", "work_dir"]
