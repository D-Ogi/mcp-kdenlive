"""Live audit: every state-changing ScriptApi method must undo like a manual change.

For each case: value before, call, undo index +1, undo, value as before, redo, value as after.
Then one undo group around several calls must undo in one step.
Needs a running Kdenlive with an open, saved project. Usage:
    python scripts/live_undo_audit.py <video> <audio>
"""
from __future__ import annotations

import ast
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "kdenlive-api"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))  # mcp_kdenlive, for same_param
from kdenlive_api.dbus_client import KdenliveDBus  # noqa: E402

d = KdenliveDBus()


def mix_moved(before, after, left, right, n):
    """A mix of n frames on the cut: the left clip grows by n // 2, the right one starts n - n // 2 earlier and
    grows by as much (measured: 20 -> +10 / -10, 25 -> +12 / -13)."""
    b = {c: (p, dur) for c, p, dur in before}
    a = {c: (p, dur) for c, p, dur in after}
    head, tail = n // 2, n - n // 2
    return (a[left] == (b[left][0], b[left][1] + head)
            and a[right] == (b[right][0] - tail, b[right][1] + tail))
rows: list[tuple[str, str, str]] = []


def idx() -> int:
    return int(d.undo_status().get("index", "-1"))


def check(name, get, call, note=""):
    before = get()
    i0 = idx()
    ok = call()
    time.sleep(0.3)
    after = get()
    i1 = idx()
    d.undo(1)
    time.sleep(0.3)
    undone = get()
    d.redo(1)
    time.sleep(0.3)
    redone = get()
    d.undo(1)
    time.sleep(0.2)
    problems = []
    if not ok:
        problems.append("call returned false")
    if i1 != i0 + 1:
        problems.append(f"undo index {i0}->{i1}")
    if after == before:
        problems.append("value did not change")
    if undone != before:
        problems.append(f"undo gave {undone!r}, wanted {before!r}")
    if redone != after:
        problems.append(f"redo gave {redone!r}, wanted {after!r}")
    rows.append((name, "OK" if not problems else "FAIL", "; ".join(problems) or f"{before!r} -> {after!r}"))


def main(video: str, audio: str) -> int:
    ids = d.import_media([video, audio])
    time.sleep(3)
    tr = d._call("scriptGetAllTracksInfo")
    vt = [int(t["id"]) for t in tr if t["audio"] == "false"][0]
    at = [int(t["id"]) for t in tr if t["audio"] == "true"][0]
    v = d.insert_clip(ids[0], vt, 1000)
    a = d.insert_clip(ids[1], at, 1000)
    print("clips", v, a)
    d.add_clip_effect(v, "ae.fill")
    ids_fx = d.get_clip_effect_ids(v)
    print("effects", ids_fx)

    check("add_clip_effect(brightness)", lambda: d.get_clip_effect_ids(v), lambda: d.add_clip_effect(v, "brightness"))
    check("set_effect_param(ae.fill) (row 45)", lambda: d.get_effect_param(v, "ae.fill", "shader_param.color_r"),
          lambda: d.set_effect_param(v, "ae.fill", "shader_param.color_r", "77"))
    d.add_clip_effect(v, "brightness")
    check("remove_clip_effect(brightness) (row 34)", lambda: d.get_clip_effect_ids(v), lambda: d.remove_clip_effect(v, "brightness"))
    d.undo(1)  # take the added brightness back out so later cases start clean
    check("set_clip_opacity", lambda: round(d.get_clip_opacity(v), 2), lambda: d.set_clip_opacity(v, 0.4))
    check("set_clip_volume (row 31)", lambda: round(d.get_clip_volume(a), 2), lambda: d.set_clip_volume(a, -6.0))
    check("set_clip_pan", lambda: round(d.get_clip_pan(a), 2), lambda: d.set_clip_pan(a, 50.0))
    check("set_clip_transform", lambda: str(d.get_clip_transform_keyframes(v)), lambda: d.set_clip_transform(v, 10, 5, 5, 800, 600, 0.5))
    check("add_effect_keyframe_by_param", lambda: str(d.get_effect_keyframes_by_param(v, "ae.fill", "shader_param.opacity")),
          lambda: d.add_effect_keyframe_by_param(v, "ae.fill", "shader_param.opacity", 20, "50"))

    d.add_effect_keyframe_by_param(v, "ae.fill", "shader_param.opacity", 40, "30")
    check("remove_effect_keyframe_by_param", lambda: str(d.get_effect_keyframes_by_param(v, "ae.fill", "shader_param.opacity")),
          lambda: d._call("scriptRemoveEffectKeyframeByParam", v, "ae.fill", "shader_param.opacity", 40))

    # group: several calls, one undo step
    i0 = idx()
    d.begin_undo_group("audit group")
    try:
        d.set_effect_param(v, "ae.fill", "shader_param.color_g", "33")
        d.set_clip_volume(a, -12.0)
        d.set_clip_opacity(v, 0.7)
    finally:
        d.end_undo_group()
    i1 = idx()
    grp = f"index {i0}->{i1}"
    d.undo(1)
    time.sleep(0.3)
    back = (d.get_effect_param(v, "ae.fill", "shader_param.color_g"), round(d.get_clip_volume(a), 2), round(d.get_clip_opacity(v), 2))
    rows.append(("undo group (param+volume+opacity) (row 46)", "OK" if i1 == i0 + 1 else "FAIL", f"{grp}; after one undo: {back}"))

    # mixes: two adjacent clips on a second video track
    vt2 = [int(t["id"]) for t in tr if t["audio"] == "false"][-1]
    c1 = d.insert_clip(ids[0], vt2, 3000)
    c2 = d.insert_clip(ids[0], vt2, 3600)
    d._call("scriptResizeClip", c1, 150, True)    # free frames after c1
    d._call("scriptResizeClip", c2, 150, False)   # free frames before c2
    d._call("scriptMoveClip", c2, vt2, 3150)      # touching c1

    def pos():
        return str([(int(c["id"]), int(c["position"]), int(c["duration"])) for c in d._call("scriptGetClipsOnTrack", vt2)])

    def mixdur():
        r = d._call("scriptGetMixParams", c2)
        return int(r.get("duration", 0) or 0) if isinstance(r, dict) else 0

    p0 = pos()
    check("add_mix (luma, 20)", lambda: (pos(), mixdur()), lambda: d._call("scriptAddMixOfType", c1, c2, 20, "luma"))
    d._call("scriptAddMixOfType", c1, c2, 20, "luma")
    time.sleep(0.5)
    rows.append(("mix positions (row 36)", "OK" if mix_moved(ast.literal_eval(p0), ast.literal_eval(pos()), c1, c2, 20) and mixdur() == 20 else "FAIL",
                 f"before {p0}; after {pos()}; mix duration {mixdur()}"))
    check("set_mix_duration 30", lambda: (pos(), mixdur()), lambda: d._call("scriptSetMixDuration", c2, 30))
    check("remove_mix keeps both clips", lambda: (pos(), mixdur()), lambda: d._call("scriptRemoveMix", c2))
    left = [c for c in d._call("scriptGetClipsOnTrack", vt2) if int(c["id"]) in (c1, c2)]
    rows.append(("clips after remove_mix (row 38)", "OK" if len(left) == 2 else "FAIL", pos()))

    # --- second batch: odd mix, mix param, indexed keyframes, relink, title, remap, duplicate, clipboard ---
    vt3 = [int(t["id"]) for t in tr if t["audio"] == "false"][1]
    o1 = d.insert_clip(ids[0], vt3, 5000)
    o2 = d.insert_clip(ids[0], vt3, 5600)
    d._call("scriptResizeClip", o1, 150, True)
    d._call("scriptResizeClip", o2, 150, False)
    d._call("scriptMoveClip", o2, vt3, 5150)

    def opos():
        return [(int(c["id"]), int(c["position"]), int(c["duration"])) for c in d._call("scriptGetClipsOnTrack", vt3)]

    b4 = opos()
    d._call("scriptAddMixOfType", o1, o2, 25, "luma")
    time.sleep(0.5)
    mp = d._call("scriptGetMixParams", o2)
    rows.append(("mix of odd length 25 (row 36)", "OK" if mix_moved(b4, opos(), o1, o2, 25) and int(mp.get("duration", 0)) == 25
                  and int(mp.get("mixCut", -1)) == 12 else "FAIL", f"before {b4}; after {opos()}; mix {mp}"))
    check("set_mix_param", lambda: str(d._call("scriptGetMixParams", o2).get("params", {})),
          lambda: d._call("scriptSetMixParam", o2, "softness", "0.5"))
    d._call("scriptRemoveMix", o2)

    check("add_effect_keyframe (indexed)", lambda: str(d.get_effect_keyframes(v, 0)),
          lambda: d.add_effect_keyframe(v, 0, 30, 0.5))
    d.add_effect_keyframe(v, 0, 45, 0.25)
    check("update_effect_keyframe (indexed)", lambda: str(d.get_effect_keyframes(v, 0)),
          lambda: d.update_effect_keyframe(v, 0, 45, 47, 0.9))
    check("remove_effect_keyframe (indexed)", lambda: str(d.get_effect_keyframes(v, 0)),
          lambda: d.remove_effect_keyframe(v, 0, 45))

    # relink the bin clip to another file
    other = os.path.join(os.path.dirname(video), "shot2.mp4").replace(chr(92), "/")
    check("relink_bin_clip", lambda: str(d._call("scriptGetClipProperties", ids[0]).get("url")),
          lambda: d._call("scriptRelinkBinClip", ids[0], other))

    # title xml
    txml = open(os.path.join(os.path.dirname(video), "title.kdenlivetitle"), encoding="utf-8").read().replace(chr(10), "")
    tid = d.create_title_clip(txml, 100)
    time.sleep(1)
    if tid and tid != "-1":
        check("set_title_xml", lambda: len(d.get_title_xml(tid)), lambda: d.set_title_xml(tid, txml.replace("Smoke test", "Changed text now")))

    # time remap pitch
    rc = d.insert_clip(ids[1] if False else ids[0], vt3, 9000)
    d.enable_time_remap(rc, True)
    time.sleep(0.5)
    check("set_time_remap pitch", lambda: str(d.get_time_remap(rc)), lambda: d._call("scriptSetTimeRemap", rc, "", 1, ""))

    # duplicate clip: no clipboard, same effects, note
    import subprocess
    d.set_clip_note(v, "dup-note")
    def clip_text():
        r = subprocess.run(["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        return (r.stdout or "").strip() if r.returncode == 0 else None
    # never write to the user's clipboard: read it before and after and compare
    sentinel = clip_text()
    n0 = len(d._call("scriptGetClipsOnTrack", vt))
    nid = int(d._call("scriptDuplicateClip", v, vt, 8000))
    time.sleep(0.5)
    fx = d.get_clip_effect_ids(nid) if nid > 0 else []
    note = d.get_clip_note(nid) if nid > 0 else ""
    d.undo(1)
    time.sleep(0.3)
    n1 = len(d._call("scriptGetClipsOnTrack", vt))
    rows.append(("duplicate_clip", "OK" if nid > 0 and "ae.fill" in fx and note == "dup-note" and n1 == n0 else "FAIL",
                 f"new id {nid}, effects {fx}, note {note!r}, clips {n0}->after undo {n1}"))
    d._call("scriptSetSelection", [v])
    cid = int(d._call("scriptCopyClips"))
    clip_after = clip_text()
    pasted = d._call("scriptPasteClips", 8500, vt)
    time.sleep(0.5)
    rows.append(("copy/paste own buffer", "OK" if cid > 0 and pasted and clip_after == sentinel else "FAIL",
                 f"copy id {cid}, paste {pasted}, system clipboard untouched: {clip_after == sentinel}"))

    # U9: the value the panel reads is the model value; after an API change it must equal the value set
    # (the read may come back as a key, "0=99", so compare with same_param)
    from mcp_kdenlive.edit.animate import same_param
    d.set_effect_param(v, "ae.fill", "shader_param.color_r", "99")
    time.sleep(0.3)
    got = d.get_effect_param(v, "ae.fill", "shader_param.color_r")
    rows.append(("panel model value after API change (U9)", "OK" if same_param(got, "99") else "FAIL",
                 f"color_r set '99', read {got!r}"))

    print("\n| method | result | detail |\n|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    return 0 if all(r[1] == "OK" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
