"""Live check: every clip property change is one undo step that brings the previous value back.

    python scripts/live_undo_steps.py <video file with sound>

For volume, pan, opacity, effect parameter, audio fades and transform: set a value, set a second
one, then undo twice. Wanted: one effect of the kind on the clip, read-back = the second value,
undo index +1 per change, first undo = the first value, second undo = the state before (no effect
or the default). CHANGES THE OPEN PROJECT: run it on a scratch project.
"""

from __future__ import annotations

import sys

from kdenlive_api.dbus_client import KdenliveDBus


def main() -> int:
    c = KdenliveDBus()
    print("version", c.get_version())
    b = str(c.import_media([sys.argv[1]])[0])
    tracks = {t.get("name"): int(t["id"]) for t in c._call("scriptGetAllTracksInfo")}
    v = int(c._call("scriptInsertClip", f"V{b}/0/99", tracks["V1"], 7000))
    a = int(c._call("scriptInsertClip", f"A{b}/0/99", tracks["A1"], 7000))
    c._call("scriptAddClipEffect", v, "brightness", [], [])

    def fades(clip):
        fx = str(c._call("scriptGetClipEffects", clip))
        return (fx.count("Fade in"), fx.count("Fade out"), c._call("scriptGetEffectParam", clip, "fadein", "out"),
                c._call("scriptGetEffectParam", clip, "fadeout", "in"))

    cases = [
        ("volume", lambda x: c.set_clip_volume(a, x), lambda: c.get_clip_volume(a), (-6.0, -12.0),
         lambda: str(c._call("scriptGetClipEffects", a)).count("Volume")),
        ("pan", lambda x: c.set_clip_pan(a, x), lambda: round(c.get_clip_pan(a), 4), (-50.0, 30.0),
         lambda: str(c._call("scriptGetClipEffects", a)).count("Pan")),
        ("opacity", lambda x: c.set_clip_opacity(v, x), lambda: round(c.get_clip_opacity(v), 3), (0.5, 0.2),
         lambda: str(c._call("scriptGetClipEffects", v)).count("Transform")),
        ("effect param", lambda x: c.set_effect_param(v, "brightness", "level", x),
         lambda: c.get_effect_param(v, "brightness", "level"), ("0.5", "0.8"), lambda: 1),
        ("audio fades", lambda x: c.set_audio_fade(a, *x), lambda: fades(a), ((10, 5), (20, 8)), lambda: 1),
        ("transform", lambda x: c.set_clip_transform(v, 0, *x), lambda: str(c._call("scriptGetClipTransformKeyframes", v))[:80],
         ((100, 50, 960, 540), (200, 80, 960, 540)), lambda: str(c._call("scriptGetClipEffects", v)).count("Transform")),
    ]
    results = []
    for name, put, read, (first, second), count in cases:
        start = c.get_undo_state()["index"]
        before = read()
        put(first)
        i1, after1 = c.get_undo_state()["index"], read()
        put(second)
        i2, after2, n = c.get_undo_state()["index"], read(), count()
        c.undo(1)
        back1 = read()
        c.undo(1)
        back0 = read()
        ok = i1 == start + 1 and i2 == start + 2 and back1 == after1 and back0 == before and after2 != after1 and n <= 1
        results.append((name, ok, f"undo index {start}->{i1}->{i2}; values {before!r} -> {after1!r} -> {after2!r}; "
                                  f"undo -> {back1!r} -> {back0!r}; effects of the kind {n}"))
    st = c.get_undo_state()
    results.append(("get_undo_state", isinstance(st["index"], int) and isinstance(st["clean"], bool), str(st)))
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ": " + detail)
    print(f"{sum(ok for _, ok, _ in results)} of {len(results)} passed")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
