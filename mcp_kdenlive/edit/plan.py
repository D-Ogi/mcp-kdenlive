"""Diff planner, ``apply_edit`` and ``describe``.

Rules implemented here:

- ``plan(current, wanted)`` compares two canonical dicts and returns the smallest list of
  operations. Clips match by ``id``, markers by frame (Kdenlive keeps one marker per
  frame). Only ``managed`` items are planned; items with ``managed: False`` (made by hand
  in the UI) are never touched, in ``current`` or in ``wanted``.
  - unchanged clip: no operation
  - new clip: ``insert_clip``; clip no longer wanted: ``delete_clip``
  - changed ``source`` or ``streams``: ``delete_clip`` plus ``insert_clip``
  - sound parts (``partner_of``, see ``streams``) are not planned: the backend moves,
    trims and deletes them with their clip. When the backend has ``has_audio``,
    ``apply_edit`` (dry run too) first reports sound parts that cannot be placed.
  - changed ``track``/``start``: one ``move_clip``; changed ``in``/``duration``: one
    ``trim_clip``; changed ``speed``: one ``set_speed``
  - changed ``animate`` (or compiled ``animation``): one ``set_animation``; a new clip
    with ``animate`` gets ``insert_clip`` then ``set_animation``
  - marker with a new label or color: ``delete_marker`` plus ``add_marker``
  - wanted track that does not exist: ``add_track`` at its place in the order. Existing
    tracks are never deleted or reordered.
- Ordering rule, so operations run one by one with no temporary overlap on a track:
  1. ``add_track`` (bottom first)
  2. ``delete_clip`` and ``delete_marker`` (they only free space)
  3. ``set_speed`` (takes no space)
  4. placements (``insert_clip``, ``move_clip``, ``trim_clip``): repeatedly run the first
     placement, in (track order, target start, id) order, whose target range is free now.
     For a clip that moves and changes duration, a shrink trims before the move and a
     growth trims after it, so the clip never covers more than its old or new range.
     When no placement is free (a cycle, such as two adjacent clips that swap places),
     one blocking clip is parked: moved past the end of everything on its track, then
     placed later. A swap therefore costs three moves instead of two.
  5. ``set_animation`` and ``set_note`` (take no space)
  6. ``add_marker``
- ``apply_edit`` resolves positions, validates (stops with the problems if any), plans
  against ``backend.snapshot()``, checks conflicts with hand-made items (stops with the
  problems before any operation), then runs all operations inside one
  ``begin``/``commit`` so the apply is one undo step. No operations means no transaction.
  If an operation fails with ``BackendError``, the transaction is rolled back and the result
  has one ``operation_failed`` problem naming the operation, its clip and the error. Any
  other exception is rolled back and raised (a bug, not a timeline refusal).
  ``dry_run=True`` stops after planning: nothing runs and no transaction opens.
- The summary names every managed clip the apply deletes: those the spec leaves out (a
  spec describes the whole sequence) and those replaced because their source changed
  (deleted and inserted again, so anything added to them by hand is lost).
- A clip produced by a component mount carries a ``from`` note; the planner stores it with
  ``set_note`` when the clip is inserted or the note changes, so ``describe`` can return
  it and ``components.fold`` can put the mount back.
- Notes from compiling ``animate`` (baked segments, clipped overshoot, curves that differ
  from GSAP) are returned in ``ApplyResult.notes``; they do not stop the apply.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from .backend import BackendError, TimelineBackend
from .remap import remap_notes, remap_problems, remap_state
from .sound import level as sound_level, mix_note, mix_peak, motion_tracks, sound_state
from .animate import compile_animate
from .spec import DEFAULT_FRAME_SIZE, Problem, normalize
from .validate import find_overlaps, validate

PLACEMENT_FIELDS = ("track", "start", "duration", "in")


@dataclass(frozen=True)
class Operation:
    """One backend call: ``kind`` is the method name, ``args`` its keyword arguments."""

    kind: str
    target: Any
    args: dict = field(default_factory=dict)

    def __str__(self) -> str:
        shown = ", ".join(f"{k}={v!r}" for k, v in self.args.items() if k not in ("clip_id",))
        return f"{self.kind}({self.target!r}{', ' + shown if shown else ''})"


@dataclass
class ApplyResult:
    """Outcome of ``apply_edit``. ``ok`` is False when problems stopped the apply."""

    ok: bool
    operations: list[Operation]
    problems: list[Problem]
    summary: str
    notes: list[Problem] = field(default_factory=list)
    dry_run: bool = False


class PlanError(RuntimeError):
    """The planner could not order the operations. Indicates a bug, not a spec error."""


# -- conflicts with the current state ----------------------------------------------

def timeline_audio_order(current: dict, wanted: dict) -> dict:
    """``wanted`` with the audio tracks that are on the timeline in the timeline's order (in the
    places the spec gave them), so a sound part goes to the mirror track Kdenlive uses."""
    cur = [t["id"] for t in current.get("tracks", []) if t["kind"] == "audio"]
    slots = [i for i, t in enumerate(wanted["tracks"]) if t["kind"] == "audio" and t["id"] in cur]
    if not slots:
        return wanted
    by_id = {wanted["tracks"][i]["id"]: wanted["tracks"][i] for i in slots}
    ordered = [by_id[tid] for tid in cur if tid in by_id]
    tracks = list(wanted["tracks"])
    for i, t in zip(slots, ordered):
        tracks[i] = t
    return wanted if tracks == wanted["tracks"] else dict(wanted, tracks=tracks)


def check_against_current(current: dict, wanted: dict) -> list[Problem]:
    """Problems that only show against the live timeline: hand-made items in the way."""
    problems: list[Problem] = []
    cur_tracks = {t["id"]: t["kind"] for t in current["tracks"]}
    for t in wanted["tracks"]:
        if t["id"] in cur_tracks and cur_tracks[t["id"]] != t["kind"]:
            problems.append(Problem("track_kind_conflict", f"track '{t['id']}'.kind",
                                    f"track '{t['id']}' exists as a {cur_tracks[t['id']]} track",
                                    f"Set the kind of track '{t['id']}' to '{cur_tracks[t['id']]}' or use a new track id."))
    # Order matters for video tracks only: they layer pictures. Audio tracks mix, so their order
    # does not change the sound, and a new Kdenlive project lists them A2, A1 (E26). The one place
    # where the audio order counts, the mirror track of a clip's sound part, follows the timeline
    # (timeline_audio_order). Kdenlive keeps all audio tracks below the video tracks.
    for kind in ("video",):
        cur_order = [t["id"] for t in current["tracks"] if t["kind"] == kind]
        shared = [t["id"] for t in wanted["tracks"] if t["id"] in cur_tracks and t["kind"] == kind]
        if shared == [tid for tid in cur_order if tid in shared]:
            continue
        problems.append(Problem("track_order_conflict", "tracks",
                                f"tracks {shared} are in a different order on the timeline ({[t for t in cur_order if t in shared]})",
                                "Reorder the spec's video tracks to match the timeline (bottom first); apply does not "
                                "reorder tracks (audio tracks may be listed in any order)."))

    manual = [c for c in current["clips"] if not c["managed"]]
    manual_ids = {c["id"] for c in manual}
    wanted_managed = [c for c in wanted["clips"] if c["managed"]]
    for c in wanted_managed:
        if c["id"] in manual_ids:
            problems.append(Problem("id_taken_by_manual_clip", f"clip '{c['id']}'.id",
                                    f"id '{c['id']}' belongs to a clip made by hand in the UI",
                                    f"Change the id of clip '{c['id']}' to a unique name."))
    tagged = [dict(c, _manual=True) for c in manual] + [dict(c, _manual=False) for c in wanted_managed]
    for a, b, first, last in find_overlaps(tagged):
        if a["_manual"] == b["_manual"]:
            continue
        mine, theirs = (b, a) if a["_manual"] else (a, b)
        problems.append(Problem("overlaps_manual_clip", f"clip '{mine['id']}'.start",
                                f"clip '{mine['id']}' would overlap clip '{theirs['id']}', made by hand in the UI, "
                                f"on track '{mine['track']}' at frames {first}-{last}",
                                f"Change the start or track of clip '{mine['id']}' so it clears frames {first}-{last}."))

    manual_frames = {m["at"] for m in current["markers"] if not m["managed"]}
    for m in wanted["markers"]:
        if m["managed"] and m["at"] in manual_frames:
            problems.append(Problem("marker_frame_taken", f"marker '{m['label']}'.at",
                                    f"frame {m['at']} already has a marker made by hand in the UI",
                                    f"Change the at of marker '{m['label']}' to another frame."))
    return problems


# -- planning ------------------------------------------------------------------------

def _plan_tracks(current: dict, wanted: dict) -> list[Operation]:
    ops = []
    sim = [t["id"] for t in current["tracks"]]
    prev: str | None = None
    for t in wanted["tracks"]:
        if t["id"] not in sim:
            index = sim.index(prev) + 1 if prev is not None else 0
            sim.insert(index, t["id"])
            ops.append(Operation("add_track", t["id"], {"track_id": t["id"], "kind": t["kind"], "index": index}))
        prev = t["id"]
    return ops


def _insert_op(c: dict) -> Operation:
    # a remapped clip goes in at source frame 0: its map says which source frames play (remap.py)
    return Operation("insert_clip", c["id"], {
        "clip_id": c["id"], "source": c["source"], "track": c["track"], "start": c["start"],
        "duration": c["duration"], "in_point": _chain_in(c), "speed": c["speed"],
        **({"streams": c["streams"]} if c.get("streams", "both") != "both" else {})})


def _chain_in(c: dict) -> int:
    """The in point the clip has on the timeline: 0 for a remapped clip, whose ``in`` is where its
    speed lane starts in the source (``remap.py``)."""
    return 0 if remap_state(c) else c["in"]


def _placement_ops(old: dict, new: dict) -> list[Operation]:
    moved = (old["track"], old["start"]) != (new["track"], new["start"])
    trimmed = (_chain_in(old), old["duration"]) != (_chain_in(new), new["duration"])
    move = Operation("move_clip", new["id"], {"clip_id": new["id"], "track": new["track"], "start": new["start"]})
    trim = Operation("trim_clip", new["id"], {"clip_id": new["id"], "in_point": _chain_in(new),
                                              "duration": new["duration"]})
    if moved and trimmed:
        return [trim, move] if new["duration"] <= old["duration"] else [move, trim]
    return [move] if moved else [trim] if trimmed else []


def _overlaps(track: str, start: int, end: int, occ: dict[str, tuple[str, int, int]], ignore: str) -> bool:
    return any(cid != ignore and t == track and start < e and s < end for cid, (t, s, e) in occ.items())


def plan(current: dict, wanted: dict, context: dict | None = None, library: Any = None) -> list[Operation]:
    """Return the ordered operations that turn ``current`` into ``wanted`` (canonical dicts).

    A ``wanted`` that still has component mounts is normalised first, at its own fps (or
    the current one), with ``context`` and ``library``.
    """
    from .components import has_components
    if has_components(wanted):
        wanted = normalize(wanted, wanted.get("fps") or current["fps"], context,
                           tuple(current.get("frame_size") or DEFAULT_FRAME_SIZE), library)
    track_order = {t["id"]: i for i, t in enumerate(wanted["tracks"])}
    # sound parts (partner_of) follow their clip in the backend and are not planned
    cur = {c["id"]: c for c in current["clips"] if c["managed"] and "partner_of" not in c}
    want = {c["id"]: c for c in wanted["clips"] if c["managed"] and "partner_of" not in c}
    same = lambda a, b: (a["source"], a.get("streams", "both")) == (b["source"], b.get("streams", "both"))  # noqa: E731

    deletes, speeds, pending, animations, notes, effects, sounds, remaps = [], [], [], [], [], [], [], []
    for cid, c in cur.items():
        if cid not in want or not same(want[cid], c):
            deletes.append(Operation("delete_clip", cid, {"clip_id": cid}))
    for cid, w in want.items():
        old = cur.get(cid)
        if old is None or not same(old, w):
            pending.append((w, None))
            if motion_tracks(w.get("animate")):
                animations.append(_animation_op(w))
            if sound_state(w):
                sounds.append(_sound_op(w))
            if remap_state(w):
                remaps.append(_remap_op(w))
            if w.get("from"):
                notes.append(Operation("set_note", cid, {"clip_id": cid, "note": w["from"]}))
            effects += _effect_ops(cid, [], w.get("effects", []))
            continue
        effects += _effect_ops(cid, old.get("effects", []), w.get("effects", []))
        if old.get("from") != w.get("from"):
            notes.append(Operation("set_note", cid, {"clip_id": cid, "note": w.get("from")}))
        if (motion_tracks(old.get("animate")), old.get("animation")) != (motion_tracks(w.get("animate")),
                                                                          w.get("animation")):
            animations.append(_animation_op(w))
        if sound_state(old) != sound_state(w):
            sounds.append(_sound_op(w))
        # Kdenlive rewrites a time map when the clip is resized (requestRemapResize): send it again
        if remap_state(old) != remap_state(w) or (remap_state(w) and old["duration"] != w["duration"]):
            # a remap that goes is taken off before the clip is placed (Kdenlive resizes it then)
            (remaps if remap_state(w) else speeds).append(_remap_op(w))
        if old["speed"] != w["speed"]:
            speeds.append(Operation("set_speed", cid, {"clip_id": cid, "speed": w["speed"]}))
        if any(old[f] != w[f] for f in PLACEMENT_FIELDS if f != "in") or _chain_in(old) != _chain_in(w):
            pending.append((w, old))  # a remapped clip's in is where its speed lane starts: set_remap

    deleted = {op.target for op in deletes}
    occ = {c["id"]: (c["track"], c["start"], c["start"] + c["duration"])
           for c in current["clips"] if not (c["managed"] and c["id"] in deleted) and "partner_of" not in c}
    placements = _order_placements(pending, occ, track_order)

    cur_markers = {m["at"]: m for m in current["markers"] if m["managed"]}
    want_markers = {m["at"]: m for m in wanted["markers"] if m["managed"]}
    marker_deletes, marker_adds = [], []
    for frame, m in sorted(cur_markers.items()):
        w = want_markers.get(frame)
        if w is None or (w["label"], w["color"]) != (m["label"], m["color"]):
            marker_deletes.append(Operation("delete_marker", frame, {"frame": frame}))
    for frame, w in sorted(want_markers.items()):
        m = cur_markers.get(frame)
        if m is None or (w["label"], w["color"]) != (m["label"], m["color"]):
            marker_adds.append(Operation("add_marker", frame, {"frame": frame, "label": w["label"], "color": w["color"]}))

    mix_removes, mix_adds = _mix_ops(current, wanted, cur, want, same)
    return (_plan_tracks(current, wanted) + deletes + mix_removes + marker_deletes + speeds + placements
            + mix_adds + animations + effects + sounds + remaps + notes + marker_adds)


def _mix_ops(current: dict, wanted: dict, cur: dict, want: dict, same) -> tuple[list[Operation], list[Operation]]:
    """Mixes that go (after the deletes, before anything moves) and mixes that come or change (after
    the clips are placed). A deleted clip takes its own mix with it.

    A mix is made again when either clip of the pair is replaced, moved, trimmed or sped up, or
    the previous clip is another one."""
    from .mixes import mix_options, previous_clip

    def changed(cid: str | None) -> bool:
        if cid is None or cid not in cur or cid not in want:
            return True
        o, w = cur[cid], want[cid]
        return not same(o, w) or any(o[f] != w[f] for f in PLACEMENT_FIELDS) or o["speed"] != w["speed"]

    removes, adds = [], []
    for cid in sorted(set(cur) | set(want)):
        o, w = cur.get(cid), want.get(cid)
        om, wm = (o or {}).get("mix"), (w or {}).get("mix")
        if not om and not wm:
            continue
        prev_o = previous_clip(current, o) if o and om else None
        prev_w = previous_clip(wanted, w) if w and wm else None
        redo = bool(om) and (not wm or changed(cid) or (prev_o or {}).get("id") != (prev_w or {}).get("id")
                             or changed((prev_o or {}).get("id")))
        if om and (redo or not wm) and cid in want and same(cur[cid], want[cid]):
            removes.append(Operation("remove_mix", cid, {"clip_id": cid}))
        if wm and prev_w is not None and (not om or redo):
            args = {"clip_id": cid, "previous_id": prev_w["id"], "duration": wm["duration"], "type": wm["type"]}
            if mix_options(wm):
                args["options"] = mix_options(wm)
            adds.append(Operation("add_mix", cid, args))
        elif wm and om and not redo and wm != om:
            args = {"clip_id": cid, "duration": wm["duration"], "type": wm["type"]}
            if mix_options(wm) or mix_options(om):
                args["options"] = mix_options(wm)
            adds.append(Operation("set_mix", cid, args))
    return removes, adds


def _effect_ops(cid: str, old: list[dict], new: list[dict]) -> list[Operation]:
    """Remove, add, change and reorder the managed effects of one clip (hand-made ones stay)."""
    from .effects import effect_key
    have = [e for e in old if e.get("managed", True)]
    want = [e for e in new if e.get("managed", True)]
    want_by_id = {e["id"]: e for e in want}
    ops: list[Operation] = []
    order = []
    for e in have:
        w = want_by_id.get(e["id"])
        if w is None or w["effect"] != e["effect"]:
            ops.append(Operation("remove_effect", cid, {"clip_id": cid, "effect_id": e["id"]}))
        else:
            order.append(e["id"])
    have_by_id = {e["id"]: e for e in have}
    for i, w in enumerate(want):
        if w["id"] not in order:
            ops.append(Operation("add_effect", cid, {"clip_id": cid, "effect": w, "index": i}))
            order.insert(i, w["id"])
            continue
        if effect_key(have_by_id[w["id"]]) != effect_key(w):
            ops.append(Operation("set_effect", cid, {"clip_id": cid, "effect": w}))
        if order.index(w["id"]) != i:
            ops.append(Operation("move_effect", cid, {"clip_id": cid, "effect_id": w["id"], "index": i}))
            order.remove(w["id"])
            order.insert(i, w["id"])
    return ops


def _remap_op(w: dict) -> Operation:
    return Operation("set_remap", w["id"], {"clip_id": w["id"], "remap": remap_state(w)})


def _sound_op(w: dict) -> Operation:
    return Operation("set_sound", w["id"], {"clip_id": w["id"], "sound": sound_state(w)})


def _animation_op(w: dict) -> Operation:
    animation = w.get("animation") or {}
    return Operation("set_animation", w["id"], {"clip_id": w["id"], "animate": motion_tracks(w.get("animate")),
                                                "rect": animation.get("rect"), "rotation": animation.get("rotation")})


def _order_placements(pending: list[tuple[dict, dict | None]], occ: dict[str, tuple[str, int, int]],
                      track_order: dict[str, int]) -> list[Operation]:
    """Order inserts, moves and trims so no step overlaps; park a clip to break a cycle."""
    ops: list[Operation] = []
    pending = sorted(pending, key=lambda p: (track_order.get(p[0]["track"], 0), p[0]["start"], p[0]["id"]))
    current = {w["id"]: (dict(old) if old else None) for w, old in pending}
    for _ in range(4 * len(pending) + 4):
        if not pending:
            return ops
        for i, (w, _old) in enumerate(pending):
            end = w["start"] + w["duration"]
            if _overlaps(w["track"], w["start"], end, occ, ignore=w["id"]):
                continue
            old = current[w["id"]]
            ops.extend([_insert_op(w)] if old is None else _placement_ops(old, w))
            occ[w["id"]] = (w["track"], w["start"], end)
            del pending[i]
            break
        else:
            ops.append(_park(pending, current, occ))
    raise PlanError("could not order placements without overlap")


def _park(pending: list[tuple[dict, dict | None]], current: dict[str, dict | None],
          occ: dict[str, tuple[str, int, int]]) -> Operation:
    """Move one blocking pending clip past the end of everything on its track."""
    targets = [(w["track"], w["start"], w["start"] + w["duration"], w["id"]) for w, _ in pending]
    for w, _ in pending:
        old = current[w["id"]]
        if old is None:
            continue
        t, s, e = occ[w["id"]]
        if not any(tt == t and ts < e and s < te for tt, ts, te, tid in targets if tid != w["id"]):
            continue
        far = max([e2 for (t2, _s2, e2) in occ.values() if t2 == t] +
                  [te for tt, _ts, te, _tid in targets if tt == t])
        occ[w["id"]] = (t, far, far + (e - s))
        old["start"] = far
        return Operation("move_clip", w["id"], {"clip_id": w["id"], "track": t, "start": far})
    raise PlanError("placements are blocked by clips the planner does not manage")


# -- apply and describe ----------------------------------------------------------------

def run_operation(backend: TimelineBackend, op: Operation) -> None:
    """Call the backend method named by ``op.kind`` with ``op.args``."""
    getattr(backend, op.kind)(**op.args)


def _summary(ops: list[Operation], label: str, removed: list[str], replaced: list[str], dry_run: bool) -> str:
    if not ops:
        return "No changes: the timeline already matches the spec."
    counts = Counter(op.kind for op in ops)
    parts = ", ".join(f"{n} {kind}" for kind, n in counts.items())
    verb = "Dry run, nothing changed: would apply" if dry_run else "Applied"
    text = f"{verb} {len(ops)} operation(s) as one undo step '{label}': {parts}."
    if removed or replaced:
        parts = []
        if removed:
            parts.append(f"{', '.join(removed)} (left out; a spec describes the whole sequence)")
        if replaced:
            parts.append(f"{', '.join(replaced)} (replaced: source changed)")
        text += (f"\n{'Would delete' if dry_run else 'Deleted'} {len(removed) + len(replaced)} clip(s): "
                 + "; ".join(parts) + ".")
    return text


def _empty_track_notes(current: dict, wanted: dict) -> list[Problem]:
    """A track the spec adds and puts nothing on (a kinetic text that needed fewer tracks, a typo)."""
    have = {t["id"] for t in current["tracks"]}
    used = {c["track"] for c in wanted["clips"]}
    return [Problem("empty_track", f"track '{t['id']}'", f"the spec adds track '{t['id']}' and puts no clip on it",
                    f"Remove track '{t['id']}' from tracks, or put the clip meant for it there (kinetic_text: "
                    "kt.tracks_needed says how many tracks it uses).")
            for t in wanted["tracks"] if t["id"] not in have and t["id"] not in used]


def _animation_notes(wanted: dict, fps: float) -> list[Problem]:
    from .effects import compile_effect
    notes: list[Problem] = []
    size = tuple(wanted["frame_size"])
    for c in wanted["clips"]:
        if c["managed"] and c.get("animate"):
            notes += compile_animate(c["animate"], fps, size, where=f"clip '{c['id']}' ")[1]
        for e in c.get("effects", []) if c["managed"] else []:
            if e.get("managed", True):
                notes += compile_effect(e, fps, c["duration"], size, where=f"clip '{c['id']}' effect ").notes
        if c["managed"] and sound_state(c).get("envelope"):
            notes += sound_level(sound_state(c), fps, where=f"clip '{c['id']}' volume ")[1]
    return notes


def _mix_check(backend: TimelineBackend, wanted: dict, context: dict | None) -> list[Problem]:
    """Mix neighbours and handles; source lengths from the context or the backend."""
    from .mixes import mix_problems
    if not any(c.get("mix") for c in wanted["clips"]):
        return []
    return mix_problems(wanted, (context or {}).get("source_lengths") or getattr(backend, "source_length", None))


def _remap_check(backend: TimelineBackend, wanted: dict, fps: float, context: dict | None) -> list[Problem]:
    """Remapped clips: the map stays inside the source; no mix into a remapped clip."""
    if not any(remap_state(c) for c in wanted["clips"]):
        return []
    return remap_problems(wanted, fps, (context or {}).get("source_lengths") or getattr(backend, "source_length", None))


def _mix_notes(backend: TimelineBackend, wanted: dict, context: dict | None) -> list[Problem]:
    """``mix_clipping`` when the predicted mix peak is too high; peaks from the context or the backend."""
    peaks = (context or {}).get("source_peaks") or getattr(backend, "source_peak", None)
    if not peaks:
        return []
    return mix_note(mix_peak(wanted, peaks), wanted)


def apply_edit(backend: TimelineBackend, spec: dict, fps: float, context: dict | None = None,
               label: str = "apply_edit", dry_run: bool = False, library: Any = None) -> ApplyResult:
    """Bring the backend's timeline to the state ``spec`` describes, undone as one unit by ``undo_last_apply``.

    With ``dry_run=True`` it resolves, validates and plans, returns the operations and the
    summary, and runs nothing. The frame size comes from ``backend.snapshot()``.
    """
    expect_sources = getattr(backend, "expect_sources", None)
    if callable(expect_sources) and not dry_run:  # the files go into the bin with the first read
        files = sorted({str(c.get("source")) for c in spec.get("clips", []) or []
                        if isinstance(c, dict) and isinstance(c.get("source"), str)})
        try:  # in the apply's undo group (E24)
            expect_sources(files, label)
        except TypeError:  # a backend without the label
            expect_sources(files)
    try:
        return _apply(backend, spec, fps, context, label, dry_run, library)
    finally:
        close = getattr(backend, "close_import_group", None)
        if callable(close):  # the apply stopped before begin: the imports are one undo step of their own
            close()


def _apply(backend: TimelineBackend, spec: dict, fps: float, context: dict | None, label: str, dry_run: bool,
           library: Any) -> ApplyResult:
    current = backend.snapshot()
    frame_size = tuple(current.get("frame_size") or DEFAULT_FRAME_SIZE)
    problems = validate(spec, fps, context, frame_size, library)
    if problems:
        return ApplyResult(False, [], problems, f"Not applied: {len(problems)} problem(s) in the spec.",
                           dry_run=dry_run)
    wanted = normalize(spec, fps, context, frame_size, library)
    wanted = timeline_audio_order(current, wanted)
    problems = check_against_current(current, wanted) + _mix_check(backend, wanted, context)         + _remap_check(backend, wanted, fps, context)
    if problems:
        return ApplyResult(False, [], problems,
                           f"Not applied: {len(problems)} conflict(s) with the current timeline.", dry_run=dry_run)
    has_audio = getattr(backend, "has_audio", None)
    if callable(has_audio):
        from .streams import partner_problems
        problems = partner_problems(wanted, has_audio, current)
        if problems:
            return ApplyResult(False, [], problems, f"Not applied: {len(problems)} sound part(s) cannot be "
                               "placed.", dry_run=dry_run)
    ops = plan(current, wanted)
    wanted_ids = {c["id"] for c in wanted["clips"] if c["managed"]}
    removed = [op.target for op in ops if op.kind == "delete_clip" and op.target not in wanted_ids]
    replaced = [op.target for op in ops if op.kind == "delete_clip" and op.target in wanted_ids]
    notes = _animation_notes(wanted, fps) + _mix_notes(backend, wanted, context) + _empty_track_notes(current, wanted)         + remap_notes(wanted, fps)
    if dry_run:
        summary = _summary(ops, label, removed, replaced, True)
        if ops and getattr(backend, "undo_grouped", True) is False:
            summary = summary.replace(f"as one undo step '{label}'",
                                      f"as one apply '{label}' (several undo steps here, undone together by "
                                      "undo_last_apply)", 1)
        return ApplyResult(True, ops, [], summary, notes, dry_run=True)
    if ops:
        backend.begin(label)
        done = 0
        mark = getattr(backend, "start_operation", None)
        try:
            for op in ops:
                if callable(mark):
                    mark(done)
                run_operation(backend, op)
                done += 1
            backend.commit()  # a batch backend sends the calls here
        except BackendError as exc:
            backend.rollback()
            at = getattr(exc, "operation", None)
            done = min(at if at is not None else done, len(ops) - 1)
            op = ops[done]
            stuck = getattr(backend, "rollback_error", None)
            undone = (f"the {done} operation(s) before it were undone" if not stuck
                      else f"and the rollback failed: {stuck}")
            problem = Problem(
                "operation_failed", f"operation {done + 1} of {len(ops)}: {op}",
                f"the timeline refused {op.kind} for {op.target!r}: {exc}; {undone}",
                (f"Check {op.target!r} against describe(backend) (track, free space, source file), change the spec "
                 f"or the timeline, then apply again.") if not stuck else
                "Undo the partial apply in Kdenlive (Edit > Undo), check describe(backend), then apply again.")
            return ApplyResult(False, [], [problem], f"Not applied: {op.kind} for {op.target!r} failed; "
                               + ("nothing changed." if not stuck else "the timeline is PARTLY CHANGED."), notes)
        except Exception:
            backend.rollback()
            raise
    summary = _summary(ops, label, removed, replaced, False)
    steps = getattr(backend, "last_undo_steps", None) if ops else None
    if steps == 0:  # measured: Kdenlive recorded nothing for these operations
        kinds = ", ".join(sorted({op.kind for op in ops}))
        summary = summary.replace(f"as one undo step '{label}'", "but Kdenlive recorded NO undo step for them", 1)
        summary += (f"\nThese operations cannot be undone with undo_last_apply or Edit > Undo: {kinds}. To go back, "
                    "apply the earlier spec again.")
    elif getattr(backend, "undo_grouped", True) is False and isinstance(steps, int):
        summary = summary.replace(f"as one undo step '{label}'",
                                  f"as {steps} undo step(s) '{label}', undone together by undo_last_apply", 1)
    imported = getattr(backend, "last_import_steps", 0) if ops else 0
    if isinstance(imported, int) and imported > 0:
        summary += (f"\nImporting the new files into the bin made {imported} more undo step(s) before it; "
                    "undo_last_apply undoes them too.")
    return ApplyResult(True, ops, [], summary, notes)


def describe(backend: TimelineBackend) -> dict:
    """Return the timeline in canonical form; edit it and pass it back to ``apply_edit``."""
    return backend.snapshot()
