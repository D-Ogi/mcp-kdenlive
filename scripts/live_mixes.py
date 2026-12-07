"""Live rows of mixes and motion keys (LIVE_TEST.md rows 37, 39, 40, 52 to 54, 56, 75), one step per row.

    python scripts/live_mixes.py --work F:/kdenlive-work/tmp/live_all/live_mixes

Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive (live_all.py makes one).
Each step prints PASS or FAIL with its row; the exit code is 0 only when every step passes.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rowsteps import Live, Steps, said, tracks  # noqa: E402

from mcp_kdenlive.edit.animate import same_param  # noqa: E402

LOOKS_THE_SAME = 20.0  # worst 16 x 9 block, mean luma difference (0-255), Kdenlive against melt

steps = Steps()
live: Live


def pair(a_extra=None, b_extra=None, mix=None, a_src=None, b_src=None) -> list[dict]:
    """Two clips on V1 with in point 20, the second after the first with a mix (tests/test_preview.py::mixed_pair)."""
    a = {"id": "a", "source": a_src or live.solid("red", "red"), "track": "V1", "start": 0, "duration": 50, "in": 20,
         **(a_extra or {})}
    b = {"id": "b", "source": b_src or live.solid("green", "green"), "track": "V1", "start": "after:a",
         "duration": 50, "in": 20, **({"mix": mix} if mix else {}), **(b_extra or {})}
    return [a, b]


def info(clip_id: str) -> dict:
    return live.client.get_timeline_clip_info(live.kid(clip_id)) or {}


def rect(clip_id: str) -> str:
    return str(live.client.get_effect_param(live.kid(clip_id), "qtblend", "rect"))


def mix_frames(clip_id: str) -> int:
    """The mix length on ``clip_id`` as Kdenlive reads it; 0 when the clip or its mix is not there."""
    kid = live.kid(clip_id)
    if kid is None:
        return 0
    try:
        return int((live.client.get_mix_params(kid) or {}).get("duration", 0))
    except Exception:  # noqa: BLE001 - no clip, no mix
        return 0


def spec_of(clips: list[dict]) -> dict:
    return {"tracks": tracks("V1"), "clips": clips}


@steps.add(37, "a mix of two clips with sound mixes their sound parts at the same positions")
def sound_mix():
    live.clear()
    av = live.av()
    clips = pair(mix={"duration": 12}, a_src=av, b_src=av)
    r = live.apply(clips)
    got = live.clips()
    same = all((got.get(f"{c}.audio", {}).get("start"), got.get(f"{c}.audio", {}).get("duration")) ==
               (got.get(c, {}).get("start"), got.get(c, {}).get("duration")) for c in ("a", "b"))
    parts = live.backend.partners.get("b") or []
    sound = live.client.get_mix_params(parts[0]) if parts else {}
    ok = r.ok and same and int(sound.get("duration", 0)) == 12
    return ok, (f"{said(r)}; a.audio {got.get('a.audio', {}).get('start')}+{got.get('a.audio', {}).get('duration')}, "
                f"b.audio {got.get('b.audio', {}).get('start')}+{got.get('b.audio', {}).get('duration')}; "
                f"mix of the sound part {sound}")


@steps.add(39, "deleting one clip of a mixed pair removes the mix")
def delete_one():
    live.clear()
    clips = pair(mix={"duration": 12})
    r1 = live.apply(clips)
    first = mix_frames("b"), "a" in live.clips()  # E23 c: the mix and clip a are there before the delete
    b = live.kid("b")
    alone = {k: v for k, v in clips[1].items() if k != "mix"}
    r2 = live.apply([dict(alone, start=50)])
    params = live.client.get_mix_params(live.kid("b") or b) if (live.kid("b") or b) is not None else {}
    ok = (r1.ok and first == (12, True) and r2.ok and int(params.get("duration", 0)) == 0
          and "a" not in live.clips())
    return ok, f"before: mix {first[0]}, a there {first[1]}; {said(r2)}; get_mix_params(b) {params}"


@steps.add(40, "set_mix_duration keeps the mix centred on the cut")
def resize_mix():
    live.clear()
    clips = pair(mix={"duration": 13})
    r1 = live.apply(clips)
    cut = 50
    r2 = live.apply(pair(mix={"duration": 8}))
    b_pos = int(info("b").get("position", -1))
    params = live.client.get_mix_params(live.kid("b"))
    want = cut - (8 - 8 // 2)
    ok = r1.ok and r2.ok and int(params.get("duration", 0)) == 8 and b_pos == want
    return ok, f"{said(r2)}; b starts at {b_pos} (wanted {want}); {params}"


@steps.add(75, "a mix of clips with sound is resized and removed with its sound mix; describe shows one mix")
def sound_mix_change():
    """E30: Kdenlive's set_mix_duration and remove_mix change only the mix of the clip they are given."""
    from mcp_kdenlive.edit import apply_edit
    live.clear()
    av = live.av()
    said_all, ok = [], True
    for mix, want in (({"duration": 20}, 20), ({"duration": 12}, 12), (None, 0)):
        r = live.apply(pair(mix=mix, a_src=av, b_src=av))
        parts = live.backend.partners.get("b") or []
        video, sound = mix_frames("b"), (int((live.client.get_mix_params(parts[0]) or {}).get("duration", 0))
                                          if parts else -1)
        got = live.clips()
        mixes = [c for c in got.values() if c.get("mix")]
        same = all((got.get(f"{c}.audio", {}).get("start"), got.get(f"{c}.audio", {}).get("duration")) ==
                   (got.get(c, {}).get("start"), got.get(c, {}).get("duration")) for c in ("a", "b"))
        spec = {"tracks": tracks("V1", "V2", "A2", "A1"), "clips": pair(mix=mix, a_src=av, b_src=av)}
        again = apply_edit(live.fresh(), spec, live.fps, dry_run=True).operations
        step_ok = (r.ok and "one undo step" in r.summary and (video, sound) == (want, want) and same and again == []
                   and len(mixes) == (1 if want else 0))
        ok &= step_ok
        said_all.append(f"mix {want}: {'ok' if step_ok else 'WRONG'} (video {video}, sound {sound}, parts in step "
                        f"{same}, mixes in describe {len(mixes)}, new session {len(again)} change(s); {said(r)})")
    return ok, "; ".join(said_all)


@steps.add(52, "in a mix head the later clip's effects apply and its first motion key is held; the preview agrees")
def mix_head():
    live.clear()
    clips = pair(mix={"duration": 13},
                 b_extra={"effects": [{"id": "grey", "effect": "saturation", "params": {"amount": 0}}],
                          "animate": [{"property": "scale", "from": 0.5, "to": 1, "duration": 10}]})
    r = live.apply(clips)
    diffs = {f: live.frame_difference(spec_of(clips), f, "mix_head")[0] for f in (44, 48, 52, 55)}
    return r.ok and max(diffs.values()) < LOOKS_THE_SAME, f"{said(r)}; worst block difference per frame {diffs}"


@steps.add(53, "motion keys are source frames: with in 20 the rect starts at key 20 and the move starts at the cut")
def source_keys():
    live.clear()
    clip = {"id": "m", "source": live.solid("red", "red"), "track": "V1", "start": 0, "duration": 50, "in": 20,
            "animate": [{"property": "x", "from": 0, "to": 100, "duration": 10, "ease": "none"}]}
    r = live.apply([clip])
    keys = rect("m")
    first = keys.split(";")[0].split("=")[0].rstrip("|~hgabcdefijklmnopqrstuvwxyz")
    diffs = {f: live.frame_difference(spec_of([clip]), f, "keys")[0] for f in (0, 5)}
    ok = r.ok and first == "20" and max(diffs.values()) < LOOKS_THE_SAME
    return ok, f"{said(r)}; rect {keys[:80]!r}; first key {first!r}; frames {diffs}"


@steps.add(54, "the keys of an animated pair read the same after a mix is added, resized and removed")
def keys_through_mixes():
    live.clear()
    move = {"animate": [{"property": "x", "from": 0, "to": 100, "duration": 20, "ease": "none"}]}
    clips = pair(a_extra=move, b_extra=move)
    r0 = live.apply(clips)
    before = {c: rect(c) if live.kid(c) is not None else "" for c in ("a", "b")}
    keyed = all(";" in before[c] and "=" in before[c] for c in before)  # E23 c: animated keys, not empty
    seen = []
    for mix in ({"duration": 12}, {"duration": 6}, None):
        r = live.apply(pair(a_extra=move, b_extra=move, mix=mix))
        now = {c: rect(c) if live.kid(c) is not None else "" for c in ("a", "b")}
        frames = mix_frames("b")
        want = (mix or {}).get("duration", 0)
        seen.append((mix, r.ok and frames == want, all(same_param(now[c], before[c]) for c in before), now, frames))
    ok = r0.ok and keyed and all(okr and same for _, okr, same, _, _ in seen)
    return ok, f"keys before {'set' if keyed else 'MISSING'}; " + "; ".join(
        f"mix {m}: applied {okr} (Kdenlive's mix {f}), keys kept {same}" + ("" if same else f" ({now})")
        for m, okr, same, now, f in seen)


@steps.add(56, "a wipe's softness and invert reach the mix, which stays intact, and it draws as the preview")
def wipe_params():
    live.clear()
    clips = pair(mix={"duration": 20, "type": "linear_x", "softness": 0.25, "invert": True})
    r = live.apply(clips)
    params = live.client.get_mix_params(live.kid("b"))
    p = params.get("params") or {}
    diff, detail = live.frame_difference(spec_of(clips), 50, "wipe")
    ok = (r.ok and int(params.get("duration", 0)) == 20 and same_param(str(p.get("softness")), "0.25")
          and str(p.get("invert")) == "1" and diff < LOOKS_THE_SAME)
    return ok, f"{said(r)}; mix {params}; {detail}"


def main() -> int:
    global live
    live = Live("live_mixes", "F:/kdenlive-work/tmp/live_mixes")
    return steps.run("mixes")


if __name__ == "__main__":
    sys.exit(main())
