"""(d) shotlist.md <-> timeline markers, matched by frame number.

shotlist.md format (one row per shot, frames are global timeline frames):

    | shot | frame | title |
    |------|-------|-------|
    | 01   | 0     | Opening, the girl on the bench |
    | 02   | 125   | Cup on the wall |

sync_plan() only computes what would change. It never overwrites a title that differs on
both sides: that is reported as a conflict.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

_ROW = re.compile(r"^\|\s*([^|]+?)\s*\|\s*(\d+)\s*\|\s*(.*?)\s*\|\s*$")


@dataclass(frozen=True)
class Shot:
    shot: str
    frame: int
    title: str


@dataclass
class SyncPlan:
    add_markers: list[Shot] = field(default_factory=list)       # in shotlist, no marker at that frame
    add_shots: list[dict] = field(default_factory=list)         # marker with no shot at that frame
    conflicts: list[tuple[Shot, dict]] = field(default_factory=list)  # same frame, different text
    duplicates: list[int] = field(default_factory=list)         # frames used by two shots


def parse_shotlist(text: str) -> list[Shot]:
    shots = []
    for line in text.splitlines():
        m = _ROW.match(line.strip())
        if not m or m.group(1).lower() == "shot" or set(m.group(1)) <= set("-: "):
            continue
        shots.append(Shot(m.group(1), int(m.group(2)), m.group(3)))
    return sorted(shots, key=lambda s: s.frame)


def render_shotlist(shots: list[Shot]) -> str:
    lines = ["| shot | frame | title |", "|------|-------|-------|"]
    lines += [f"| {s.shot} | {s.frame} | {s.title} |" for s in sorted(shots, key=lambda s: s.frame)]
    return "\n".join(lines) + "\n"


def sync_plan(shots: list[Shot], markers: list[dict]) -> SyncPlan:
    plan = SyncPlan()
    by_frame: dict[int, list[Shot]] = {}
    for s in shots:
        by_frame.setdefault(s.frame, []).append(s)
    plan.duplicates = sorted(f for f, v in by_frame.items() if len(v) > 1)
    mk = {int(m["frame"]): m for m in markers}
    for f, group in by_frame.items():
        s = group[0]
        if f not in mk:
            plan.add_markers.append(s)
        elif mk[f].get("comment", "") != s.title:
            plan.conflicts.append((s, mk[f]))
    for f, m in mk.items():
        if f not in by_frame:
            plan.add_shots.append(m)
    plan.add_markers.sort(key=lambda s: s.frame)
    plan.add_shots.sort(key=lambda m: m["frame"])
    return plan
