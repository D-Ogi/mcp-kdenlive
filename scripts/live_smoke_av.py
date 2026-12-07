"""Second live smoke test: a video with sound, streams, speed, markers, a new track, subtitles.

Covers the LIVE_TEST.md rows the first script cannot reach (4, 13 to 16, 20 to 24). Run it
with an EMPTY, SAVED scratch project open in the patched Kdenlive:

    python scripts/live_smoke_av.py --work F:/kdenlive-work/tmp/live_smoke_av

The project is changed by the steps (it is a scratch project); each step prints PASS or FAIL
and INFO lines carry the facts to write into LIVE_TEST.md. Exit code 0 only when every step
passes. If a step hangs, a modal dialog in Kdenlive is the usual cause: call the client's
list_dialogs.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke as base  # noqa: E402  (sets sys.path for mcp_kdenlive and kdenlive_api)

from mcp_kdenlive.captions import caption_spec, lines_to_captions  # noqa: E402
from mcp_kdenlive.edit import apply_edit, describe, format_problems  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend  # noqa: E402

step, info = base.step, base.info


def make_av(work: Path, fps: float, size: tuple[int, int]) -> str:
    work.mkdir(parents=True, exist_ok=True)
    out = work / "av_testsrc.mp4"
    if not out.exists():
        ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s={size[0]}x{size[1]}:r={fps}:d=10", "-f", "lavfi", "-i",
                        "sine=frequency=440:duration=10", "-shortest", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        str(out)], check=True)
    return out.as_posix()


def tracks(*ids: str) -> list[dict]:
    return [{"id": t, "kind": "audio" if t.startswith("A") else "video"} for t in ids]


def run(name: str, fn) -> None:
    try:
        fn()
    except Exception:  # noqa: BLE001 - every step reports, the run goes on
        step(name, False, traceback.format_exc(limit=4).strip().replace("\n", " | "))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=os.environ.get("LIVE_SMOKE_DIR", "F:/kdenlive-work/tmp/live_smoke_av"))
    args = parser.parse_args()
    work = Path(args.work)

    client, backend, fps, size, project = base.connect(work, "smoke_av")
    if not step("connect", bool(project), f"{fps} fps, {size[0]}x{size[1]}, project {project!r}"):
        return 1
    if not step("empty project", not describe(backend)["clips"]):
        return 1
    av = make_av(work, fps, size)
    song = base.make_media(work, fps, size)["song"]
    info(f"has_audio(av) = {backend.has_audio(av)} (ffprobe), has_audio(song) = {backend.has_audio(song)}")

    def collision():
        spec = {"tracks": tracks("V1", "V2", "A1"), "clips": [
            {"id": "song", "source": song, "track": "A1", "start": 0, "duration": "10s"},
            {"id": "av", "source": av, "track": "V1", "start": 0, "duration": "4s"}]}
        r = apply_edit(backend, spec, fps, dry_run=True)
        step("dry run reports partner_overlap (row 16)", [p.code for p in r.problems] == ["partner_overlap"],
             format_problems(r.problems).replace("\n", " | "))
    run("dry run reports partner_overlap (row 16)", collision)

    av_spec = {"tracks": tracks("V1", "V2", "A1"),
               "clips": [{"id": "av", "source": av, "track": "V1", "start": 25, "duration": 100, "in": 10}]}

    def sound_part():
        r = apply_edit(backend, av_spec, fps)
        clips = {c["id"]: c for c in describe(KdenliveBackend(client))["clips"]}
        part = clips.get("av.audio", {})
        ok = r.ok and (part.get("track"), part.get("start"), part.get("duration"), part.get("in")) == ("A1", 25, 100, 10)
        step("sound part on A1 (rows 16, 21)", ok, f"{r.summary}; describe: {sorted(clips)}; part {part}")
        info(f"group info of av: {client.get_group_info(backend._kid['av'])}")
    run("sound part on A1 (rows 16, 21)", sound_part)

    def speed():
        kid_before = backend._kid.get("av")
        spec = {**av_spec, "clips": [dict(av_spec["clips"][0], speed=0.5)]}
        r = apply_edit(backend, spec, fps)
        fresh = KdenliveBackend(client)
        av_clip = next(c for c in describe(fresh)["clips"] if c["id"] == "av")
        again = apply_edit(fresh, spec, fps)
        ok = r.ok and av_clip["duration"] == 100 and av_clip["speed"] == 0.5 and again.operations == []
        step("speed 0.5 (row 14)", ok, f"clip id {kid_before} -> {fresh._kid.get('av')}; in {av_clip['in']}; "
                                       f"second apply: {again.summary}")
    run("speed 0.5 (row 14)", speed)

    def delete_group():
        had = [c["id"] for c in describe(KdenliveBackend(client))["clips"]]
        r = apply_edit(backend, {"tracks": tracks("V1", "V2", "A1"), "clips": []}, fps)
        left = describe(KdenliveBackend(client))["clips"]
        # without "av" and its sound part before, an empty timeline after proves nothing
        step("delete the clip with sound (row 15)", {"av", "av.audio"} <= set(had) and r.ok and not left,
             f"before {had}; {r.summary}; left {[c['id'] for c in left]}")
    run("delete the clip with sound (row 15)", delete_group)

    def picture_only():
        spec = {**av_spec, "clips": [dict(av_spec["clips"][0], streams="video")]}
        r = apply_edit(backend, spec, fps)
        clips = describe(KdenliveBackend(client))["clips"]
        on_a1 = [c["id"] for c in clips if c["track"] == "A1"]
        on_v1 = [c["id"] for c in clips if c["track"] == "V1"]
        step("streams video (row 20)", r.ok and on_v1 == ["av"] and not on_a1,
             f"{r.summary}; on V1: {on_v1}; on A1: {on_a1}")
    run("streams video (row 20)", picture_only)

    def new_track():
        spec = {"tracks": tracks("V1", "V2", "V9", "A1"), "clips": []}
        r = apply_edit(backend, spec, fps)
        ids = [t["id"] for t in describe(KdenliveBackend(client))["tracks"]]
        step("new track (row 4)", r.ok and "V9" in ids, f"{r.summary}; tracks bottom first: {ids}")
    run("new track (row 4)", new_track)

    def marker():
        # a marker must lie inside the sequence: one picture-only clip of 100 frames gives it a length
        spec = {"tracks": tracks("V1", "V2", "V9", "A1"),
                "clips": [{"id": "av", "source": av, "track": "V1", "start": 0, "duration": 100, "streams": "video"}],
                "markers": [{"at": 50, "label": "probe", "color": "Green"}]}
        first = apply_edit(backend, spec, fps)
        made = [int(g.get("frame", -1)) for g in client.get_guides() or []]
        spec["markers"] = []
        second = apply_edit(backend, spec, fps)
        frames = [int(g.get("frame", -1)) for g in client.get_guides() or []]
        step("delete a marker (row 13)", first.ok and 50 in made and second.ok and 50 not in frames,
             f"first: {first.summary}; guides at {made}; second: {second.summary}; guides now at {frames}")
    run("delete a marker (row 13)", marker)

    groups = lines_to_captions([(1, 2.5, "Zażółć gęślą jaźń"), (3, 4.5, "Cześć,\nświecie")])
    subs = caption_spec(groups, fps)

    def import_subtitles():
        path = work / "captions_pl.srt"
        path.write_text(subs["srt"], encoding="utf-8")
        ok = client.import_subtitle(str(path), 0, "UTF-8")
        got = client.get_subtitles()
        want = [(e["start_frame"], e["end_frame"], e["text"]) for e in subs["events"]]
        have = [(int(s.get("startFrame", -1)), int(s.get("endFrame", -1)), str(s.get("text", ""))) for s in got]
        close = len(have) >= len(want) and all(abs(a[0] - b[0]) <= 1 and abs(a[1] - b[1]) <= 1 and a[2] == b[2]
                                               for a, b in zip(sorted(have), want))
        step("import subtitles (row 22)", bool(ok) and close, f"want {want}; have {have}")
    run("import subtitles (row 22)", import_subtitles)

    def add_one():
        sid = client.add_subtitle(200, 250, "pierwsza linia\ndruga linia", 0)
        got = [s for s in client.get_subtitles() if int(s.get("id", -2)) == int(sid)]
        step("add one subtitle (row 23)", sid is not None and int(sid) >= 0 and len(got) == 1
             and int(got[0].get("startFrame", -1)) == 200 and "druga linia" in str(got[0].get("text", "")),
             f"id {sid}; read back {got} (end frame exclusive if endFrame == 250)")
    run("add one subtitle (row 23)", add_one)

    def caption_titles():
        out = caption_spec(groups, fps, mode="titles", out_dir=work / "caption_titles", track="V2",
                           frame_size=size)
        spec = {"tracks": tracks("V1", "V2", "V9", "A1"), "clips": out["clips"]}
        r = apply_edit(backend, spec, fps)
        ids = [c["id"] for c in describe(KdenliveBackend(client))["clips"]]
        step("caption titles (row 24)", r.ok and all(c["id"] in ids for c in out["clips"]),
             f"{r.summary}; look at frames 25 and 75 in the monitor: text low in the frame")
    run("caption titles (row 24)", caption_titles)

    failed = [name for name, ok, _ in base.RESULTS if not ok]
    print(f"{'PASS' if not failed else 'FAIL'}  smoke av: {len(base.RESULTS) - len(failed)} of "
          f"{len(base.RESULTS)} step(s) passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
