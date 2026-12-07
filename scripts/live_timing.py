"""Time KdenliveBackend against a running Kdenlive (LIVE_TEST.md row 63).

Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive (an untitled project is
saved into --work):

    python scripts/live_timing.py --work F:/kdenlive-work/tmp/live_timing

It times one plain call, a describe, and applies of 7 and 60 operations (each undone after it),
on the transport the backend chose (batch with scripting 3, else one call at a time), and prints
a table with the goals: 60 operations under 2 s, a describe under 0.3 s. Exit code 0 when both
goals are met. Pass --transport single to time the one-call path on the same Kdenlive.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke as base  # noqa: E402  (sets sys.path for mcp_kdenlive and kdenlive_api)

from mcp_kdenlive.edit import apply_edit, describe  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend  # noqa: E402

GOAL_APPLY_60 = 2.0
GOAL_DESCRIBE = 0.3


def spec(media: dict, clips: int, marker: bool) -> dict:
    """``clips`` clips, each an insert, an animation and an effect (3 operations), plus a marker."""
    shots = [media["shot1"], media["shot2"], media["shot3"]]
    blur = {"id": "soft", "effect": "blur", "params": {"radius": 2}}
    return {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": f"c{i}", "source": shots[i % 3], "track": "V1", "start": i * 30, "duration": 25,
                       "in": i % 10, "streams": "video", "effects": [dict(blur)],
                       "animate": [{"property": "x", "from": 0, "to": 50, "duration": 10, "ease": "none"}]}
                      for i in range(clips)],
            "markers": [{"at": 5, "label": "timing", "color": "Green"}] if marker else []}


def timed(fn, runs: int) -> list[float]:
    out = []
    for _ in range(runs):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=os.environ.get("LIVE_TIMING_DIR", "F:/kdenlive-work/tmp/live_timing"))
    parser.add_argument("--transport", choices=("auto", "batch", "single"), default="auto")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    work = Path(args.work)
    client, backend, fps, size, project = base.connect(work, "timing")
    transport = None if args.transport == "auto" else args.transport
    backend = KdenliveBackend(client, transport=transport)
    base.info(f"project {project!r}, {fps} fps, transport {backend.transport}")
    if describe(backend)["clips"]:
        base.step("empty project", False, "open an empty scratch project: the applies are undone, but a "
                                          "describe of a full timeline is not the number this script measures")
        return 1
    media = base.make_media(work, fps, size)
    # the files go into the bin first, so the measured applies do not time the import
    apply_edit(KdenliveBackend(client, transport=transport), spec(media, 3, False), fps)
    apply_edit(KdenliveBackend(client, transport=transport), spec(media, 0, False), fps)

    rows = []
    one = timed(lambda: client.get_project_fps(), args.runs * 4)
    rows.append(("one call (get_project_fps)", statistics.median(one), None))

    def apply_and_undo(n_clips: int, marker: bool, keep: bool = False) -> tuple[float, int]:
        b = KdenliveBackend(client, transport=transport)
        s = spec(media, n_clips, marker)
        t = time.perf_counter()
        r = apply_edit(b, s, fps)
        took = time.perf_counter() - t
        if not r.ok:
            raise RuntimeError(f"apply of {len(r.operations)} operation(s) failed: {r.problems[0]}")
        if not keep:
            b.undo_last_apply()
        return took, len(r.operations)

    for clips, marker in ((2, True), (20, False)):
        times, ops = [], 0
        for _ in range(args.runs):
            took, ops = apply_and_undo(clips, marker)
            times.append(took)
        rows.append((f"apply of {ops} operations", statistics.median(times),
                     GOAL_APPLY_60 if ops >= 60 else None))

    apply_and_undo(20, False, keep=True)  # a timeline of 20 clips to describe
    d = timed(lambda: describe(KdenliveBackend(client, transport=transport)), args.runs)
    rows.append(("describe of 20 clips", statistics.median(d), GOAL_DESCRIBE))
    apply_edit(KdenliveBackend(client, transport=transport), spec(media, 0, False), fps)

    print(f"\n| what ({backend.transport}) | median s | goal s | |\n|---|---|---|---|")
    ok = True
    for name, secs, goal in rows:
        met = goal is None or secs < goal
        ok = ok and met
        name = name if goal is None else f"{name} (row 63)"
        print(f"| {name} | {secs:.3f} | {goal if goal is not None else ''} | {'' if goal is None else 'met' if met else 'MISSED'} |")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
