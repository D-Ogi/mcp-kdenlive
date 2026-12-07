"""Live checks of keyframes and trims (the keys of an effect's parameters stay at the same frames) and of the mix
duration call.

    python scripts/live_keys.py --work F:/kdenlive-work/tmp/live_all/live_keys

Kdenlive keeps the keys of all animated parameters of an effect at the same frames; a trim takes the frames of
one parameter for all of them. A write into one parameter (a second apply that moves the motion keys, or
``set_clip_transform``, which keyed ``rect`` alone) left ``rotation`` and ``rotate_anchor`` with other frames:
the trim then threw (from the timeline it ended Kdenlive) or left a key after the clip's end.

Output: one table row per check (``| check | OK/FAIL | detail |``). Exit code 0 when every check passes.
Needs a running Kdenlive with an open, saved scratch project (live_all makes one). CHANGES THE OPEN PROJECT.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rowsteps import Live  # noqa: E402

TRANSFORM = "qtblend"
PARAMS = ("rect", "rotation", "rotate_anchor")
rows: list[tuple[str, str, str]] = []
live: Live


def undo_index() -> int:
    return int(live.client.get_undo_state().get("index", -1))


def key_frames(kid) -> dict[str, list[int]]:
    """The key frames of each animated parameter of the clip's transform."""
    out = {}
    for p in PARAMS:
        out[p] = [int(k["frame"]) for k in live.client.get_effect_keyframes_by_param(kid, TRANSFORM, p) or []]
    return out


def same_frames(keys: dict[str, list[int]], want: list[int]) -> bool:
    return all(v == want for v in keys.values())


def duration(kid) -> int:
    return int((live.client.get_timeline_clip_info(kid) or {}).get("duration", -1))


def check(name: str, ok: bool, detail: str) -> None:
    rows.append((name, "OK" if ok else "FAIL", detail.replace("|", "/")))


def motion(last: int) -> list[dict]:
    return [{"property": "x", "keyframes": [{"at": 0, "value": 0}, {"at": last, "value": 400}]}]


def moved_keys(src: str) -> tuple:
    """Two clips keyed by apply at frames 0 and 30, then by a second apply at 0 and 99: the second apply writes
    into the transform the first one made."""
    live.clear()
    clips = [{"id": i, "source": src, "track": t, "start": 0, "duration": 100, "animate": motion(30)}
             for i, t in (("a", "V1"), ("b", "V2"))]
    live.apply(clips)
    r = live.apply([dict(c, animate=motion(99)) for c in clips])
    return r, live.kid("a"), live.kid("b")


def apply_moves_keys(src: str) -> None:
    r, a, _ = moved_keys(src)
    keys = key_frames(a)
    check("apply that moves motion keys: all transform parameters keyed at the same frames (F26)",
          r.ok and same_frames(keys, [0, 99]), f"keys {keys}")


def apply_shortens_and_lengthens(src: str) -> None:
    live.clear()
    clip = {"id": "s", "source": src, "track": "V1", "start": 0, "duration": 100, "animate": motion(99)}
    live.apply([clip])
    kid = live.kid("s")
    steps = []
    for dur in (60, 100):
        i0 = undo_index()
        r = live.apply([dict(clip, duration=dur, animate=motion(dur - 1))])
        kid = live.kid("s")
        steps.append((dur, r.ok, undo_index() - i0, duration(kid), key_frames(kid)))
    ok = all(ok_ and n == 1 and d == dur and same_frames(k, [0, dur - 1]) for dur, ok_, n, d, k in steps)
    check("apply shortens then lengthens a clip keyed at 0 and its last frame: one undo step each, keys read back (F26)",
          ok, "; ".join(f"to {dur}: ok {ok_}, undo steps {n}, duration {d}, keys {k}" for dur, ok_, n, d, k in steps))


def trims_after_moved_keys(src: str) -> None:
    _, a, b = moved_keys(src)
    # through the script call
    i0 = undo_index()
    try:
        got, err = live.client.resize_clip(a, 60, True), ""
    except Exception as e:  # noqa: BLE001 - the call must not raise
        got, err = None, str(e)[-120:]
    keys, n = key_frames(a), undo_index() - i0
    check("script trim of a clip whose keys an apply moved: keys follow in every parameter, one undo step (F26)",
          got == 60 and not err and n == 1 and duration(a) == 60 and same_frames(keys, [0, 59]),
          f"resize_clip -> {got} {err}; undo steps {n}; duration {duration(a)}; keys {keys}")
    # through Kdenlive's own action (Timeline > Resize Item End to the playhead), as a person trims
    i0 = undo_index()
    live.client.set_selection([b])
    live.client.seek(60)
    time.sleep(0.3)
    try:
        live.client.ui_trigger_action("main_window", "", "resize_timeline_clip_end")
        time.sleep(0.8)
        keys, n, d, err = key_frames(b), undo_index() - i0, duration(b), ""
    except Exception as e:  # noqa: BLE001 - Kdenlive ended
        keys, n, d, err = {}, -1, -1, f"Kdenlive did not answer: {str(e)[-90:]}"
    check("UI trim (resize_timeline_clip_end) of the same clip: Kdenlive keeps running, keys follow, one undo step (F26)",
          not err and n == 1 and d == 60 and same_frames(keys, [0, 59]),
          err or f"undo steps {n}; duration {d}; keys {keys}")


def transform_calls() -> None:
    c = live.client
    live.clear()
    colour = c.create_color_clip("f26_grey", "#808080", 300)
    time.sleep(1.0)
    tid = {t["name"]: int(t["id"]) for t in c.get_all_tracks_info()}["V1"]
    kid = c.insert_clip(f"V{colour}", tid, 3000)  # after the apply clips; an unmanaged clip, deleted at the end
    i0 = undo_index()
    c.set_clip_transform(kid, 0, 10, 10, 420, 160, 1.0)
    c.set_clip_transform(kid, 299, 250, 130, 420, 160, 0.5)
    n, keys = undo_index() - i0, key_frames(kid)
    rect = {int(k["frame"]): str(k["value"]) for k in c.get_effect_keyframes_by_param(kid, TRANSFORM, "rect") or []}
    opacity = rect.get(299, "").split()[-1:] or ["?"]
    check("set_clip_transform at 0 and 299: every transform parameter keyed there, opacity 0.5 as 0.5, one undo step "
          "per call (F26)", n == 2 and same_frames(keys, [0, 299]) and abs(float(opacity[0]) - 0.5) < 1e-6
          if opacity[0] != "?" else False, f"undo steps {n}; keys {keys}; rect at 299 {rect.get(299)!r}")
    i0 = undo_index()
    try:
        got, err = c.resize_clip(kid, 60, True), ""
    except Exception as e:  # noqa: BLE001
        got, err = None, str(e)[-120:]
    keys, n, d = key_frames(kid), undo_index() - i0, duration(kid)
    c.undo(1)
    time.sleep(0.4)
    back_keys, back_d = key_frames(kid), duration(kid)
    check("trim of that clip to 60: keys at 0 and 59 in every parameter, one undo step, undo gives 300 and 0/299 back (F26)",
          got == 60 and not err and n == 1 and d == 60 and same_frames(keys, [0, 59])
          and back_d == 300 and same_frames(back_keys, [0, 299]),
          f"resize_clip -> {got} {err}; undo steps {n}; duration {d}; keys {keys}; after undo {back_d}, {back_keys}")
    c.delete_timeline_clip(kid)


def mix_duration(src: str) -> None:
    """Two clips on V1 from a 200-frame file: the left one has 50 spare frames after its out point, the right one
    10 before its in point. A centred mix of 20 fits; 24 asks 12 on the right clip's side, where 10 are spare."""
    c = live.client
    live.clear()
    live.apply([{"id": "ma", "source": src, "track": "V1", "start": 0, "duration": 150},
                {"id": "mb", "source": src, "track": "V1", "start": 150, "duration": 150, "in": 10}])
    a, b = live.kid("ma"), live.kid("mb")
    made = c._call("scriptAddMixOfType", a, b, 20, "luma")
    time.sleep(0.4)

    def mix() -> int:
        return int((c.get_mix_params(b) or {}).get("duration", -1))
    results = []
    for want in (24, 30, 16):
        before, i0 = mix(), undo_index()
        got = c.set_mix_duration(b, want)
        time.sleep(0.3)
        results.append((want, got, mix(), undo_index() - i0, before))
    fits = {16}
    ok = bool(made) and all((got is True and now == want and n == 1) if want in fits else
                            (got is False and now == before and n == 0) for want, got, now, n, before in results)
    check("set_mix_duration says what happened: a duration the footage does not allow returns false and changes "
          "nothing; one that fits returns true, one undo step (F27)", ok,
          f"mix made {made}; " + "; ".join(f"{want}: returned {got}, mix {before}->{now}, undo steps {n}"
                                           for want, got, now, n, before in results))


def main() -> int:
    global live
    live = Live("live_keys", "F:/kdenlive-work/tmp/live_keys")
    src = live.solid("live_keys_red", "red", 200 / live.fps)
    for name, fn in (("apply_moves_keys", lambda: apply_moves_keys(src)),
                     ("apply_shortens_and_lengthens", lambda: apply_shortens_and_lengthens(src)),
                     ("transform_calls", transform_calls),
                     ("mix_duration", lambda: mix_duration(src)),
                     ("trims_after_moved_keys", lambda: trims_after_moved_keys(src))):  # last: it can end Kdenlive
        try:
            fn()
        except Exception as e:  # noqa: BLE001 - every check reports
            check(name, False, f"{type(e).__name__}: {str(e)[-200:]}")
    print("\n| check | result | detail |\n|---|---|---|")
    for r in rows:
        print("| " + " | ".join(r) + " |")
    return 0 if all(r[1] == "OK" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
