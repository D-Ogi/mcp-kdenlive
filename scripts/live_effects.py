"""Live rows of clip effects (LIVE_TEST.md rows 27 to 30, 32, 35, 42), one step per row.

    python scripts/live_effects.py --work F:/kdenlive-work/tmp/live_all/live_effects

Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive (live_all.py makes one).
Each step prints PASS or FAIL with its row; the exit code is 0 only when every step passes.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rowsteps import Live, Steps, said  # noqa: E402

from mcp_kdenlive.edit import apply_edit  # noqa: E402
from mcp_kdenlive.edit.animate import same_param  # noqa: E402
from mcp_kdenlive.edit.effects import canonical_effects  # noqa: E402
from mcp_kdenlive.edit.recipes import add_entrance  # noqa: E402
from mcp_kdenlive.edit.sound import duck  # noqa: E402

LOOKS_THE_SAME = 20.0  # worst 16 x 9 block, mean luma difference (0-255), Kdenlive against melt

steps = Steps()
live: Live


def ids(clip_id: str) -> list[str]:
    return list(live.client.get_clip_effect_ids(live.kid(clip_id)) or [])


def mlt_ids(effects: list[dict], duration: int) -> list[str]:
    entries, _ = canonical_effects(effects, live.fps, duration, live.size)
    return [e["mlt"]["kdenlive"] for e in entries]


@steps.add(27, "the effect stack reads back in order and a reorder puts the effect last")
def order():
    live.clear()
    src = live.solid("grey", "gray")
    b = {"id": "b", "effect": "brightness", "params": {"level": 1.2}}
    s = {"id": "s", "effect": "saturation", "params": {"amount": 0.5}}
    clip = {"id": "fx", "source": src, "track": "V1", "start": 0, "duration": 50}
    r1 = live.apply([dict(clip, effects=[b, s])])
    first = ids("fx")
    r2 = live.apply([dict(clip, effects=[s, b])])
    second = ids("fx")
    want1, want2 = mlt_ids([b, s], 50), mlt_ids([s, b], 50)
    ok = r1.ok and r2.ok and [i for i in first if i in want1] == want1 and [i for i in second if i in want2] == want2
    return ok, f"{first} -> {second}; wanted {want1} -> {want2}; {said(r1)}; {said(r2)}"


@steps.add(28, "an effect with enabled false is switched off (disable=1) and the frame shows the clip without it")
def disabled():
    live.clear()
    src = live.solid("grey", "gray")
    e = {"id": "dark", "effect": "brightness", "params": {"level": 0.2}, "enabled": False}
    spec_clips = [{"id": "off", "source": src, "track": "V1", "start": 0, "duration": 50, "effects": [e]}]
    r = live.apply(spec_clips)
    [mlt_id] = mlt_ids([e], 50)
    flag = str(live.client.get_effect_param(live.kid("off"), mlt_id, "disable"))
    diff, detail = live.frame_difference({"tracks": [{"id": "V1", "kind": "video"}], "clips": spec_clips}, 25, "off")
    return r.ok and flag == "1" and diff < LOOKS_THE_SAME, f"disable {flag!r}; {detail}"


@steps.add(29, "fade_in from transparent keeps its alpha string and plays over the track below")
def fade_alpha():
    live.clear()
    below, above = live.solid("blue", "blue"), live.solid("red", "red")
    e = {"id": "in", "effect": "fade_in", "params": {"duration": 20, "from": "transparent"}}
    spec_clips = [{"id": "bg", "source": below, "track": "V1", "start": 0, "duration": 50},
                  {"id": "fg", "source": above, "track": "V2", "start": 0, "duration": 50, "effects": [e]}]
    r = live.apply(spec_clips)
    entries, _ = canonical_effects([e], live.fps, 50, live.size)
    want = entries[0]["mlt"]["properties"].get("alpha")
    got = str(live.client.get_effect_param(live.kid("fg"), "fade_from_black", "alpha"))
    spec = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}], "clips": spec_clips}
    diff, detail = live.frame_difference(spec, 10, "fade")
    ok = r.ok and want is not None and same_param(got, want) and diff < LOOKS_THE_SAME
    return ok, f"alpha {got!r}, set {want!r}; {detail}"


@steps.add(30, "a placebo.shader effect from convert_shadertoy loads and draws")
def shader():
    from mcp_kdenlive.shaders.library import library_effect
    live.clear()
    eff = library_effect("vignette", live.work / "shaders")
    e = {"id": "vig", "effect": "placebo.shader", "shader": Path(eff.hook_path).resolve().as_posix()}
    spec_clips = [{"id": "sh", "source": live.solid("white", "white"), "track": "V1", "start": 0, "duration": 50,
                   "effects": [e]}]
    r = live.apply(spec_clips)
    diff, detail = live.frame_difference({"tracks": [{"id": "V1", "kind": "video"}], "clips": spec_clips}, 25, "shader")
    loaded = [i for i in ids("sh") if i == "placebo.shader" or i.startswith("gen.")]  # a library shader: gen.<name>
    return r.ok and bool(loaded) and diff < LOOKS_THE_SAME, f"ids {ids('sh')}; {detail}"


@steps.add(32, "a duck envelope keeps its volume string, and a constant volume is the set_clip_volume level")
def volume():
    live.clear()
    clip = {"id": "music", "source": live.tone(), "track": "A1", "start": 0, "duration": 100}
    r1 = live.apply([dict(clip, volume=-6)])
    level = live.client.get_effect_param(live.kid("music"), "volume", "level")
    vol = live.client.get_clip_volume(live.kid("music"))
    env = duck([(40, 60)], live.fps, depth=-12)
    r2 = live.apply([dict(clip, animate=[env])])
    keyed = str(live.client.get_effect_param(live.kid("music"), "volume", "level"))
    ok = r1.ok and r2.ok and same_param(str(level), "-6") and abs(float(vol) + 6) < 0.1 and ";" in keyed
    return ok, f"constant: level {level!r}, get_clip_volume {vol!r}; envelope: {keyed[:80]!r}"


@steps.add(35, "the built-in volume of a fresh sound clip never shows as a managed effect")
def builtin_volume():
    live.clear()
    clip = {"id": "tone", "source": live.av(), "track": "V1", "start": 0, "duration": 50}
    r = live.apply([clip])
    fx_ids = ids("tone.audio") if live.kid("tone.audio") is not None else []
    clips = live.clips()
    shown = [e for c in clips.values() for e in c.get("effects") or [] if e.get("managed", True)]
    again = apply_edit(live.fresh(), {"tracks": [{"id": t, "kind": "audio" if t[0] == "A" else "video"}
                                                 for t in ("V1", "V2", "A2", "A1")], "clips": [clip]}, live.fps)
    ok = r.ok and not shown and again.ok and not again.operations
    return ok, f"effect ids of the sound part {fx_ids}; managed effects in describe {shown}; second apply {again.summary}"


@steps.add(42, "blur_in on a title keeps av.planes=15 and av.sigmaV on avfilter.gblur")
def gblur():
    from mcp_kdenlive.text import title_clip
    live.clear()
    t = title_clip("BLUR", "Arial", 120, live.work / "titles", live.fps, clip_id="t", track="V2", start=0,
                   duration=50, frame_size=live.size)
    t = add_entrance(t, "blur_in", live.fps)
    r = live.apply([t])
    k = live.kid("t")
    entries, _ = canonical_effects(t["effects"], live.fps, 50, live.size)
    props = next(e["mlt"]["properties"] for e in entries if e["mlt"]["kdenlive"] == "avfilter.gblur")
    planes = str(live.client.get_effect_param(k, "avfilter.gblur", "av.planes"))
    sigma_v = str(live.client.get_effect_param(k, "avfilter.gblur", "av.sigmaV"))
    ok = r.ok and same_param(planes, str(props.get("av.planes"))) and "15" in planes \
        and same_param(sigma_v, str(props.get("av.sigmaV")))
    return ok, f"av.planes {planes!r}, av.sigmaV {sigma_v[:60]!r} (set {str(props.get('av.sigmaV'))[:60]!r})"


@steps.add(73, "a thin picture shrunk by the transform (qtblend) draws in Kdenlive as in the preview")
def thin_picture():
    from PIL import Image

    from mcp_kdenlive.preview import thin_pictures
    live.clear()
    src = live.work / "thin_rule_3000x30.png"
    Image.new("RGBA", (3000, 30), (255, 255, 255, 255)).save(src)
    spec_clips = [{"id": "bg", "source": live.solid("black", "black"), "track": "V1", "start": 0, "duration": 50},
                  {"id": "rule", "source": src.as_posix(), "track": "V2", "start": 0, "duration": 50,
                   "animate": [{"property": "scale", "keyframes": [{"at": 0, "value": 0.25}]}]}]
    spec = {"frame_size": list(live.size), "tracks": [{"id": "V1", "kind": "video"}, {"id": "V2", "kind": "video"}],
            "clips": spec_clips}
    flagged = [p.message for p in thin_pictures(spec, live.fps)]
    r = live.apply(spec_clips)
    diff, detail = live.frame_difference(spec, 25, "thin")
    return r.ok and bool(flagged) and diff < LOOKS_THE_SAME, f"flagged {flagged[:1]}; {detail}"


def main() -> int:
    global live
    live = Live("live_effects", "F:/kdenlive-work/tmp/live_effects")
    return steps.run("effects")


if __name__ == "__main__":
    sys.exit(main())
