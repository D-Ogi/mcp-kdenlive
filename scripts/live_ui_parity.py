"""Live UI parity run (board F4, rule 9): the panel shows what the API set, and a change made in the panel
reads back through the API, at once and as one undo step.

    python scripts/live_ui_parity.py <video> <audio> [--shots F:/kdenlive-work/logs/ui]

Steps, each with a read of the panel's widgets, a read through the API and a screenshot of the panel:
effect value (E), keyframe ease types (K), mix (M), audio fades (A), time remap (T), effect panel layout (L).
An item is shown in its panel once, when it is made; every later API change is read from the panel without
showing it again, so a panel that does not follow a change fails. Panels are read and driven with the ui_* calls (fork scripting
contract 6): Qt events sent to the widget, never the system cursor or keyboard.

Output: one table row per step (``| step | check | panel shows | API reads | OK/FAIL | screenshot |``), the
same table in ``<shots>/f4.txt``, screenshots ``<shots>/f4_<step>.png``. Exit code 0 when every step passes.
Needs a running Kdenlive with an open, saved scratch project (live_all makes one). CHANGES THE OPEN PROJECT.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "kdenlive-api"))
from kdenlive_api import ui  # noqa: E402
from kdenlive_api.dbus_client import KdenliveDBus  # noqa: E402

d = KdenliveDBus()
FX, REMAP = "effect_stack", "timeremap"
rows: list[tuple[str, str, str, str, bool, str]] = []
SHOTS = Path("F:/kdenlive-work/logs/ui")


def settle(seconds: float = 0.4) -> None:
    """ui_click and ui_trigger_action run after their reply; Kdenlive also updates panels from its event loop."""
    time.sleep(seconds)


def undo_index() -> int:
    return int(d.get_undo_state()["index"])


def step(sid: str, check: str, panel: str, fn) -> None:
    """Run one step: fn() returns (ok, what the panel shows, what the API reads); an exception is a FAIL."""
    try:
        ok, shown, read = fn()
    except Exception as exc:  # noqa: BLE001 - one row, then the next step
        ok, shown, read = False, "-", f"{type(exc).__name__}: {exc}"
    shot = ui.panel_shot(d, panel, SHOTS / f"f4_{sid}.png")
    rows.append((sid, check, str(shown), str(read), bool(ok), Path(shot).name if shot else "no screenshot"))


def clock(seconds: float) -> str:
    """MLT's time clock form of a time map key: "00:00:04.000"."""
    return f"{int(seconds // 3600):02d}:{int(seconds // 60) % 60:02d}:{seconds % 60:06.3f}"


def tc(frames: int, fps: int) -> str:
    return f"{frames // (3600 * fps):02d}:{frames // (60 * fps) % 60:02d}:{frames // fps % 60:02d}:{frames % fps:02d}"


def main() -> int:
    global SHOTS
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("video")
    p.add_argument("audio")
    p.add_argument("--shots", default=SHOTS.as_posix(), help="folder for the screenshots and f4.txt")
    args = p.parse_args()
    SHOTS = Path(args.shots)
    SHOTS.mkdir(parents=True, exist_ok=True)
    fps_f = float(d.get_project_fps() or 25)
    fps = int(round(fps_f))
    tracks = {t.get("name"): int(t["id"]) for t in d.get_all_tracks_info()}
    vid = d.import_media([args.video])[0]
    aud = d.import_media([args.audio])[0]
    red = d.create_color_clip("f4-red", "#c03020", 125)
    blue = d.create_color_clip("f4-blue", "#2030c0", 100)
    time.sleep(1.5)

    # ── E, K: an animated effect value and its keyframe ease type ─────────────────────────────────
    fx = d.insert_clip(f"V{red}", tracks["V1"], 0)
    d.add_clip_effect(fx, "brightness")
    d.seek(0)
    d.show_item_assets(fx)
    settle()

    def level() -> str:
        return d.get_effect_param(fx, "brightness", "level")

    def intensity() -> dict:
        return ui.beside(d.ui_tree(FX), "Intensity", cls="MySpinBox")

    def interpolation() -> dict:
        return ui.find(d.ui_tree(FX), cls="QToolButton", tip="Keyframe interpolation")

    def e1():
        d.set_effect_param(fx, "brightness", "level", "0.6")
        settle()
        shown, read = intensity()["text"], level()
        return shown == "60" and read == "0=0.6", f"Intensity {shown}", read
    step("E1", "effect value, API to panel", FX, e1)

    def e2():
        i0 = undo_index()
        d.ui_type(FX, intensity()["path"], "75")
        settle()
        read, steps = level(), undo_index() - i0
        return read == "0=0.75" and steps == 1, "typed 75", f"{read}, undo +{steps}"
    step("E2", "effect value, panel to API", FX, e2)

    def e3():
        d.undo(1)
        settle()
        shown, read = intensity()["text"], level()
        return shown == "60" and read == "0=0.6", f"Intensity {shown}", read
    step("E3", "undo of the panel change", FX, e3)

    def k(value: str, want_panel: str, want_type: str):
        def run():
            d.set_effect_param(fx, "brightness", "level", value)
            settle()
            shown = interpolation().get("current")
            kinds = [kf.get("type") for kf in d.get_effect_keyframes_by_param(fx, "brightness", "level")]
            read = level()
            return (shown == want_panel and kinds[:1] == [want_type] and read == value,
                    f"interpolation {shown}", f"{read} ({kinds[0] if kinds else '-'})")
        return run
    step("K1", "ease type, API to panel (Cubic In)", FX, k("0g=0.4;50=0.9", "Cubic In", "cubic_in"))
    step("K2", "ease type the old menu lacked (Back In-Out)", FX, k("0x=0.4;50=0.9", "Back In-Out", "back_in_out"))

    def k3():
        i0 = undo_index()
        d.ui_trigger_action(FX, interpolation()["path"], "Bounce Out")
        settle()
        shown, read, steps = interpolation().get("current"), level(), undo_index() - i0
        return (shown == "Bounce Out" and read == "0C=0.4;50=0.9" and steps == 1,
                f"chose {shown}", f"{read}, undo +{steps}")
    step("K3", "ease type, panel to API", FX, k3)

    def k4():
        d.undo(1)
        settle()
        shown, read = interpolation().get("current"), level()
        return shown == "Back In-Out" and read == "0x=0.4;50=0.9", f"interpolation {shown}", read
    step("K4", "undo of the ease type", FX, k4)

    # ── M: a mix between two clips ──────────────────────────────────────────────────────────────
    m1 = d.insert_clip(f"V{blue}", tracks["V2"], 0)
    m2 = d.insert_clip(f"V{blue}", tracks["V2"], 100)

    def mix_panel() -> tuple[int | None, int | None]:
        t = d.ui_tree(FX)
        dur = ui.beside(t, "Duration", cls="TimecodeDisplay")
        pos = ui.beside(t, "Position", cls="TimecodeDisplay")
        return (ui.timecode_frames(dur["text"], fps) if dur else None,
                ui.timecode_frames(pos["text"], fps) if pos else None)

    def mix_api() -> tuple[int, int]:
        m = d.get_mix_params(m2)
        return int(m.get("duration", -1)), int(m.get("mixCut", -1))

    def m1_():
        d.add_mix_of_type(m1, m2, 20, "luma")
        d.show_item_assets(m2, mix=True)
        settle()
        shown, read = mix_panel(), mix_api()
        return shown == (20, 10) and read == (20, 10), f"duration {shown[0]}, position {shown[1]}", \
            f"duration {read[0]}, cut {read[1]}"
    step("M1", "mix, API to panel", FX, m1_)

    def m2_():
        i0 = undo_index()
        d.ui_type(FX, ui.beside(d.ui_tree(FX), "Duration", cls="TimecodeDisplay")["path"], tc(30, fps))
        settle()
        read, steps = mix_api(), undo_index() - i0
        return read == (30, 15) and steps == 1, f"typed {tc(30, fps)}", f"duration {read[0]}, cut {read[1]}, undo +{steps}"
    step("M2", "mix duration, panel to API", FX, m2_)

    def m3():
        d.set_mix_duration(m2, 16)
        settle()
        shown, read = mix_panel(), mix_api()
        return shown == (16, 8) and read == (16, 8), f"duration {shown[0]}, position {shown[1]}", \
            f"duration {read[0]}, cut {read[1]}"
    step("M3", "mix duration, API to panel at once", FX, m3)

    # ── A: audio fades ──────────────────────────────────────────────────────────────────────────
    a = d.insert_clip(f"A{aud}", tracks["A1"], 0)

    def fade_field(title: str) -> dict:
        t = d.ui_tree(FX)
        label = ui.find(t, cls="KSqueezedTextLabel", text=title)
        view = max((w for w in t if w["class"] == "CollapsibleEffectView" and label["path"].startswith(w["path"] + "/")),
                   key=lambda w: len(w["path"]))
        return ui.beside(t, "Duration", cls="TimecodeDisplay", under=view["path"])

    def fade_api(effect: str) -> int:
        return int(d.get_effect_param(a, effect, "out") or 0) - int(d.get_effect_param(a, effect, "in") or 0)

    def a1():
        d.set_audio_fade(a, 10, 5)
        d.show_item_assets(a)
        settle()
        fin, fout = (ui.timecode_frames(fade_field(t)["text"], fps) for t in ("Fade in", "Fade out"))
        read = (fade_api("fadein"), fade_api("fadeout"))
        return (fin, fout) == (10, 5) and read == (10, 5), f"fade in {fin}, fade out {fout}", f"fade in {read[0]}, fade out {read[1]}"
    step("A1", "audio fades, API to panel", FX, a1)

    def a2():
        i0 = undo_index()
        d.ui_type(FX, fade_field("Fade in")["path"], tc(20, fps))
        settle()
        read, steps = fade_api("fadein"), undo_index() - i0
        return read == 20 and steps == 1, f"typed {tc(20, fps)}", f"fade in {read}, undo +{steps}"
    step("A2", "fade in, panel to API", FX, a2)

    def a3():
        d.set_audio_fade(a, 8, -1)
        settle()
        shown, read = ui.timecode_frames(fade_field("Fade in")["text"], fps), fade_api("fadein")
        return shown == 8 and read == 8, f"fade in {shown}", f"fade in {read}"
    step("A3", "fade in, API to panel at once", FX, a3)

    # ── T: time remap of a clip away from the playhead ──────────────────────────────────────────
    t = d.insert_clip(f"V{vid}", tracks["V1"], 300, 0, 99)

    def remap() -> dict:
        tree = d.ui_tree(REMAP)
        return {w["name"]: w for w in tree if w.get("name")}

    def t0():
        d.enable_time_remap(t, True)
        d.show_item_assets(t)
        d.ui_show_panel(REMAP)
        settle(0.8)
        read = d.get_time_remap(t).get("time_map", "")
        keys = read.split(";")
        shown = remap()["m_out"]["text"] if "m_out" in remap() else "-"
        # 100 frames: the last key sits one frame after the clip end (Kdenlive's own convention)
        return (len(keys) == 2 and keys[0] == "00:00:00.000=0" and keys[1].startswith(clock(100 / fps_f) + "="),
                f"output {shown}", read)
    step("T0", "default time map of a clip away from the playhead", REMAP, t0)

    def t1():
        d.set_time_remap(t, "00:00:00.000=0;00:00:02.000=1", 0, "blend")
        settle()
        w = remap()
        blend, after = w["frame_blending"].get("checked"), ui.number(w["speedAfter"]["text"])
        read = d.get_time_remap(t)
        # 1 s of source over 2 s of output, whose last key is one frame early: fps / (2 fps - 1)
        want = 100 * fps / (2 * fps - 1)
        return (blend is True and after is not None and abs(after - want) < 0.5 and read.get("image_mode") == "blend",
                f"blending {blend}, speed after {w['speedAfter']['text']}", f"{read.get('image_mode')}, {read.get('time_map')}")
    step("T1", "time remap, API to panel", REMAP, t1)

    def t2():
        i0 = undo_index()
        d.ui_click(REMAP, remap()["frame_blending"]["path"])
        settle()
        shown, read, steps = remap()["frame_blending"].get("checked"), d.get_time_remap(t).get("image_mode"), undo_index() - i0
        return shown is False and read == "nearest" and steps == 1, f"blending {shown}", f"{read}, undo +{steps}"
    step("T2", "frame blending, panel to API", REMAP, t2)

    def t3():
        # "next keyframe" goes from the playhead: put it on the clip's first key, then wait for the panel
        d.seek(300)
        settle()
        d.ui_click(REMAP, remap()["button_next"]["path"])
        before, end = "", time.monotonic() + 3
        while time.monotonic() < end:
            settle(0.2)
            before = remap()["m_in"]["text"]
            if before == tc(fps, fps):
                break
        i0 = undo_index()
        d.ui_type(REMAP, remap()["m_in"]["path"], tc(fps + 12, fps))
        settle()
        read, steps = d.get_time_remap(t).get("time_map"), undo_index() - i0
        want = f"00:00:00.000=0;00:00:02.000={(fps + 12) / fps_f:g}"
        return (before == tc(fps, fps) and read == want and steps == 1,
                f"next key source {before}, typed {tc(fps + 12, fps)}", f"{read}, undo +{steps}")
    step("T3", "remap keyframe source time, panel to API", REMAP, t3)

    # ── L: effect panel layout when the stack gets a scrollbar (board F22) ──────────────────────
    # The scrollbar makes every effect view narrower; Drop Shadow's keyframe toolbar then changes width
    # while its form is placed, and its rows used to get height 0 and lie on top of each other.
    def l1():
        lay = d.insert_clip(f"V{red}", tracks["V2"], 600)
        d.add_clip_effect(lay, "avfilter.edgedetect")
        d.add_clip_effect(lay, "dropshadow")
        d.show_item_assets(lay)
        settle(1.0)
        bar_before = any(w["class"] == "QScrollBar" for w in d.ui_tree(FX))
        tree: list[dict] = []
        for extra in ("avfilter.deband", "avfilter.deband", "avfilter.edgedetect", "avfilter.deband"):
            d.add_clip_effect(lay, extra)
            settle(1.5)
            tree = d.ui_tree(FX)
            if any(w["class"] == "QScrollBar" for w in tree):
                break
        bar = any(w["class"] == "QScrollBar" for w in tree)
        names = ("Blur Radius", "X Offset", "Y Offset", "Color")
        labels = [ui.find(tree, cls="QLabel", text=n) for n in names]
        rows_y = {lab["y"] for lab in labels if lab}
        ok = not bar_before and bar and all(lab and lab["h"] > 0 for lab in labels) and len(rows_y) == len(names)
        shown = ", ".join(f"{n} y{lab['y']} h{lab['h']}" if lab else f"{n} missing" for n, lab in zip(names, labels))
        return ok, f"scrollbar {bar_before} then {bar}; {shown}", ", ".join(d.get_clip_effect_ids(lay))
    step("L1", "effect rows stay laid out when the stack gets a scrollbar", FX, l1)

    lines =["| step | check | panel shows | API reads | result | screenshot |", "|---|---|---|---|---|---|"]
    lines += [f"| {s} | {c} | {sh} | {rd} | {'OK' if ok else 'FAIL'} | {shot} |" for s, c, sh, rd, ok, shot in rows]
    passed = sum(r[4] for r in rows)
    lines.append(f"\nf4: {passed} of {len(rows)} step(s) passed; screenshots in {SHOTS.as_posix()}")
    text = "\n".join(lines)
    print(text)
    (SHOTS / "f4.txt").write_text(f"live_ui_parity {time.strftime('%Y-%m-%d %H:%M')}\n\n{text}\n", encoding="utf-8")
    return 0 if passed == len(rows) else 1


if __name__ == "__main__":
    sys.exit(main())
