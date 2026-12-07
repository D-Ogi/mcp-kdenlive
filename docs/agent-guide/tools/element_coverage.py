"""The element coverage examples (``docs/agent-guide/examples``): load them, prove each offline
and live, and write ``coverage.md``.

An example is a file ``NN_<name>.py`` with ``ROW`` (the element number), ``example(out) -> dict``
(``spec``, and optionally ``context``, ``subtitles``, ``audio_sources``), optionally ``PART`` (what
the element still lacks here) and ``check(out, ex) -> list[str]`` (the row's own call; an empty list
passes). An element without an example is missing.

Offline: the spec validates, ``apply_edit`` on a ``MemoryBackend`` changes something and a second
apply finds no changes, melt draws three frames of it, and ``check`` passes. Live: the same apply on
Kdenlive changes something, the clips are on the timeline when a new session reads it, and a second
apply from that new session finds no changes.
"""

from __future__ import annotations

import importlib.util
import re
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
GUIDE = HERE.parent
EXAMPLES = GUIDE / "examples"
REPO = GUIDE.parents[1]
COVERAGE = GUIDE / "coverage.md"
FPS = 25
NOT_RUN = "not run"

for p in (str(REPO), str(EXAMPLES)):
    if p not in sys.path:
        sys.path.insert(0, p)

from elements import ELEMENTS, GROUPS  # noqa: E402


@dataclass
class Result:
    verdict: str  # PASS, FAIL or "not run"
    detail: str = ""


def example_files() -> dict[int, Path]:
    """Element number -> its example file."""
    out = {}
    for f in sorted(EXAMPLES.glob("[0-9][0-9]_*.py")):
        out[int(f.name[:2])] = f
    return out


def load(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"example_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _ids(spec: dict) -> list[str]:
    """Ids of the plain clips of a spec (not mounts or groups, which expand)."""
    return [c["id"] for c in spec.get("clips", []) if isinstance(c, dict) and "id" in c
            and "component" not in c and "group" not in c]


def _frames(spec: dict, context: dict | None) -> list[int]:
    from mcp_kdenlive.edit import normalize
    doc = normalize(spec, FPS, context, tuple(spec.get("frame_size") or (1920, 1080)))
    end = max((c["start"] + c["duration"] for c in doc["clips"]), default=1)
    return sorted({0, end // 3, max(0, end - 2)})


def _fail(where: str) -> Result:
    tb = [line.strip() for line in traceback.format_exc().strip().splitlines()]
    return Result("FAIL", f"{where}: " + " | ".join(tb[-2:]))


def offline(module: ModuleType, out: Path) -> Result:
    """Validate, apply twice on a MemoryBackend, draw three frames with melt, run the row's check."""
    from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, format_problems, validate
    from mcp_kdenlive.preview import render_frames
    out.mkdir(parents=True, exist_ok=True)
    try:
        ex = module.example(out)
    except Exception:  # noqa: BLE001 - one row's failure
        return _fail("example()")
    spec, context = ex["spec"], ex.get("context")
    problems = validate(spec, FPS, context)
    if problems:
        return Result("FAIL", "validate: " + format_problems(problems).replace("\n", " | ")[:400])
    backend = MemoryBackend(fps=FPS, audio_sources=set(ex.get("audio_sources", [])))
    first = apply_edit(backend, spec, FPS, context)
    if not first.ok or not first.operations:
        return Result("FAIL", f"apply: {first.summary}")
    on = {c["id"] for c in describe(backend)["clips"]}
    lost = [i for i in _ids(spec) if i not in on]
    if lost:
        return Result("FAIL", f"after the apply the clips {lost} are not in describe")
    again = apply_edit(backend, spec, FPS, context)
    if not again.ok or again.operations:
        return Result("FAIL", f"second apply: {again.summary}")
    try:
        frames = _frames(spec, context)
        shown = render_frames(spec, frames, out / "frames", FPS, context=context, scale=0.25,
                              subtitles=ex.get("subtitles"))
        if not all(Path(shown.paths[f]).is_file() for f in frames):
            return Result("FAIL", f"melt drew {sorted(shown.paths)} of frames {frames}")
    except Exception:  # noqa: BLE001
        return _fail("preview")
    check = getattr(module, "check", None)
    if check is not None:
        try:
            failed = check(out, ex)
        except Exception:  # noqa: BLE001
            return _fail("check()")
        if failed:
            return Result("FAIL", "check: " + "; ".join(failed)[:400])
    return Result("PASS", f"{len(first.operations)} operation(s), frames {frames}"
                  + (f"; part: {module.PART}" if getattr(module, "PART", None) else ""))


def live(module: ModuleType, out: Path, client: Any, has_audio: Any = None) -> Result:
    """Apply the example to the open Kdenlive project; a new session reads its clips back and a
    second apply from that session finds no changes. The timeline is emptied first."""
    from mcp_kdenlive.edit import apply_edit, describe
    from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
    out.mkdir(parents=True, exist_ok=True)
    try:
        ex = module.example(out)
    except Exception:  # noqa: BLE001
        return _fail("example()")
    spec, context = ex["spec"], ex.get("context")
    try:
        clear(client)
        backend = KdenliveBackend(client, has_audio=has_audio)
        first = apply_edit(backend, spec, FPS, context, label=f"element {module.ROW}")
        if not first.ok or not first.operations:
            return Result("FAIL", f"apply: {first.summary}"[:400])
        on = {c["id"] for c in describe(KdenliveBackend(client, has_audio=has_audio))["clips"]}
        lost = [i for i in _ids(spec) if i not in on]
        if lost:
            return Result("FAIL", f"a new session does not find the clips {lost}")
        again = apply_edit(KdenliveBackend(client, has_audio=has_audio), spec, FPS, context, dry_run=True)
        if not again.ok or again.operations:
            return Result("FAIL", f"second apply from a new session: {again.summary}"[:400])
    except Exception:  # noqa: BLE001
        return _fail("live")
    return Result("PASS", f"{len(first.operations)} operation(s); read back as no changes")


def clear(client: Any) -> None:
    """Remove every managed clip, keeping the tracks."""
    from mcp_kdenlive.edit import apply_edit, describe
    from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
    backend = KdenliveBackend(client)
    apply_edit(backend, {"tracks": describe(backend)["tracks"], "clips": []}, FPS, label="clear")


# -- coverage.md ---------------------------------------------------------------------------------

HEAD = """# Element coverage

Written by `scripts/live_coverage.py` (do not edit by hand). One row for each of the 54
elements; the example file is the snippet for that element. Offline: validate, apply on a
`MemoryBackend`, a second apply finds no changes, melt draws three frames, and the row's own check.
Live: the same apply on Kdenlive, read back by a new session as "No changes". A row without an
example is missing; "part" names what the element still lacks.

| Nr | Element | Example | Offline | Live | Date |
|---|---|---|---|---|---|
"""
ROW_RE = re.compile(r"^\| (\d+) \| [^|]* \| [^|]* \| ([^|]*) \| ([^|]*) \| ([^|]*) \|$", re.M)


def read_coverage(path: Path) -> dict[int, tuple[str, str, str]]:
    """Element -> (offline, live, date) as the file has them."""
    if not path.is_file():
        return {}
    return {int(m.group(1)): (m.group(2).strip(), m.group(3).strip(), m.group(4).strip())
            for m in ROW_RE.finditer(path.read_text(encoding="utf-8"))}


def write_coverage(path: Path, offline_: dict[int, Result], live_: dict[int, Result], when: str) -> str:
    """Merge this run into ``path``: elements this run did not prove keep their earlier cells."""
    old = read_coverage(path)
    files = example_files()
    lines, totals = [], {"examples": 0, "offline": 0, "live": 0, "part": 0, "missing": 0}
    for n, name in ELEMENTS.items():
        if n in GROUPS:
            lines.append(f"| | **{GROUPS[n]}** | | | | |")
        f = files.get(n)
        if f is None:
            totals["missing"] += 1
            lines.append(f"| {n} | {name} | missing | - | - | - |")
            continue
        totals["examples"] += 1
        module_part = getattr(load(f), "PART", None)
        o_old, l_old, d_old = old.get(n, (NOT_RUN, NOT_RUN, "-"))
        o = offline_[n].verdict if n in offline_ else o_old
        lv = live_[n].verdict if n in live_ else l_old
        date = when if (n in offline_ or n in live_) else d_old
        if module_part:
            totals["part"] += 1
        totals["offline"] += o == "PASS"
        totals["live"] += lv == "PASS"
        part = f" (part: {module_part})" if module_part else ""
        lines.append(f"| {n} | {name} | [{f.name}](examples/{f.name}){part} | {o} | {lv} | {date} |")
    summary = (f"elements 54: examples {totals['examples']} (part {totals['part']}), missing {totals['missing']}; "
               f"offline pass {totals['offline']}, live pass {totals['live']}")
    path.write_text(HEAD + "\n".join(lines) + f"\n\n**{summary}.**\n", encoding="utf-8", newline="\n")
    return summary


__all__ = ["COVERAGE", "ELEMENTS", "EXAMPLES", "Result", "clear", "example_files", "live", "load", "offline",
           "read_coverage", "write_coverage"]
