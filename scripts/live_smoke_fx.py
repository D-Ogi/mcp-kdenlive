"""Third live smoke test: effects with parameters and keyframes, sound, a mix, the undo group.

Covers the LIVE_TEST.md rows that only the patched Kdenlive can answer (26, 31 to 34, 36,
44 to 47). Run it with an EMPTY, SAVED scratch project open in the patched Kdenlive:

    python scripts/live_smoke_fx.py --work F:/kdenlive-work/tmp/live_smoke_fx

The project is changed by the steps (it is a scratch project); each step prints PASS or FAIL
and INFO lines carry the facts to write into LIVE_TEST.md. Exit code 0 only when every step
passes. If a step hangs, a modal dialog in Kdenlive is the usual cause: call the client's
list_dialogs.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke as base  # noqa: E402  (sets sys.path for mcp_kdenlive and kdenlive_api)
from live_smoke_av import make_av, run, tracks  # noqa: E402

from mcp_kdenlive.edit import apply_edit, describe  # noqa: E402
from mcp_kdenlive.edit.animate import same_param  # noqa: E402
from mcp_kdenlive.edit.effects import canonical_effects  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend, save  # noqa: E402

step, info = base.step, base.info

# Client methods the backend uses beyond the basic set; an older kdenlive_api lacks some of them
# (then the backend falls back: sidecar, counted undo steps, dissolves only).
NEWER_METHODS = ("begin_undo_group", "end_undo_group", "get_clip_note", "set_clip_note", "get_clip_effect_ids",
                 "get_effect_param", "set_effect_param", "get_mix_params", "set_mix_duration", "remove_mix",
                 "add_mix_of_type", "set_mix_param")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=os.environ.get("LIVE_SMOKE_DIR", "F:/kdenlive-work/tmp/live_smoke_fx"))
    args = parser.parse_args()
    work = Path(args.work)

    client, backend, fps, size, project = base.connect(work, "smoke_fx")
    if not step("connect", bool(project), f"{fps} fps, {size[0]}x{size[1]}, project {project!r}"):
        return 1
    missing = [m for m in NEWER_METHODS if not callable(getattr(client, m, None))]
    info(f"client methods missing: {missing or 'none'}")
    info(f"identity {backend.identity!r}, undo_grouped {backend.undo_grouped}")
    if not step("empty project", not describe(backend)["clips"]):
        return 1
    av = make_av(work, fps, size)
    w, h = size
    click = (round(w * 0.74), round(h * 0.28))
    far = max(((click[0] - x) ** 2 + (click[1] - y) ** 2) ** 0.5 for x in (0, w) for y in (0, h))
    fx = [{"id": "soft", "effect": "blur", "params": {"radius": 0},
           "animate": [{"property": "radius", "from": 8, "to": 0, "duration": "0.2s", "ease": "power2.out"}]},
          {"id": "iris", "effect": "mask", "params": {"shape": "circle", "cx": click[0], "cy": click[1],
                                                      "r": int(far) + 1},
           "animate": [{"property": "r", "from": 0, "to": int(far) + 1, "duration": "0.4s", "ease": "power2.in"}]},
          {"id": "lens", "effect": "brightness", "params": {"level": 1.2}}]
    clip = {"id": "av", "source": av, "track": "V1", "start": 0, "duration": 100}

    def spec(*clips):
        return {"tracks": tracks("V1", "V2", "A1"), "clips": list(clips)}

    def kid(name="av"):
        return backend._kid.get(name)

    def effects_with_params():
        r = apply_edit(backend, spec(dict(clip, effects=fx)), fps)
        k = kid()
        ids = client.get_clip_effect_ids(k) if callable(getattr(client, "get_clip_effect_ids", None)) else None
        entries, _ = canonical_effects(fx, fps, 100, size)
        diffs = []
        for e in entries:
            for name, want in e["mlt"]["properties"].items():
                got = str(client.get_effect_param(k, e["mlt"]["kdenlive"], name))
                if not same_param(got, want, fps=fps):  # Kdenlive keys every parameter and keeps 6 digits (rows 26, 44)
                    diffs.append(f"{e['id']}.{name}: want {want!r} got {got!r}")
        step("effects with parameters and keyframes (rows 26, 44)", r.ok and not diffs,
             f"{r.summary}; stack {ids}; differences {diffs or 'none'}; look at frames 0, 5, 10 in the monitor: "
             f"an iris opening from {click}")
    run("effects with parameters and keyframes (rows 26, 44)", effects_with_params)

    def undo_group():
        before = client.undo_status()
        r = apply_edit(backend, spec(dict(clip, effects=fx[:2], volume=-6)), fps)
        after = client.undo_status()
        steps = int(after.get("index", 0)) - int(before.get("index", 0))
        step("an apply is one undo step (row 46)", r.ok and steps == 1 and backend.last_undo_steps == 1,
             f"{r.summary}; undo index {before.get('index')} -> {after.get('index')}")
    run("an apply is one undo step (row 46)", undo_group)

    def param_undo():
        base_fx = [{"id": "soft", "effect": "blur", "params": {"radius": 4}}]
        apply_edit(backend, spec(dict(clip, effects=base_fx)), fps)
        changed = [{"id": "soft", "effect": "blur", "params": {"radius": 10}}]
        r = apply_edit(backend, spec(dict(clip, effects=changed)), fps)
        during = str(client.get_effect_param(kid(), "avfilter.gblur", "av.sigma"))
        backend.undo_last_apply()
        back = str(client.get_effect_param(kid(), "avfilter.gblur", "av.sigma"))
        # an animated parameter reads back as keys ("0=10"), as Kdenlive's own panel writes it (fork contract 6)
        step("effect parameter change is undone by undo (row 45)", r.ok and same_param(during, "10") and same_param(back, "4"),
             f"{r.summary}; av.sigma {during!r} after the change, {back!r} after undo_last_apply")
    run("effect parameter change is undone by undo (row 45)", param_undo)

    def volume_and_fades():
        # start from 0 dB: an earlier step left -6 dB, and then an undo back to -6 proves nothing (the old false pass)
        first = apply_edit(backend, spec(dict(clip, volume=0)), fps)
        k = (backend.partners.get("av") or [kid()])[0]  # the sound part, as set_sound uses
        level_before = float(client.get_clip_volume(k))
        r = apply_edit(backend, spec(dict(clip, volume=-6, fade_in=12, fade_out=8)), fps)
        level = float(client.get_clip_volume(k))
        backend.undo_last_apply()
        level_after = float(client.get_clip_volume(k))
        volumes = (client.get_clip_effect_ids(k) or []).count("volume") \
            if callable(getattr(client, "get_clip_effect_ids", None)) else "?"
        ok = first.ok and r.ok and abs(level_before) < 0.1 and abs(level + 6) < 0.1 and abs(level_after) < 0.1
        step("volume and fades, then undo (rows 31, 33)", ok,
             f"{r.summary}; volume {level_before} -> {level} dB, after undo_last_apply {level_after} dB (want 0); "
             f"volume effects on the sound part: {volumes} (want 1); "
             f"look at the fade handles of the sound part (12 in, 8 out)")
    run("volume and fades, then undo (rows 31, 33)", volume_and_fades)

    def mix():
        a = {"id": "a", "source": av, "track": "V1", "start": 0, "duration": 100, "in": 0}
        b = {"id": "b", "source": av, "track": "V1", "start": "after:a", "duration": 100, "in": 50,
             "mix": {"duration": 12, "type": "dissolve"}}
        r = apply_edit(backend, spec(a, b), fps)
        kb = kid("b")
        params = client.get_mix_params(kb) if callable(getattr(client, "get_mix_params", None)) else {}
        on_track = [(c.get("id"), c.get("position"), c.get("duration"), c.get("in"))
                    for c in client.get_clips_on_track(backend._track_kid("V1")) or []] \
            if hasattr(backend, "_track_kid") else "(no track lookup)"
        cut = {c["id"]: c for c in describe(KdenliveBackend(client))["clips"]}
        ok = r.ok and int((params or {}).get("duration", 0)) == 12 and cut.get("b", {}).get("start") == 100
        step("dissolve mix of 12 frames (row 36)", ok,
             f"{r.summary}; get_mix_params {params}; on V1 {on_track}; describe b start {cut.get('b', {}).get('start')}")
    run("dissolve mix of 12 frames (row 36)", mix)

    def notes():
        save(client, work / "smoke_fx.kdenlive")
        fresh = KdenliveBackend(client)
        clips = describe(fresh)["clips"]
        raw = ""
        if fresh.identity == "clip notes" and fresh._kid.get("b") is not None:
            raw = client.get_clip_note(fresh._kid["b"])
        try:
            note = json.loads(raw) if raw else {}
        except ValueError:
            note = {}
        step("clip notes keep the spec ids (row 47)", fresh.identity == "clip notes" and note.get("id") == "b",
             f"identity {fresh.identity!r}; ids {[c['id'] for c in clips]}; note of b {raw[:120]!r}")
    run("clip notes keep the spec ids (row 47)", notes)

    def generator_effect():
        """Row 67: a library generator goes on the clip as its installed effect gen.<name>, with one
        colour param that undo brings back."""
        from mcp_kdenlive.shaders.library import generator_clip
        g = generator_clip("gradient_drift", "gen", "V2", 0, 50, {"color_a": "#ff8000"}, out_dir=work / "gen",
                           frame_size=size)
        r = apply_edit(backend, spec(dict(clip, effects=fx), g), fps)
        k = kid("gen")
        ids = list(client.get_clip_effect_ids(k)) if k is not None else []
        listed = any(str(e.get("id")) == "gen.gradient_drift" for e in client.get_available_effects())
        green = dict(g, effects=[dict(g["effects"][0], params={"color_a": "#00ff00"})])
        r2 = apply_edit(backend, spec(dict(clip, effects=fx), green), fps)
        mid = str(client.get_effect_param(k, "gen.gradient_drift", "shader_param.color_a"))
        backend.undo_last_apply()
        back = str(client.get_effect_param(k, "gen.gradient_drift", "shader_param.color_a"))

        def rgb(value: str):  # 0xRRGGBBaa after a set, [frame=]#AARRGGBB after undo or reopen
            v = value.split("=")[-1].strip()
            if v.lower().startswith("0x") and len(v) >= 8:
                return tuple(int(v[i:i + 2], 16) for i in (2, 4, 6))
            if v.startswith("#") and len(v) == 9:
                return tuple(int(v[i:i + 2], 16) for i in (3, 5, 7))
            if v.startswith("#") and len(v) == 7:
                return tuple(int(v[i:i + 2], 16) for i in (1, 3, 5))
            return None
        info(f"row 67: install errors {backend.install_errors or 'none'}; colour after the set {mid!r}, after "
             f"undo {back!r}; look at the effect panel of the clip on V2: a colour button 'Color a', orange")
        step("library generator as gen.gradient_drift (row 67)",
             r.ok and r2.ok and ids == ["gen.gradient_drift"] and listed and rgb(mid) == (0, 255, 0)
             and rgb(back) == (255, 128, 0), f"stack {ids}; in the effect list {listed}; {r.summary}")
    run("library generator as gen.gradient_drift (row 67)", generator_effect)

    def keys_after_reopen():
        """Row 66 (last: a reopen clears the undo history and gives new clip ids): a saved project stores keys as clock times; after a reopen the keys read back in that
        form, compare equal at the project fps, and the same spec applies with no operation."""
        nonlocal backend
        first = apply_edit(backend, spec(dict(clip, effects=fx)), fps)  # the earlier steps changed the timeline
        if not first.ok:
            step("keys after a reopen (row 66)", False, f"apply before the save: {first.summary}")
            return
        if not client.save_project():
            step("keys after a reopen (row 66)", False, "save_project returned False")
            return
        client.new_project(discard=False)  # opening the open, unchanged project would do nothing
        client.open_project(project)
        backend = KdenliveBackend.connect(client)
        describe(backend)  # fills the spec id -> clip id map
        k = kid()
        entries, _ = canonical_effects(fx, fps, 100, size)
        clock, diffs = [], []
        for e in entries:
            for name, want in e["mlt"]["properties"].items():
                got = str(client.get_effect_param(k, e["mlt"]["kdenlive"], name))
                if ":" in got.split("=")[0]:
                    clock.append(f"{e['id']}.{name}={got[:40]!r}")
                if not same_param(got, want, fps=fps):
                    diffs.append(f"{e['id']}.{name}: want {want!r} got {got!r}")
        again = apply_edit(backend, spec(dict(clip, effects=fx)), fps, dry_run=True)
        info(f"row 66: keys read in clock or SMPTE form after the reopen: {clock or 'none'}")
        step("keys after a reopen (row 66)", k is not None and not diffs and not again.operations,
             f"differences {diffs or 'none'}; apply again: {again.summary}")
    run("keys after a reopen (row 66)", keys_after_reopen)

    failed = [name for name, ok, _ in base.RESULTS if not ok]
    print(f"{'PASS' if not failed else 'FAIL'}  smoke fx: {len(base.RESULTS) - len(failed)} of "
          f"{len(base.RESULTS)} step(s) passed")
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
