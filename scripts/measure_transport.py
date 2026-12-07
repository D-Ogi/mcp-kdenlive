"""Time the scripting transport against a running Kdenlive: text (dbus-send/qdbus) vs JSON (scriptBatch).

    python scripts/measure_transport.py --source F:/kdenlive-work/tmp/live_smoke_av/av_testsrc.mp4

For each transport: one read call (median of 20), apply_edit of a 7-operation spec and of a
60-operation spec (30 picture-only clips + 30 markers), each on an emptied timeline.
CHANGES THE OPEN PROJECT: run it on a scratch project.
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

from kdenlive_api.dbus_client import KdenliveDBus

from mcp_kdenlive.edit import apply_edit
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend


def tracks(*names):
    return [{"id": n, "kind": "audio" if n.startswith("A") else "video"} for n in names]


def clear(client):
    for t in client._call("scriptGetAllTracksInfo") or []:
        for c in client._call("scriptGetClipsOnTrack", int(t["id"])) or []:
            client._call("scriptDeleteTimelineClip", int(c["id"]))
    for g in client.get_guides() or []:
        client._call("scriptDeleteGuide", int(g.get("frame", -1)))


def spec_small(src):
    clips = [{"id": f"c{i}", "source": src, "track": "V1", "start": i * 30, "duration": 25, "streams": "video"}
             for i in range(4)]
    return {"tracks": tracks("V1", "V2", "A1"), "clips": clips,
            "markers": [{"at": 10 + i * 30, "label": f"m{i}", "color": "Green"} for i in range(3)]}


def spec_big(src):
    clips = [{"id": f"c{i}", "source": src, "track": "V1", "start": i * 25, "duration": 20, "streams": "video"}
             for i in range(30)]
    return {"tracks": tracks("V1", "V2", "A1"), "clips": clips,
            "markers": [{"at": 5 + i * 25, "label": f"m{i}", "color": "Green"} for i in range(30)]}


def measure(transport, src, fps):
    os.environ["KDENLIVE_API_TRANSPORT"] = transport
    client = KdenliveDBus()
    client._transport = None if transport == "batch" else "text"
    if transport == "batch" and not client._use_batch():
        return {"transport": transport, "error": "Kdenlive has no scriptBatch"}
    times = []
    for _ in range(20):
        t = time.perf_counter()
        client._call("scriptGetProjectFps")
        times.append(time.perf_counter() - t)
    row = {"transport": transport, "one call ms": round(statistics.median(times) * 1000, 1)}
    for name, spec in (("apply 7 ops s", spec_small(src)), ("apply 60 ops s", spec_big(src))):
        clear(client)
        t = time.perf_counter()
        r = apply_edit(KdenliveBackend(client), spec, fps)
        row[name] = round(time.perf_counter() - t, 2)
        row[name.replace(" s", " result")] = f"{r.ok}: {len(r.operations)} ops"
    clear(client)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    ap.add_argument("--transports", default="text,batch")
    a = ap.parse_args()
    fps = float(KdenliveDBus().get_project_fps() or 25)
    for tr in a.transports.split(","):
        print(measure(tr, a.source, fps), flush=True)


if __name__ == "__main__":
    sys.exit(main())
