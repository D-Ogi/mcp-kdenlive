"""Runnable code blocks in the agent guide: find, run, compare.

A runnable block is a fenced block whose info string is ``python runnable``, optionally
followed by ``needs=ffmpeg`` or ``needs=ffmpeg,melt``. The fenced ``text output`` block
right after it holds what the block prints. Blocks of one file run in order in one shared
namespace, with the current directory set to a fresh temporary folder, like a notebook.

``fill(path)`` runs the blocks and rewrites the output blocks; the guide test runs them
again and compares.
"""

from __future__ import annotations

import contextlib
import io
import os
import re
import shutil
import sys
import tempfile
import traceback
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BLOCK_RE = re.compile(
    r"```python runnable(?P<needs>[^\n]*)\n(?P<code>.*?)```\n(?:\n?```text output\n(?P<out>.*?)```\n)?", re.S)
NOT_RUN = "(not run yet: needs {needs})\n"


@dataclass
class Block:
    code: str
    needs: tuple[str, ...]
    output: str | None
    start: int
    end: int


def blocks(text: str) -> list[Block]:
    out = []
    for m in BLOCK_RE.finditer(text):
        needs_text = m.group("needs").strip()
        needs = tuple(n for n in needs_text.removeprefix("needs=").split(",") if n) if needs_text else ()
        out.append(Block(m.group("code"), needs, m.group("out"), m.start(), m.end()))
    return out


def missing(needs: tuple[str, ...]) -> list[str]:
    found = []
    for n in needs:
        if n == "melt":
            if not Path(os.environ.get("MELT_BIN", r"F:\CraftRoot\bin\melt.exe")).exists():
                found.append(n)
        elif shutil.which(n) is None:
            found.append(n)
    return found


def run_file(path: Path, allow_needs: bool = True):
    """Yield ``(block, printed_text or None when skipped)`` for each runnable block."""
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    namespace: dict = {"__name__": "__guide__"}
    old = Path.cwd()
    work = Path(tempfile.mkdtemp(prefix="guide-"))
    os.chdir(work)
    try:
        for block in blocks(path.read_text(encoding="utf-8")):
            if block.needs and (not allow_needs or missing(block.needs)):
                yield block, None
                continue
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                try:
                    exec(compile(block.code, f"{path.name}:{block.start}", "exec"), namespace)  # noqa: S102
                except Exception:  # noqa: BLE001 - shown in the output so the writer sees it
                    print("ERROR\n" + traceback.format_exc(limit=3))
            yield block, buf.getvalue()
    finally:
        os.chdir(old)
        shutil.rmtree(work, ignore_errors=True)


def fill(path: Path, allow_needs: bool = True) -> list[str]:
    """Run the blocks of ``path`` and write their output blocks. Return error messages."""
    text = path.read_text(encoding="utf-8")
    pieces, pos, errors = [], 0, []
    for block, printed in run_file(path, allow_needs):
        if printed is None:
            printed = block.output if block.output and not block.output.startswith("(not run") else \
                NOT_RUN.format(needs=",".join(block.needs))
        if printed.startswith("ERROR"):
            errors.append(f"{path.name}: block at {block.start}:\n{printed}")
        if not printed.endswith("\n"):
            printed += "\n"
        needs = f" needs={','.join(block.needs)}" if block.needs else ""
        pieces.append(text[pos:block.start])
        pieces.append(f"```python runnable{needs}\n{block.code}```\n\n```text output\n{printed}```\n")
        pos = block.end
    pieces.append(text[pos:])
    path.write_text("".join(pieces), encoding="utf-8", newline="\n")
    return errors
