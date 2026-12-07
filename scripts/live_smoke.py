"""Smoke test of KdenliveBackend against a running Kdenlive (see docs/agent-guide/LIVE_TEST.md).

Run it with an EMPTY, SAVED project open in the patched Kdenlive:

    python scripts/live_smoke.py --work F:/kdenlive-work/tmp/live_smoke

It makes three colour clips and a sine tone with ffmpeg, writes a title file, then:
connect, snapshot, apply the SKILL.md worked example, describe (compared with
MemoryBackend), apply again (expects no changes and no new undo step), undo the apply,
and prints one PASS or FAIL line per step, plus the facts the guesses in
kdenlive_backend.py depend on. Exit code 0 only when every step passes.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import traceback
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
API = Path(os.environ.get("KDENLIVE_API_DIR", ROOT.parent / "kdenlive-api"))  # as server.py: sibling repo
if API.is_dir():
    sys.path.insert(0, str(API))

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, format_problems  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend, save  # noqa: E402

FPS_FALLBACK = 25
RESULTS: list[tuple[str, bool, str]] = []


def step(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((name, ok, detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f": {detail}" if detail else ""), flush=True)
    return ok


def info(text: str) -> None:
    print(f"INFO  {text}", flush=True)


class _Sounds:
    """The fake's audio_sources: files that have sound (a .wav, or the test video with sound)."""

    def __contains__(self, path) -> bool:
        p = str(path).lower()
        return p.endswith((".wav", ".mp3", ".aac")) or "av_" in Path(p).name

    def __iter__(self):
        return iter(())


def fake_client(project: Path):
    """``LIVE_FAKE=1``: the scripts run against ``tests/fake_kdenlive.py`` (how the steps are written and
    tested before a live run). Steps on calls the fake does not model fail with the missing method."""
    sys.path.insert(0, str(ROOT / "tests"))
    from fake_kdenlive import FakeClientWithUndoGroup
    project.parent.mkdir(parents=True, exist_ok=True)
    client = FakeClientWithUndoGroup(project_path=project, audio_sources=_Sounds())
    def render_timeline_frame(frame, width, height, output_path):
        """The fake's monitor: melt draws what ``describe`` reads from the fake timeline (no subtitles)."""
        import shutil as _shutil

        from PIL import Image

        from mcp_kdenlive.preview import render_frames
        spec = describe(KdenliveBackend(client))
        spec["clips"] = [c for c in spec["clips"] if not c.get("partner_of")]
        got = render_frames(spec, [frame], Path(output_path).parent / "fake_monitor", client.fps,
                            frame_size=client.size).paths[frame]
        Image.open(got).convert("RGB").resize((width, height)).save(output_path, "JPEG", quality=95)
        _shutil.rmtree(Path(output_path).parent / "fake_monitor", ignore_errors=True)
        return output_path

    client.render_timeline_frame = render_timeline_frame
    for audio in (True, True, False, False):  # Kdenlive's new project: A2, A1, V1, V2 without own names
        client.add_track("", audio)
    # Kdenlive counts audio tracks from the top: the bottom one is A2 (live, 2026-12-07). The fake counts
    # them in the order they were added, which made the bottom one A1.
    audio = sorted((t for t in client.tracks if t["audio"]), key=lambda t: t["position"])
    for k, t in enumerate(audio):
        t["tag"] = f"A{len(audio) - k}"
    client.undo_stack.clear()
    client.log.clear()
    return client


def connect(work: Path, name: str):
    """Connect, answer known modal dialogs FIRST (they block every call), and save an untitled project
    as ``work/<name>.kdenlive`` (save_project returns False for it). Returns client, backend, fps, size, path."""
    if os.environ.get("LIVE_FAKE"):
        client = fake_client(work / f"{name}.kdenlive")
    else:
        from kdenlive_api.dbus_client import KdenliveDBus
        client = KdenliveDBus()
    backend = KdenliveBackend.connect(client)
    for d in backend.dismissed:
        info(f"dialog {d.get('title')!r}: pressed {d.get('pressed')!r}")
    fps = float(client.get_project_fps() or FPS_FALLBACK)
    size = (int(client.get_project_resolution_width()), int(client.get_project_resolution_height()))
    project = client.get_project_path() or save(client, work / f"{name}.kdenlive")
    return client, backend, fps, size, project


def make_media(work: Path, fps: float, size: tuple[int, int]) -> dict[str, str]:
    work.mkdir(parents=True, exist_ok=True)
    ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
    media = {}
    for name, colour in (("shot1", "red"), ("shot2", "green"), ("shot3", "blue")):
        out = work / f"{name}.mp4"
        if not out.exists():
            subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                            f"color=c={colour}:s={size[0]}x{size[1]}:r={fps}:d=8", "-an", "-pix_fmt", "yuv420p",
                            str(out)], check=True)
        media[name] = out.as_posix()
    song = work / "song.wav"
    if not song.exists():
        rate = 48000
        with wave.open(str(song), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                                   for i in range(rate * 12)))
    media["song"] = song.as_posix()
    title = work / "title.kdenlivetitle"
    w, h = size
    title.write_text(
        f'<kdenlivetitle width="{w}" height="{h}" LC_NUMERIC="C" duration="125" out="124">'
        f'<item type="QGraphicsTextItem" z-index="0"><position x="{w // 2 - 300}" y="{h // 2 - 60}">'
        f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
        f'<content font="Arial" font-pixel-size="96" font-weight="700" font-color="255,255,255,255" '
        f'alignment="4">Smoke test</content></item>'
        f'<startviewport rect="0,0,{w},{h}"/><endviewport rect="0,0,{w},{h}"/>'
        f'<background color="0,0,0,0"/></kdenlivetitle>\n', encoding="utf-8")
    media["title"] = title.as_posix()
    return media


def worked_example(media: dict[str, str]) -> dict:
    return {
        "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}, {"id": "A1", "kind": "audio"}],
        "clips": [
            {"id": "song", "source": media["song"], "track": "A1", "start": 0, "duration": "10s"},
            {"id": "shot1", "source": media["shot1"], "track": "V1", "start": "beat:0", "duration": "4s"},
            {"id": "shot2", "source": media["shot2"], "track": "V1", "start": "beat:8", "duration": "3s"},
            {"id": "shot3", "source": media["shot3"], "track": "V1", "start": "beat:14", "duration": "3s"},
            {"id": "title", "source": media["title"], "track": "V2", "start": "beat:2", "duration": "3s",
             "animate": [
                 {"property": "opacity", "keyframes": [
                     {"at": 0, "value": 0}, {"at": "0.4s", "value": 1, "ease": "power2.out"},
                     {"at": "2.6s", "value": 1}, {"at": "3s", "value": 0, "ease": "power2.in"}]},
                 {"property": "y", "from": 80, "to": 0, "duration": "0.4s", "ease": "power2.out"}]},
        ],
        "markers": [{"at": "beat:8", "label": "drop", "color": "Red"}],
    }


def managed_only(snap: dict) -> dict:
    out = dict(snap)
    out["clips"] = [c for c in snap["clips"] if c["managed"]]
    out["markers"] = [m for m in snap["markers"] if m["managed"]]
    out["tracks"] = [t for t in snap["tracks"] if t["id"] in ("V1", "V2", "A1")]
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=os.environ.get("LIVE_SMOKE_DIR", "F:/kdenlive-work/tmp/live_smoke"),
                        help="folder for the generated media")
    args = parser.parse_args()
    context = {"bpm": 120, "beat_offset": "0s"}

    try:
        client, backend, fps, size, project = connect(Path(args.work), "smoke")
        step("connect", True, f"{fps} fps, {size[0]}x{size[1]}, project {project!r}")
    except Exception as exc:  # noqa: BLE001
        step("connect", False, f"{exc}")
        return 1
    info(f"identity path: {backend.identity}; undo_status: {client.undo_status()}")

    try:
        before = describe(backend)
        ok = not before["clips"]
        step("snapshot", ok, f"{len(before['tracks'])} track(s) {[t['id'] for t in before['tracks']]}, "
                             f"{len(before['clips'])} clip(s)" + ("" if ok else "; open an EMPTY project"))
        if not ok:
            return 1
        names = [client.get_track_name(t["id"]) for t in client.get_all_tracks_info()]
        ids = [t["id"] for t in before["tracks"]]
        step("default tracks are named by their tag (row 3)",
             bool(ids) and all(re.fullmatch(r"[VA]\d+", i) for i in ids) and not any(names),
             f"ids {ids}; own names {names}")
    except Exception:  # noqa: BLE001
        step("snapshot", False, traceback.format_exc(limit=3))
        return 1

    media = make_media(Path(args.work), fps, size)
    spec = worked_example(media)
    memory = MemoryBackend(fps=fps, frame_size=size)
    for t in before["tracks"]:
        memory.add_manual_track(t["id"], t["kind"])
    apply_edit(memory, spec, fps, context)

    index0 = client.undo_status().get("index")
    result = apply_edit(backend, spec, fps, context, label="live smoke")
    step("apply", result.ok, result.summary if result.ok else format_problems(result.problems))
    if not result.ok:
        return 1
    index_after = client.undo_status().get("index")
    index0, index_after = (int(i) if i is not None else None for i in (index0, index_after))
    recorded = backend._last_apply["steps"] if backend._last_apply else None
    step("the undo steps of an apply are counted from undo_status (row 1)",
         recorded is not None and index0 is not None and index_after - index0 == recorded,
         f"undo index {index0} -> {index_after}; steps recorded {recorded}")
    partners = {k: v for k, v in backend.partners.items() if v}
    step("colour clips without sound have no grouped sound part (row 9)",
         not any(partners.get(c) for c in ("shot1", "shot2", "shot3")), f"partners {partners}")
    bins = set(client.get_all_clip_ids())
    placed = {str(c.get("binId")) for t in client.get_all_tracks_info()
              for c in client.get_clips_on_track(t["id"]) or []}
    step("import_media gives bin clip ids (row 18)", bool(placed) and placed <= {str(b) for b in bins},
         f"placed from {sorted(placed)}; bin {sorted(map(str, bins))[:10]}")
    info(f"identity report: {json.dumps(backend.identity_report())}")

    live_snap = managed_only(describe(KdenliveBackend(client)))
    mem_snap = managed_only(describe(memory))
    same = live_snap["clips"] == mem_snap["clips"] and live_snap["markers"] == mem_snap["markers"]
    detail = ""
    if not same:
        mem = {c["id"]: c for c in mem_snap["clips"]}
        diffs = [f"{c['id']}.{k}: live {c.get(k)!r} memory {mem.get(c['id'], {}).get(k)!r}"
                 for c in live_snap["clips"] for k in ("track", "start", "duration", "in", "speed", "animation")
                 if c.get(k) != mem.get(c["id"], {}).get(k)]
        detail = "; ".join(diffs[:8]) or f"markers live {live_snap['markers']} memory {mem_snap['markers']}"
    step("describe matches MemoryBackend: inserts, resizes, slips and moves read back (rows 7, 8, 19)", same, detail)
    v2 = client.get_clips_on_track(backend._track_ids.get("V2", -1)) or []
    step("the title file plays as a title on V2 (row 6)", len(v2) == 1 and
         str(client.get_timeline_clip_info(int(v2[0]["id"])).get("url", "")).endswith(".kdenlivetitle"),
         f"V2 clips {[c.get('id') for c in v2]}")
    for c in v2:
        kid = int(c["id"])
        rect = str(client.get_effect_param(kid, "qtblend", "rect"))
        names = client.get_clip_effects(kid)
        ids = client.get_clip_effect_ids(kid) if callable(getattr(client, "get_clip_effect_ids", None)) else None
        step("the transform is qtblend with a keyed rect (row 10)", "=" in rect and ";" in rect, f"rect {rect[:60]!r}")
        step("get_clip_effect_ids gives ids, get_clip_effects display names (row 11)",
             ids is not None and "qtblend" in ids, f"ids {ids}; names {names}")
    guides = client.get_guides()
    red = [g for g in guides if g.get("comment") == "drop"]
    step("a Red marker is guide category 5 (row 12)", len(red) == 1 and int(red[0].get("category", -1)) == 5,
         f"guides {guides}")

    index1 = client.undo_status().get("index")
    bin_before = sorted(map(str, client.get_all_clip_ids()))
    again = apply_edit(KdenliveBackend(client), spec, fps, context, label="live smoke again")
    index2 = client.undo_status().get("index")
    bin_after = sorted(map(str, client.get_all_clip_ids()))
    step("import_media gives the bin id of a file already in the bin (row 5)", bin_before == bin_after,
         f"bin {len(bin_before)} -> {len(bin_after)} clip(s)")
    step("apply again changes nothing", again.ok and not again.operations and index1 == index2,
         f"{again.summary} (undo index {index1} -> {index2})" if again.ok else format_problems(again.problems))

    steps = backend.undo_last_apply()
    after = describe(KdenliveBackend(client))
    gone = not after["clips"] and not [m for m in after["markers"] if m["managed"]]
    step("undo the apply also undoes guides and effects (row 2)", gone, f"undo({steps}); {len(after['clips'])} clip(s), "
                                 f"{len(after['markers'])} marker(s) left; undo index {client.undo_status().get('index')}")

    def saved_property():
        key, value = "kdenlive_agent_live_check", "row 17"
        client.set_project_property(key, value)
        saved = client.save_project()
        text = Path(client.get_project_path()).read_text(encoding="utf-8", errors="replace")
        step("a project property is saved in the project file (row 17)",
             client.get_project_property(key) == value and bool(saved) and key in text,
             f"read back {client.get_project_property(key)!r}; saved {saved}; in file {key in text}")
    try:
        saved_property()
    except Exception:  # noqa: BLE001
        step("a project property is saved in the project file (row 17)", False,
             traceback.format_exc(limit=3).strip().replace("\n", " | "))

    failed = [name for name, ok, _ in RESULTS if not ok]
    print(f"{'PASS' if not failed else 'FAIL'}  smoke: {len(RESULTS) - len(failed)} of {len(RESULTS)} step(s) passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
