"""Live rows of titles, vector clips, shaders and paths (LIVE_TEST.md rows 25, 41, 43, 50, 55, 57 to 59, 76).

    python scripts/live_titles.py --work F:/kdenlive-work/tmp/live_all/live_titles

Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive (live_all.py makes one).
Each step prints PASS or FAIL with its row; the exit code is 0 only when every step passes. What only
a person can see in a dialog (Glaxnimate's editor, the subtitle editor, the title editor) is checked
through the data Kdenlive gives back and a frame of the timeline compared with melt.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rowsteps import Live, Steps, said, tracks  # noqa: E402

LOOKS_THE_SAME = 20.0  # worst 16 x 9 block, mean luma difference (0-255), Kdenlive against melt
POLISH = "Zażółć gęślą"

steps = Steps()
live: Live


def spec_of(clips: list[dict], ids=("V1", "V2")) -> dict:
    return {"tracks": tracks(*ids), "clips": clips}


@steps.add(25, "a vector .json imports as a clip with the scene's length and draws over the track below")
def vector():
    from mcp_kdenlive.vector import builders
    from mcp_kdenlive.vector.render import vector_clip
    live.clear()
    scene = builders.bar_chart([1, 2, 3], size=live.size, fps=live.fps)
    chart = vector_clip(scene, "chart", "V2", 0, live.work / "vector", live.fps, frame_size=live.size)
    bg = {"id": "bg", "source": live.solid("blue", "blue"), "track": "V1", "start": 0, "duration": chart["duration"]}
    r = live.apply([bg, chart])
    length = int((live.client.get_timeline_clip_info(live.kid("chart")) or {}).get("duration", -1))
    mid = chart["duration"] - 5
    diff, detail = live.frame_difference(spec_of([bg, chart]), mid, "vector")
    ok = r.ok and length == chart["duration"] and diff < LOOKS_THE_SAME
    return ok, f"{said(r)}; length {length} (scene {chart['duration']}); {detail}; Edit Animation: not checked here"


@steps.add(41, "a kinetic title from pieces_title opens and draws each piece where melt does")
def kinetic_titles():
    from mcp_kdenlive.text import kinetic_text
    live.clear()
    w, h = live.size
    kt = kinetic_text("Arrive slow", "Arial", 96, (w * 0.1, h * 0.4, w * 0.8, h * 0.2), live.work / "kt", live.fps,
                      start=0, by="word", entrance="fade_up", exit=None, hold="1s", mode="titles",
                      tracks=["V2", "V3", "V4", "V5"], frame_size=live.size)
    ids = ("V1", *kt.tracks)
    r = live.apply(kt.clips, track_ids=ids + ("A2", "A1"))
    landed = kt.duration - 5
    diff, detail = live.frame_difference(spec_of(kt.clips, ids), landed, "kinetic")
    return r.ok and diff < LOOKS_THE_SAME, f"{said(r)}; {detail}"


@steps.add(43, "a 12-letter kinetic text on 13 title tracks applies in one go")
def many_tracks():
    import time

    from mcp_kdenlive.text import kinetic_text
    live.clear()
    w, h = live.size
    names = [f"V{i}" for i in range(2, 16)]
    kt = kinetic_text("KINETICLINES", "Arial", 96, (w * 0.1, h * 0.4, w * 0.8, h * 0.2), live.work / "kt12",
                      live.fps, start=0, by="letter", entrance="pop", exit="blur_out", stagger=1, mode="titles",
                      tracks=names, frame_size=live.size)
    ids = ("V1", *kt.tracks)
    t0 = time.perf_counter()
    r = live.apply(kt.clips, track_ids=ids + ("A2", "A1"))
    seconds = time.perf_counter() - t0
    got = [c for c in live.clips().values() if c["track"] in kt.tracks]
    return r.ok and len(got) == len(kt.clips), (f"{said(r)}; {len(kt.tracks)} tracks, {len(kt.clips)} clips, "
                                                 f"{len(got)} read back, {seconds:.1f} s")


@steps.add(50, "an .ass with override tags imports as subtitles that keep the tags and draws as melt does")
def ass_import():
    from mcp_kdenlive.text import kinetic_text
    live.clear()
    w, h = live.size
    kt = kinetic_text("Polskie słowa", "Arial", 96, (w * 0.1, h * 0.4, w * 0.8, h * 0.2), live.work / "ass",
                      live.fps, start=0, by="letter", entrance="pop", exit=None, hold="1s", mode="ass",
                      frame_size=live.size)
    bg = {"id": "bg", "source": live.solid("blue", "blue"), "track": "V1", "start": 0, "duration": kt.duration}
    r = live.apply([bg])
    imported = live.client.import_subtitle(kt.ass_path, 0, "UTF-8")
    subs = live.client.get_subtitles() or []
    tagged = [s for s in subs if "{\\" in str(s.get("text", ""))]
    frame = min(6, kt.duration - 1)  # during the entrance
    diff, detail = live.frame_difference(spec_of([bg], ("V1",)), frame, "ass", subtitles=[kt.ass_path])
    ok = r.ok and bool(imported) and len(subs) >= len(kt.events) and len(tagged) == len(subs) and diff < LOOKS_THE_SAME
    return ok, f"imported {imported}; {len(subs)} subtitle(s) for {len(kt.events)} event(s), {len(tagged)} with tags; {detail}"


@steps.add(55, "footage, a title, a vector clip and a shader from a folder with Polish letters draw as melt does")
def polish_paths():
    from mcp_kdenlive.shaders.library import library_effect
    from mcp_kdenlive.text import title_clip
    from mcp_kdenlive.vector import builders
    from mcp_kdenlive.vector.render import vector_clip
    live.clear()
    folder = live.work / POLISH
    folder.mkdir(parents=True, exist_ok=True)
    footage = folder / "ujęcie.mp4"
    if not footage.exists():
        shutil.copyfile(live.solid("green", "green"), footage)
    hook = Path(library_effect("vignette", folder).hook_path).resolve().as_posix()
    title = title_clip("Zażółć", "Arial", 120, folder, live.fps, clip_id="napis", track="V2", start=50, duration=50,
                       frame_size=live.size)
    chart = vector_clip(builders.bar_chart([1, 2], size=live.size, fps=live.fps), "wykres", "V2", 100, folder,
                        live.fps, frame_size=live.size)
    clips = [{"id": "film", "source": footage.as_posix(), "track": "V1", "start": 0, "duration": 200,
              "effects": [{"id": "vig", "effect": "placebo.shader", "shader": hook}]}, title, chart]
    r = live.apply(clips)
    diffs = {f: live.frame_difference(spec_of(clips), f, "polish")[0] for f in (25, 75, 100 + chart["duration"] - 5)}
    return r.ok and max(diffs.values()) < LOOKS_THE_SAME, f"{said(r)}; frames {diffs}"


@steps.add(57, "generator clips become colour clips that the shader draws on; an overlay composites with alpha")
def generators():
    from mcp_kdenlive.shaders.library import generator_clip
    live.clear()
    out = live.work / "generators"
    under = generator_clip("gradient_drift", "drift", "V1", 0, 50, out_dir=out, frame_size=live.size)
    over = generator_clip("vignette", "vig", "V2", 0, 50, out_dir=out, frame_size=live.size)
    r = live.apply([under, over])
    url = str((live.client.get_timeline_clip_info(live.kid("drift")) or {}).get("url", ""))
    diff, detail = live.frame_difference(spec_of([under, over]), 25, "generators")
    ok = r.ok and url.lower().startswith("0x") and diff < LOOKS_THE_SAME
    return ok, f"{said(r)}; url {url!r}; {detail}"


@steps.add(58, "capabilities reads Kdenlive's effect ids: every friendly effect Kdenlive has reads as present")
def capabilities_ids():
    from mcp_kdenlive.checks.capabilities import capabilities
    from mcp_kdenlive.edit.effects import EFFECTS
    have = {str(e.get("id")) for e in live.client.get_available_effects() or []}
    cap = capabilities(live.backend)
    wrong = [name for name, spec in EFFECTS.items() if spec.kdenlive in have and not cap.effects.get(name)]
    ok = bool(have) and not wrong
    return ok, f"{len(have)} Kdenlive effect ids; present but read as missing: {wrong or 'none'}"


@steps.add(59, "a reframed title has the new size, the wrapped lines and the text centred")
def reframed_title():
    import re

    from mcp_kdenlive.text import title_clip
    from mcp_kdenlive.variants import reframe
    live.clear()
    long_title = title_clip("A title long enough to wrap on a phone", "Arial", 96, live.work / "reframe", live.fps,
                            clip_id="long", track="V2", start=0, duration=50, frame_size=live.size)
    tall = reframe({"frame_size": list(live.size), "tracks": tracks("V1", "V2"), "clips": [long_title]}, (1080, 1920),
                   out_dir=live.work / "reframe_9x16")
    clip = tall.spec["clips"][0]
    r = live.apply([clip])
    bin_id = str((live.client.get_timeline_clip_info(live.kid("long")) or {}).get("binId", ""))
    xml = live.client.get_title_xml(bin_id) if bin_id else ""
    import xml.etree.ElementTree as ET

    from mcp_kdenlive.text.kinetic import ink_shift
    size_ok = 'width="1080"' in xml and 'height="1920"' in xml
    centres = []  # since E25 a wrapped title is one item per line, each centred by its ink
    try:
        items = [i for i in ET.fromstring(xml).iter("item") if i.get("type") == "QGraphicsTextItem"]
    except ET.ParseError:
        items = []
    for item in items:
        c, pos = item.find("content"), item.find("position")
        for line in (c.text or "").split("\n"):
            shift = ink_shift(line, c.get("font", "Arial"), float(c.get("font-pixel-size", 0) or 0),
                              int(c.get("font-weight", 400) or 400))
            centres.append(float(pos.get("x")) + float(c.get("box-width", 0)) / 2 + shift)
    ok = r.ok and size_ok and len(centres) >= 2 and all(abs(x - 540) <= 2 for x in centres)
    return ok, (f"{said(r)}; size {size_ok}; {len(centres)} line(s); ink centre x of each line "
                f"{[round(x) for x in centres]} (frame centre 540)")


@steps.add(76, "lower_third as it comes: the colour bar's mask slides in as in the preview; a second apply changes "
               "nothing")
def lower_third_bar():
    from mcp_kdenlive.text import title_clip
    live.clear()
    name = title_clip("NOVA", "Arial", 60, live.work / "lower_third", live.fps, clip_id="name",
                      box=(160, 850, 920, 90), frame_size=live.size)
    clips = [{"component": "lower_third", "id": "lt", "start": 12, "tracks": {"bar": "V1", "text": "V2"},
              "values": {"text_source": name["source"]}}]
    r = live.apply(clips)
    again = live.apply(clips)
    diffs = {f: live.frame_difference(spec_of(clips), f, "lower_third")[0] for f in (13, 17, 25)}
    ok = r.ok and again.ok and not again.operations and all(d < LOOKS_THE_SAME for d in diffs.values())
    return ok, (f"{said(r)}; second apply {len(again.operations)} operation(s); worst block per frame "
                f"{ {f: round(d, 1) for f, d in diffs.items()} }")


def main() -> int:
    global live
    live = Live("live_titles", "F:/kdenlive-work/tmp/live_titles")
    return steps.run("titles")


if __name__ == "__main__":
    sys.exit(main())
