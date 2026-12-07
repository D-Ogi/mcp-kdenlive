"""Live check of scriptBatch references and expect (scripting contract 3).

    python scripts/live_batch.py <video file>

1. One labelled batch: import (if needed) -> insert clip -> add effect to it ($ref) -> set a parameter ->
   read the parameter back with expect. Must be one undo step; undo removes the clip.
2. The same batch with a wrong expect: the batch fails and nothing stays (rolled_back, clip count same,
   undo index same).
3. A $ref to a failed call gives a readable error.
CHANGES THE OPEN PROJECT: run it on a scratch project.
"""

from __future__ import annotations

import sys

from kdenlive_api.batch import ref
from kdenlive_api.dbus_client import KdenliveDBus

EFFECT, PARAM = "brightness", "level"


def clips(c):
    return [int(x["id"]) for t in c._call("scriptGetAllTracksInfo") for x in c._call("scriptGetClipsOnTrack", int(t["id"]))]


def undo_index(c):
    status = dict(p.split("=", 1) for p in str(c._call("scriptUndoStatus")).split(";") if "=" in p)
    return int(status.get("index", -1))


def plan(bin_id, track, value, want):
    return [
        ("scriptInsertClip", (bin_id, track, 500), {"not": [-1]}),
        ("scriptAddClipEffect", (ref(0), EFFECT, [], []), {"equals": True}),
        ("scriptSetEffectParam", (ref(0), EFFECT, PARAM, value), {"equals": True}),
        ("scriptGetEffectParam", (ref(0), EFFECT, PARAM), {"equals": want}),
    ]


def main():
    source = sys.argv[1]
    c = KdenliveDBus()
    print("version", c.get_version())
    bin_id = str(c.import_media([source])[0])
    track = next(int(t["id"]) for t in c._call("scriptGetAllTracksInfo") if t.get("name") == "V1")
    results = []

    before_clips, before_undo = clips(c), undo_index(c)
    # an animated parameter reads back as keys, "0=0.5", as Kdenlive's own panel writes it (fork contract 6)
    r = c.batch(plan(bin_id, track, "0.5", "0=0.5"), label="batch probe")
    added = sorted(set(clips(c)) - set(before_clips))
    one_step = undo_index(c) == before_undo + 1
    print([(x["method"], x["ok"], x.get("value", x.get("error"))) for x in r])
    results.append(("good batch: ok, one undo step (row 60)", r.ok and bool(added) and one_step,
                    f"added {added}, undo index {before_undo} -> {undo_index(c)}"))
    c.undo(1)
    results.append(("undo removes the clip", sorted(clips(c)) == sorted(before_clips), f"clips {clips(c)}"))

    before_clips, before_undo = clips(c), undo_index(c)
    r = c.batch(plan(bin_id, track, "0.5", "0=0.7"), label="batch probe wrong")
    print([(x["method"], x["ok"], x.get("value", x.get("error"))) for x in r])
    results.append(("wrong expect rolls back (row 60)", (not r.ok) and r.rolled_back and sorted(clips(c)) == sorted(before_clips)
                    and undo_index(c) == before_undo,
                    f"rolled_back {r.rolled_back}, clips {clips(c)}, undo index {before_undo} -> {undo_index(c)}"))

    r = c.batch([("scriptGetEffectParam", (-5, EFFECT, PARAM), {"not": [""]}),
                 ("scriptGetEffectParam", (ref(0), EFFECT, PARAM))], stop_on_error=False)
    results.append(("$ref to a failed call", (not r[1]["ok"]) and "call 0" in r[1]["error"], r[1].get("error")))

    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ": " + str(detail))
    print(f"{sum(ok for _, ok, _ in results)} of {len(results)} passed")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
