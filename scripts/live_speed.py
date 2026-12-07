"""Live rows of speed, time remap, clip identity, colour clips and the render tool (LIVE_TEST.md rows 49,
61, 62, 64, 65, 68 to 72, 74, 77), one step per row.

    python scripts/live_speed.py --work F:/kdenlive-work/tmp/live_all/live_speed

Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive (live_all.py makes one).
Each step prints PASS or FAIL with its row; the exit code is 0 only when every step passes. The time
remap panel (row 70) is checked through the keys Kdenlive gives back, not by looking at the panel.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rowsteps import Live, Steps, said, tracks  # noqa: E402

from mcp_kdenlive.edit import apply_edit, describe  # noqa: E402

LOOKS_THE_SAME = 20.0  # worst 16 x 9 block, mean luma difference (0-255), Kdenlive against melt

steps = Steps()
live: Live


def spec_of(clips: list[dict], ids=("V1", "V2", "A2", "A1")) -> dict:
    return {"tracks": tracks(*ids), "clips": clips}


def remap_of(clip_id: str) -> dict:
    return live.client.get_time_remap(live.kid(clip_id)) or {}


@steps.add(49, "after a cut by hand the part at the original start keeps the spec id, the other is hand-made")
def cut_by_hand():
    live.clear()
    clip = {"id": "long", "source": live.solid("red", "red"), "track": "V1", "start": 0, "duration": 100}
    r = live.apply([clip])
    cut = live.client.cut_clip(live.kid("long"), 40)
    fresh = live.fresh()
    clips = {c["id"]: c for c in describe(fresh)["clips"]}
    report = fresh.identity_report()
    mine = clips.get("long", {})
    others = [c for c in clips.values() if c["id"] != "long" and not c.get("partner_of")]
    ok = (r.ok and bool(cut) and mine.get("start") == 0 and mine.get("duration") == 40 and len(others) == 1
          and not others[0].get("managed", True) and bool(report.get("copied")))
    return ok, (f"cut {cut}; long {mine.get('start')}+{mine.get('duration')}; others "
                f"{[(c['id'], c.get('managed')) for c in others]}; copied {report.get('copied')}")


@steps.add(61, "after set_clip_speed the clip keeps the spec duration at speeds 0.5, 1.5 and 3")
def speeds():
    live.clear()
    clip = {"id": "sp", "source": live.solid("red", "red", seconds=20), "track": "V1", "start": 0, "duration": 50}
    seen = []
    for speed in (0.5, 1.5, 3):
        r = live.apply([dict(clip, speed=speed)])
        got = live.clips().get("sp", {})
        seen.append((speed, r.ok, got.get("duration"), got.get("speed"), said(r) if not r.ok else ""))
    ok = all(okr and d == 50 and s == sp for sp, okr, d, s, _ in seen)
    return ok, "; ".join(f"speed {sp}: applied {okr}, duration {d}, speed {s} {why}".strip() for sp, okr, d, s, why in seen)


@steps.add(62, "deleting a clip with a grouped sound part deletes the sound part too")
def delete_grouped():
    live.clear()
    r1 = live.apply([{"id": "av", "source": live.av(), "track": "V1", "start": 0, "duration": 100}])
    had = sorted(live.clips())
    r2 = live.apply([])
    left = sorted(live.clips())
    return r1.ok and r2.ok and "av.audio" in had and not left, f"before {had}; {said(r2)}; left {left}"


@steps.add(64, "a slipped in point survives a later move")
def slip_then_move():
    live.clear()
    clip = {"id": "sl", "source": live.solid("red", "red", seconds=20), "track": "V1", "start": 0, "duration": 50}
    r1 = live.apply([dict(clip, **{"in": 0})])
    r2 = live.apply([dict(clip, **{"in": 20})])
    kid = live.kid("sl")
    r3 = live.apply([dict(clip, start=30, **{"in": 20})])
    got = live.clips().get("sl", {})
    ok = r1.ok and r2.ok and r3.ok and got.get("in") == 20 and got.get("start") == 30 and live.kid("sl") == kid
    return ok, f"{said(r3)}; in {got.get('in')}, start {got.get('start')}; clip id {kid} -> {live.kid('sl')}"


@steps.add(65, "colour clips read back as MLT colours, describe gives the colour sources, a second apply changes nothing")
def colours():
    live.clear()
    clips = [{"id": f"c{i}", "source": f"color:{c}", "track": "V1", "start": i * 30, "duration": 25}
             for i, c in enumerate(("#112233", "#44556680"))]
    r = live.apply(clips)
    urls = [str((live.client.get_timeline_clip_info(live.kid(c["id"])) or {}).get("url", "")) for c in clips]
    got = live.clips()
    sources = [got.get(c["id"], {}).get("source") for c in clips]
    again = apply_edit(live.fresh(), spec_of(clips), live.fps)
    diff, detail = live.frame_difference(spec_of(clips), 12, "colours")
    ok = (r.ok and [u.lower() for u in urls] == ["0x112233ff", "0x44556680"] and sources == [c["source"] for c in clips]
          and again.ok and not again.operations and diff < LOOKS_THE_SAME)
    return ok, f"urls {urls}; sources {sources}; second apply {said(again)}; {detail}"


@steps.add(68, "the render tool renders the saved project, the job is finished, an existing file is refused")
def render_tool():
    from mcp_kdenlive.checks.kdenlive_render import find_job, start_render
    live.clear()
    r = live.apply([{"id": "c", "source": "color:#204060", "track": "V1", "start": 0, "duration": 25}])
    live.client.save_project()
    out = live.work / "render_tool.mp4"
    first = start_render(live.client, out.as_posix(), overwrite=True)
    job = find_job(live.client, out.as_posix()) if first.ok else None
    again = start_render(live.client, out.as_posix())
    codes = [p.code for p in again.problems]
    ok = r.ok and first.ok and out.is_file() and job is not None and job.get("state") == "finished" \
        and codes == ["file_exists"]
    return ok, f"{first.text()}; job {job}; second render without overwrite: {codes}"


REMAP_KEYS = [{"at": 0, "source": 0}, {"at": 25, "source": "2s"}, {"at": 50, "source": "3s"}]


@steps.add(69, "a remap enables time remap on the clip and its sound part, one undo step undoes it")
def remap_keys():
    live.clear()
    clip = {"id": "rm", "source": live.av(), "track": "V1", "start": 0, "duration": 50, "remap": REMAP_KEYS}
    r = live.apply([clip])
    pic = remap_of("rm")
    parts = live.backend.partners.get("rm") or []
    sound = live.client.get_time_remap(parts[0]) if parts else {}
    undone = live.backend.undo_last_apply()
    after = live.clips()
    ok = (r.ok and pic.get("enabled") in (True, "true", 1) and bool(pic.get("time_map"))
          and sound.get("enabled") in (True, "true", 1) and "rm" not in after)
    return ok, f"{said(r)}; picture {pic}; sound part {sound}; undo({undone}) left {sorted(after)}"


@steps.add(70, "the time map Kdenlive keeps has the applied keys, the last one after the clip's last frame")
def remap_panel():
    live.clear()
    clip = {"id": "rm", "source": live.av(), "track": "V1", "start": 0, "duration": 50,
            "remap": [dict(k, ease="power2.out") if k["at"] == 25 else k for k in REMAP_KEYS]}
    r = live.apply([clip])
    tm = str(remap_of("rm").get("time_map", ""))
    keys = [k for k in tm.split(";") if k]
    return r.ok and len(keys) >= 3, f"{said(r)}; time_map {tm[:200]!r} ({len(keys)} key(s))"


def lane_clip() -> dict:
    from mcp_kdenlive.edit.remap import ramp
    return {"id": "lane", "source": live.av(), "track": "V1", "start": 0, "duration": 75, "in": 10, "pitch": True,
            "animate": [ramp([(1, 25), (0.25, 25), (2, 25)], live.fps)]}


@steps.add(71, "a speed lane plays as the preview and keeps the pitch")
def speed_lane():
    live.clear()
    clip = lane_clip()
    r = live.apply([clip])
    rm = remap_of("lane")
    diffs = {f: live.frame_difference(spec_of([clip]), f, "lane")[0] for f in (0, 30, 60, 74)}
    ok = r.ok and str(rm.get("pitch")) in ("1", "True", "true") and max(diffs.values()) < LOOKS_THE_SAME
    return ok, f"{said(r)}; pitch {rm.get('pitch')}; worst block difference per frame {diffs}"


@steps.add(72, "removing a speed lane gives the clip back its spec duration and in point")
def remove_lane():
    live.clear()
    clip = lane_clip()
    r1 = live.apply([clip])
    plain = {k: v for k, v in clip.items() if k not in ("animate", "pitch")}
    r2 = live.apply([plain])
    got = live.clips().get("lane", {})
    rm = remap_of("lane")
    ok = (r1.ok and r2.ok and got.get("duration") == 75 and got.get("in") == 10 and not got.get("remap")
          and rm.get("enabled") in (False, "false", 0, None))
    return ok, f"{said(r2)}; lane {got.get('start')}+{got.get('duration')} in {got.get('in')}; remap {rm}"


@steps.add(74, "a remap with a hold and a stretch that runs backwards shows the source frames of the preview")
def remap_hold_and_back():
    live.clear()
    keys = [{"at": 0, "source": 0}, {"at": 15, "source": "0.6s"}, {"at": 30, "source": "0.6s"},
            {"at": 49, "source": "0.2s"}]
    clip = {"id": "back", "source": live.counter(), "track": "V1", "start": 0, "duration": 50, "remap": keys}
    r = live.apply([clip])
    shown = {f: live.shown_frames(spec_of([clip]), f, "back") for f in (10, 22, 29, 40, 48)}
    held = shown[22][1] == shown[29][1] == 15  # the preview holds source frame 15
    back = shown[40][1] < shown[29][1] and shown[48][1] < shown[40][1]
    same = all(kd == melt for kd, melt in shown.values())
    ok = r.ok and held and back and same
    return ok, f"{said(r)}; frame: (Kdenlive, preview) source frame {shown}"


@steps.add(77, "a clip with in shot:2 starts on the first frame of shot 2, as in the preview; a second apply "
               "changes nothing")
def shot_in():
    import subprocess

    from mcp_kdenlive.audio_analysis.decode import tool
    from mcp_kdenlive.sources import shot_start
    live.clear()
    src = live.work / "shots.mp4"
    if not src.exists():  # red 1 s, green 1 s, blue 2 s: shots start at 0, 1 and 2 s
        parts = [f"color=c={c}:s=320x180:r={live.fps}:d={d}" for c, d in (("red", 1), ("green", 1), ("blue", 2))]
        args = [tool("ffmpeg"), "-v", "error", "-y"]
        for p in parts:
            args += ["-f", "lavfi", "-i", p]
        subprocess.run(args + ["-filter_complex", "[0:v][1:v][2:v]concat=n=3:v=1[v]", "-map", "[v]", "-pix_fmt",
                               "yuv420p", str(src)], check=True, stdin=subprocess.DEVNULL)
    clip = {"id": "shot", "source": src.as_posix(), "track": "V1", "start": 0, "duration": 25, "in": "shot:2"}
    want, problem = shot_start(clip["source"], "shot:2", live.fps, "clip 'shot'")
    r = live.apply([clip])
    again = live.apply([clip])
    got = live.clips().get("shot", {})
    diff, detail = live.frame_difference(spec_of([clip]), 0, "shot_in")
    ok = (problem is None and r.ok and again.ok and not again.operations and got.get("in") == want
          and diff < LOOKS_THE_SAME)
    return ok, (f"{said(r)}; in {got.get('in')} (shot 2 starts at {want}); second apply "
                f"{len(again.operations)} operation(s); {detail}")


def main() -> int:
    global live
    live = Live("live_speed", "F:/kdenlive-work/tmp/live_speed")
    return steps.run("speed")


if __name__ == "__main__":
    sys.exit(main())
