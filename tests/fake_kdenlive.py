"""A small model of Kdenlive behind the ``kdenlive_api.dbus_client`` method names, for tests.

It reproduces what ``KdenliveBackend`` must cope with:

- integer timeline clip ids that are never reused, so a deleted and re-inserted clip has a
  new id;
- a source listed in ``audio_sources`` inserted on a video track also creates a grouped
  audio part on the mirror audio track (k-th video track from the bottom <-> k-th audio track
  from the top); the insert fails when that range is taken, as in ``requestClipInsertion``;
  a bin id with the ``A`` prefix inserts the sound only, ``V`` the picture only;
- ``set_clip_speed`` (percent) changes the duration of the clip and its group;
- grouped clips move, resize and get deleted together;
- a changing call makes one or more undo steps (``STEPS``; live Kdenlive made 22 steps for
  7 operations); ``undo(n)`` restores the state before the last n steps;
- ``get_clip_effects`` returns display names (``EFFECT_NAMES``), as live Kdenlive does.

``fail`` maps a method name to a predicate on its arguments; when it is true the call
raises ``RuntimeError("D-Bus call failed")``.

``batch(calls, label=None, stop_on_error=True)`` follows the scripting 3 contract of the fork
(``mcp_kdenlive.edit.kdenlive_calls``: references, loose ``expect``, a labelled batch is one undo
step and is undone when a call fails). ``round_trips`` counts calls from outside: one per
client method and one per batch, whatever runs inside.
"""

from __future__ import annotations

import copy
import functools
import inspect
from pathlib import Path

from mcp_kdenlive.edit import kdenlive_calls as K


STEPS = {"insert_clip": 3, "move_clip": 2, "resize_clip": 2, "slip_clip": 2, "add_clip_effect": 2}
EFFECT_NAMES = {"qtblend": "Transform"}


class BatchCallError(RuntimeError):
    def __init__(self, method, error, arg=None):
        super().__init__(f"{method}{f' (argument {arg})' if arg is not None else ''}: {error}")
        self.method, self.error, self.arg = method, error, arg


class BatchResult(list):
    """As ``kdenlive_api.batch.BatchResult``: per-call dicts, ``ok``, ``rolled_back``, ``values()``."""

    def __init__(self, reply):
        super().__init__(reply.get("results") or [])
        self.ok, self.rolled_back, self.error = bool(reply.get("ok")), bool(reply.get("rolled_back")), reply.get("error")

    def values(self):
        out = []
        for r in self:
            if not r.get("ok"):
                raise BatchCallError(str(r.get("method")), str(r.get("error", "failed")), r.get("arg"))
            out.append(r.get("value"))
        return out


def _six_digits(text: str) -> str:
    try:
        return " ".join(f"{float(x):.6g}" for x in text.split())
    except ValueError:
        return text


def _numbers(text: str) -> bool:
    try:
        [float(x) for x in text.split()]
    except ValueError:
        return False
    return bool(text.split())


def _clock(frame: int, fps: float) -> str:
    """MLT's time_clock_from_frames: ``%02d:%02d:%06.3f``."""
    import math
    hours = int(frame / (fps * 3600))
    frame -= math.floor(hours * 3600 * fps)
    mins = int(frame / (fps * 60))
    frame -= math.floor(mins * 60 * fps)
    return f"{hours:02d}:{mins:02d}:{frame / fps:06.3f}"


def _clock_keys(value, fps: float):
    import re
    if not isinstance(value, str) or not re.match(r"^\s*\d+[^=\d:.,;]?=", value):
        return value
    out = []
    for part in value.split(";"):
        m = re.match(r"^(\s*)(\d+)([^=\d:.,;]?)=", part)
        out.append(f"{m.group(1)}{_clock(int(m.group(2)), fps)}{m.group(3)}={part[m.end():]}" if m else part)
    return ";".join(out)


def _as_kdenlive_writes(params: dict) -> dict:
    """What Kdenlive stores (live rows 26 and 44): when one parameter of an effect is keyed, every other
    numeric parameter becomes a key at the last key frame (``10=0.740104``), and key values keep 6
    significant digits (``1.500926`` -> ``1.50093``). ``disable`` stays plain."""
    from mcp_kdenlive.edit.animate import param_keys
    keyed = {k: param_keys(v) for k, v in params.items() if isinstance(v, str) and param_keys(v)}
    if not keyed:
        return params
    last = max(f for keys in keyed.values() for f, _, _ in keys)
    out = {}
    for k, v in params.items():
        if k in keyed:
            out[k] = ";".join(f"{f}{e}={_six_digits(t)}" for f, e, t in keyed[k])
        elif k != "disable" and _numbers(str(v)):
            out[k] = f"{last}={_six_digits(str(v))}"
        else:
            out[k] = v
    return out


def _value_at(keys: list[tuple[int, str, str]], frame: int) -> str:
    """A parameter's value at ``frame`` from its keys: held before the first and after the last key, linear
    between two numeric keys (live interpolates by the key type), else the earlier key's text."""
    if frame <= keys[0][0]:
        return keys[0][2]
    for (fa, _, ta), (fb, _, tb) in zip(keys, keys[1:]):
        if fa <= frame <= fb:
            if not (_numbers(ta) and _numbers(tb)) or len(ta.split()) != len(tb.split()):
                return ta
            t = (frame - fa) / (fb - fa)
            return " ".join(f"{float(x) + (float(y) - float(x)) * t:.6g}" for x, y in zip(ta.split(), tb.split()))
    return keys[-1][2]


def _aligned_keys(params: dict, written: str) -> dict:
    """As the fork's ``set_effect_param`` after ``written`` got a new value: the other keyed
    parameters first lose the keys (never the first) that only repeat the value of the keys around them, at
    frames ``written`` has no key at; then every keyed parameter gets a key at every frame any of them has
    one, holding the parameter's own value there, with the ease letter the others have at that frame.
    Kdenlive keeps those frames equal, and a trim takes one parameter's frames for all."""
    from mcp_kdenlive.edit.animate import param_keys
    keyed = {k: param_keys(v) for k, v in params.items() if isinstance(v, str) and param_keys(v)}
    if len(keyed) < 2 or written not in keyed:
        return params
    keep = {f for f, _, _ in keyed[written]}
    for name, keys in keyed.items():
        if name == written:
            continue
        kept = [keys[0]]
        for i, key in enumerate(keys[1:], start=1):
            after = keys[i + 1][2] if i + 1 < len(keys) else key[2]
            if key[0] in keep or not (kept[-1][2] == key[2] == after):
                kept.append(key)
        keyed[name] = kept
    eases: dict[int, str] = {}
    for keys in keyed.values():
        for f, e, _ in keys:
            eases.setdefault(f, e)
    out = dict(params)
    for name, keys in keyed.items():
        have = {f for f, _, _ in keys}
        merged = sorted(keys + [(f, eases[f], _value_at(keys, f)) for f in eases if f not in have])
        text = ";".join(f"{f}{e}={t}" for f, e, t in merged)
        if param_keys(text) != param_keys(params[name]):
            out[name] = text
    return out


def _plain(v):
    return [_plain(x) for x in v] if isinstance(v, (list, tuple)) else v


def _entry(call):
    """As ``kdenlive_api.batch``: (method, args), (method, args, expect) or a dict."""
    if isinstance(call, dict):
        entry = {"method": call["method"], "args": [_plain(a) for a in call.get("args", [])]}
        expect = call.get("expect")
    else:
        method, args, *rest = call
        entry, expect = {"method": method, "args": [_plain(a) for a in args]}, (rest[0] if rest else None)
    if expect is not None:
        entry["expect"] = expect
    return entry


class FakeClient:
    def __init__(self, project_path: str | Path | None = None, fps: float = 25, size=(1920, 1080),
                 audio_sources=(), default_length: int = 2500):
        self.project_path = str(project_path) if project_path else ""
        self.fps, self.size = fps, tuple(size)
        self.audio_sources = set(audio_sources) if isinstance(audio_sources, (list, tuple)) else audio_sources
        self.default_length = default_length
        self.tracks: list[dict] = []           # {"id", "name", "audio", "position"}
        self.bin: dict[str, dict] = {}
        self.clips: dict[int, dict] = {}       # {"id","trackId","position","duration","in","binId","group"}
        self.effects: dict[int, dict[str, dict]] = {}
        self.mixes: dict[int, tuple[int, int]] = {}  # later clip -> (earlier clip, frames)
        self.mix_params: dict[int, dict[str, str]] = {}  # later clip -> params set by set_mix_param
        self.guides: dict[int, dict] = {}
        self.properties: dict[str, str] = {}
        self.undo_stack: list[tuple] = []
        self.installed: dict[str, dict] = {}  # install_effect: name -> descriptor (never a real file)
        self.log: list[tuple] = []             # every changing call
        self.fail: dict = {}
        self._next_id = 10
        self._next_bin = 1
        self.round_trips = 0
        self._depth = 0
        self._batch_group: int | None = None

    def __getattribute__(self, name):
        attr = object.__getattribute__(self, name)
        if name.startswith("_") or not inspect.ismethod(attr):
            return attr

        @functools.wraps(attr)
        def counted(*args, **kwargs):
            outer = object.__getattribute__(self, "_depth") == 0
            if outer:
                self.round_trips += 1
            self._depth += 1
            try:
                return attr(*args, **kwargs)
            finally:
                self._depth -= 1
        return counted

    # -- scriptBatch (scripting 3) ----------------------------------------------------------

    def get_version(self):
        return {"kdenlive": "26.12.0-fake", "mlt": "7.42.0", "qt": "6.8", "scripting": 3}

    def _script(self, name, args):
        """Run one script method on this fake; the value as Kdenlive's JSON would carry it."""
        if name == "scriptInsertClip":
            zone = str(args[0]).split("/")
            if len(zone) == 3:
                return self.insert_clip(zone[0], args[1], args[2], int(zone[1]), int(zone[2]))
            return self.insert_clip(args[0], args[1], args[2])
        if name == "scriptAddClipEffect":
            return self.add_clip_effect(args[0], args[1], dict(zip(args[2], args[3])))
        if name == "scriptUndoStatus":
            return ";".join(f"{k}={v}" for k, v in self.undo_status().items())
        if name == "scriptUndo":
            return self.undo(*args)
        if name in ("scriptBeginUndoGroup", "scriptEndUndoGroup"):
            fn = getattr(self, "begin_undo_group" if name == "scriptBeginUndoGroup" else "end_undo_group", None)
            if fn is None:
                raise LookupError("no such method")
            out = fn(*args)
            return True if out is None else out
        method = next((m for m, (script, _) in K.SCRIPT.items() if script == name), None)
        fn = getattr(self, method, None) if method else None
        if not callable(fn):
            raise LookupError("no such method")
        return fn(*args)

    def batch(self, calls, label=None, stop_on_error=True):
        request = {"calls": [_entry(c) for c in calls]}
        grouped = bool(label)
        in_group = grouped or self._batch_group is not None or getattr(self, "_group_start", None) is not None
        start = len(self.undo_stack)
        self._labelled_start = start if grouped else None
        results, all_ok = [], True
        for n, call in enumerate(request["calls"]):
            name, args = call["method"], call.get("args", [])
            res = {"method": name, "index": n}
            sig = K.SIGNATURES.get(name)
            try:
                if not name.startswith("script") or name == "scriptBatch":
                    raise LookupError("not allowed in a batch")
                if sig is None:
                    raise LookupError("no such method")
                if len(args) not in (len(sig), len(sig) - (1 if name in ("scriptImportMedia", "scriptUndo",
                                                                         "scriptCreateColorClip") else 0)):
                    raise LookupError(f"wrong number of arguments ({len(args)})")
                if in_group and name in K.DENIED_IN_GROUP:
                    raise LookupError("not allowed inside an undo group")
                values = []
                for a, (arg, kind) in enumerate(zip(args, sig)):
                    try:
                        values.append(K.convert(K.resolve(arg, results, n), kind, K.is_ref(arg)))
                    except ValueError as exc:
                        res["arg"] = a
                        raise LookupError(str(exc)) from exc
                try:
                    res["value"] = self._script(name, values)
                except LookupError:
                    raise
                except Exception as exc:  # noqa: BLE001 - as Kdenlive's catch
                    raise LookupError(f"exception: {exc}") from exc
                res["ok"] = True
                failed = K.expect_error(call.get("expect"), res["value"])
                if failed:
                    res["ok"], res["error"] = False, failed
            except LookupError as exc:
                res["ok"], res["error"] = False, str(exc)
            if not res["ok"]:
                all_ok = False
            results.append(res)
            if not all_ok and stop_on_error:
                break
        rolled_back = False
        self._labelled_start = None
        if grouped and len(self.undo_stack) > start:
            if not all_ok and stop_on_error:
                self.undo(len(self.undo_stack) - start)
                rolled_back = True
            else:
                del self.undo_stack[start + 1:]  # one undo step
        return BatchResult({"ok": all_ok, "results": results, "rolled_back": rolled_back})

    # -- helpers -------------------------------------------------------------------

    def _check_fail(self, method, *args):
        pred = self.fail.get(method)
        if pred is not None and pred(*args):
            raise RuntimeError("D-Bus call failed")

    def _state(self):
        return copy.deepcopy((self.tracks, self.bin, self.clips, self.effects, self.guides, self._next_id))

    def _change(self, method, *args):
        self._check_fail(method, *args)
        self.log.append((method, args))
        state = self._state()
        self.undo_stack.extend([state] + [copy.deepcopy(state) for _ in range(STEPS.get(method, 1) - 1)])

    def _new_id(self) -> int:
        self._next_id += 1
        return self._next_id

    def _free(self, tid, start, dur, ignore=()):
        if start < 0 or dur <= 0:
            return False
        return not any(c["trackId"] == tid and c["id"] not in ignore and start < c["position"] + c["duration"]
                       and c["position"] < start + dur for c in self.clips.values())

    def _group(self, kid):
        g = self.clips[kid]["group"]
        return [c["id"] for c in self.clips.values() if g is not None and c["group"] == g] or [kid]

    def _track(self, tid):
        return next((t for t in self.tracks if t["id"] == tid), None)

    def _mirror(self, tid):
        videos = sorted((t for t in self.tracks if not t["audio"]), key=lambda t: t["position"])
        audios = sorted((t for t in self.tracks if t["audio"]), key=lambda t: -t["position"])
        k = [t["id"] for t in videos].index(tid)
        return audios[k]["id"] if k < len(audios) else None

    # -- project -------------------------------------------------------------------

    def get_project_path(self):
        return self.project_path

    def get_project_fps(self):
        return float(self.fps)

    def get_project_resolution_width(self):
        return self.size[0]

    def get_project_resolution_height(self):
        return self.size[1]

    def save_project(self):
        """Writes the project properties as a small file (the live scripts read it back)."""
        if not self.project_path:
            return False
        import html
        Path(self.project_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.project_path).write_text("<mlt>" + "".join(
            f'<property name="{html.escape(k)}">{html.escape(str(v))}</property>' for k, v in self.properties.items())
            + "</mlt>\n", encoding="utf-8")
        return True

    def save_project_as(self, path):
        self.project_path = str(path)
        return self.save_project()

    def get_project_property(self, key):
        return self.properties.get(key, "")

    def set_project_property(self, key, value):
        self.properties[key] = value
        return True

    def undo(self, steps=1):
        if not self.undo_stack:
            return False
        state = None
        for _ in range(min(steps, len(self.undo_stack))):
            state = self.undo_stack.pop()
        self.tracks, self.bin, self.clips, self.effects, self.guides, self._next_id = state
        return True

    _labelled_start = None

    def get_undo_state(self):
        """As scriptGetUndoIndex (contract 4): inside an open group (a labelled batch, or begin_undo_group)
        ``index`` is the value before the group and ``count`` already holds it."""
        start = getattr(self, "_group_start", None)
        start = self._labelled_start if start is None else start
        if start is not None:
            return {"index": start, "count": start + 1, "clean": False, "group_open": True}
        n = len(self.undo_stack)
        return {"index": n, "count": n, "clean": False, "group_open": False}

    def undo_status(self):
        return {"can_undo": str(bool(self.undo_stack)).lower(), "index": str(len(self.undo_stack)),
                "count": str(len(self.undo_stack))}

    # -- bin -------------------------------------------------------------------------

    def get_title_xml(self, bin_id):
        """The title file's text, as Kdenlive gives the XML of a title clip."""
        url = self.bin.get(str(bin_id), {}).get("url", "")
        return Path(url).read_text(encoding="utf-8") if str(url).endswith(".kdenlivetitle") else ""

    def get_available_effects(self):
        from mcp_kdenlive.edit.effects import EFFECTS
        ids = sorted({e.kdenlive for e in EFFECTS.values()} | {"qtblend", "volume", "fadein", "fadeout"})
        return [{"id": i, "name": i, "type": "audio" if i in ("volume", "fadein", "fadeout") else "video"} for i in ids]

    def import_subtitle(self, file_path, offset=0, encoding="UTF-8"):
        """Dialogue lines of an .ass file (text after the ninth comma, override tags kept) or SRT blocks."""
        text = Path(file_path).read_text(encoding=encoding.lower().replace("utf-8", "utf-8-sig"))
        subs = getattr(self, "subtitles", [])
        for line in text.splitlines():
            if line.startswith("Dialogue:"):
                subs.append({"id": len(subs), "layer": 0, "text": line.split(",", 9)[9]})
        self.subtitles = subs
        return True

    def get_subtitles(self):
        return [dict(s) for s in getattr(self, "subtitles", [])]

    def delete_subtitle(self, subtitle_id):
        """scriptDeleteSubtitle: removes the subtitle with that id, False when there is none (no undo step,
        as SubtitleModel::removeSubtitle)."""
        subs = getattr(self, "subtitles", [])
        keep = [s for s in subs if int(s["id"]) != int(subtitle_id)]
        self.subtitles = keep
        return len(keep) < len(subs)

    def import_media(self, file_paths, folder_id="-1"):
        ids = []
        for path in file_paths:
            self._check_fail("import_media", path)
            known = next((b for b, item in self.bin.items() if item["url"] == str(path)), None)
            if known is not None:
                ids.append(known)
                continue
            if self.import_undo_steps:  # as Kdenlive: an import is an undo step (live 2026-12-07)
                state = self._state()
                self.undo_stack.extend(copy.deepcopy(state) for _ in range(self.import_undo_steps))
            bid = str(self._next_bin)
            self._next_bin += 1
            self.bin[bid] = {"id": bid, "url": str(path), "duration": self.default_length,
                             "audio": str(path) in self.audio_sources}
            ids.append(bid)
        return ids

    import_undo_steps = 0
    """Undo steps per imported file; 0 keeps the older fakes' behaviour (no undo step)."""

    colour_url = "resource"
    """What get_timeline_clip_info gives as the url of a colour clip (GUESS, LIVE_TEST row 65):
    "resource" gives MLT's 0xrrggbbaa, "empty" gives ""."""

    def create_color_clip(self, name, color, duration, folder_id="-1"):
        """As scriptCreateColorClip: "#RRGGBB[AA]" or "0xRRGGBBAA"; the bin id, or "-1"."""
        import re
        m = re.match(r"^(?:#|0x)([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$", str(color).strip())
        if not m or int(duration) <= 0:
            return "-1"
        self._change("create_color_clip", name, color, duration)
        bid = str(self._next_bin)
        self._next_bin += 1
        url = "0x" + (m.group(1) + (m.group(2) or "ff")).lower() if self.colour_url == "resource" else ""
        self.bin[bid] = {"id": bid, "url": url, "duration": int(duration), "audio": False, "name": name}
        return bid

    def get_all_clip_ids(self):
        return list(self.bin)

    def get_clip_properties(self, bin_id):
        return dict(self.bin.get(bin_id, {"id": bin_id}))

    # -- tracks ----------------------------------------------------------------------

    def get_all_tracks_info(self):
        return [{"id": t["id"], "name": t["tag"], "audio": t["audio"], "position": t["position"]}
                for t in self.tracks]

    def get_track_name(self, track_id):
        t = self._track(track_id)
        return t["name"] if t else ""

    def add_track(self, name, audio_track):
        self._change("add_track", name, audio_track)
        tid = self._new_id()
        n = sum(1 for t in self.tracks if t["audio"] == audio_track) + 1
        self.tracks.append({"id": tid, "name": name, "tag": ("A" if audio_track else "V") + str(n),
                            "audio": bool(audio_track), "position": len(self.tracks)})
        return tid

    # -- clips -----------------------------------------------------------------------

    def _info(self, c):
        return {"id": c["id"], "position": c["position"], "duration": c["duration"], "trackId": c["trackId"],
                "in": c["in"], "out": c["in"] + c["duration"] - 1, "binId": c["binId"],
                "url": self.bin[c["binId"]]["url"], "name": Path(self.bin[c["binId"]]["url"]).name}

    def get_clips_on_track(self, track_id):
        return [self._info(c) for c in self.clips.values() if c["trackId"] == track_id]

    def get_timeline_clip_info(self, clip_id):
        c = self.clips.get(clip_id)
        return self._info(c) if c else {}

    def insert_clip(self, bin_clip_id, track_id, position, in_point=None, out_point=None):
        """With ``in_point`` and ``out_point`` (inclusive) the clip goes in with that source window."""
        self._check_fail("insert_clip", bin_clip_id, track_id, position)
        mode, bid = "", bin_clip_id
        if bid[:1] in ("A", "V"):
            mode, bid = bid[0], bid[1:]
        track, item = self._track(track_id), self.bin.get(bid)
        if track is None or item is None:
            return -1
        cin, length = 0, item["duration"]
        if in_point is not None:
            cin, length = int(in_point), int(out_point) - int(in_point) + 1
            if cin < 0 or length <= 0 or cin + length > item["duration"]:
                return -1
        if not self._free(track_id, position, length):
            return -1
        partner_track = None
        if not track["audio"] and item["audio"] and mode != "V":
            partner_track = self._mirror(track_id)
            if partner_track is None and any(t["audio"] for t in self.tracks):
                return -1
            if partner_track is not None and not self._free(partner_track, position, length):
                return -1
        self._change("insert_clip", bin_clip_id, track_id, position)
        kid = self._new_id()
        group = None
        if partner_track is not None:
            group = kid
            pid = self._new_id()
            self.clips[pid] = {"id": pid, "trackId": partner_track, "position": position, "duration": length,
                               "in": cin, "binId": bid, "group": group}
        self.clips[kid] = {"id": kid, "trackId": track_id, "position": position, "duration": length, "in": cin,
                           "binId": bid, "group": group}
        return kid

    def move_clip(self, clip_id, track_id, position):
        self._check_fail("move_clip", clip_id, track_id, position)
        if clip_id not in self.clips or self._track(track_id) is None:
            return False
        c = self.clips[clip_id]
        delta = position - c["position"]
        members = self._group(clip_id)
        for m in members:
            o = self.clips[m]
            tid = track_id if m == clip_id else o["trackId"]
            if not self._free(tid, o["position"] + delta, o["duration"], ignore=members):
                return False
        self._change("move_clip", clip_id, track_id, position)
        self._reinserted(clip_id)
        for m in members:
            self.clips[m]["position"] += delta
        c["trackId"] = track_id
        return True

    def resize_clip(self, clip_id, new_duration, from_right):
        self._check_fail("resize_clip", clip_id, new_duration, from_right)
        if clip_id not in self.clips:
            return -1
        members = self._group(clip_id)
        for m in members:
            o = self.clips[m]
            d = o["duration"] - new_duration
            start, cin = (o["position"], o["in"]) if from_right else (o["position"] + d, o["in"] + d)
            if cin < 0 or new_duration <= 0 or cin + new_duration > self.bin[o["binId"]]["duration"]:
                return -1
            if not self._free(o["trackId"], start, new_duration, ignore=members):
                return -1
        self._change("resize_clip", clip_id, new_duration, from_right)
        for m in members:
            o = self.clips[m]
            d = o["duration"] - new_duration
            if not from_right:
                o["position"] += d
                o["in"] += d
            o["duration"] = new_duration
        return new_duration

    def slip_clip(self, clip_id, offset):
        self._check_fail("slip_clip", clip_id, offset)
        if clip_id not in self.clips:
            return False
        members = self._group(clip_id)
        for m in members:
            o = self.clips[m]
            length = self.bin[o["binId"]]["duration"] * 100.0 / o.get("speed", 100.0)  # in sped-up frames
            if o["in"] + offset < 0 or o["in"] + offset + o["duration"] > length:
                return False
        self._change("slip_clip", clip_id, offset)
        for m in members:
            self.clips[m]["in"] += offset
            self.clips[m]["slipped"] = True
        return True

    # Before fork 1ba160fad1 (live 2026-12-07, rows 36, 47) Kdenlive inserted a clip again for a move, a
    # speed change and a mix, and a slipped in point fell back to 0. The fixed fork keeps it (the default
    # here); set True on an instance to model the old build.
    lose_slipped_in = False

    def _reinserted(self, clip_id):
        for m in self._group(clip_id):
            o = self.clips[m]
            if self.lose_slipped_in and o.pop("slipped", False):
                o["in"] = 0

    def delete_timeline_clip(self, clip_id):
        self._check_fail("delete_timeline_clip", clip_id)
        if clip_id not in self.clips:
            return False
        self._change("delete_timeline_clip", clip_id)
        for m in self._group(clip_id):
            del self.clips[m]
            self.effects.pop(m, None)
            self.mixes = {b: (a, d) for b, (a, d) in self.mixes.items() if m not in (a, b)}
        return True

    def get_group_info(self, item_id):
        if item_id not in self.clips or self.clips[item_id]["group"] is None:
            return {"isInGroup": False, "members": []}
        return {"isInGroup": True, "members": [{"id": m, "trackId": self.clips[m]["trackId"]}
                                               for m in self._group(item_id)]}

    # -- time remap (scriptapi_keyframes.cpp, TimelineModel::requestClipTimeRemap) --------------

    def enable_time_remap(self, clip_id, enable=True):
        """One undo step; the grouped sound part follows. Turning it off gives the clip the length of
        the source span its map played (requestClipTimeRemap: "Restore input duration")."""
        if clip_id not in self.clips:
            return False
        if bool(enable) == bool(self.clips[clip_id].get("remap")):
            return True
        self._change("enable_time_remap", clip_id, enable)
        for k in self._group(clip_id):
            c = self.clips[k]
            if enable:
                c["remap"] = {"time_map": "", "pitch": 0, "image_mode": "nearest"}
            else:
                old = c.pop("remap")
                keys = [x for x in old.get("time_map", "").split(";") if "=" in x]
                if keys:
                    c["duration"] = max(1, round(float(keys[-1].split("=")[1]) * float(self.fps)))
        return True

    def set_time_remap(self, clip_id, time_map="", pitch=0, image_mode="nearest"):
        """One undo step; refused (False) when time remap is off. Only the clip asked."""
        c = self.clips.get(clip_id)
        if c is None or not c.get("remap"):
            return False
        self._change("set_time_remap", clip_id, time_map, pitch, image_mode)
        if time_map:
            c["remap"]["time_map"] = time_map
        c["remap"]["pitch"] = int(pitch)
        if image_mode:
            c["remap"]["image_mode"] = image_mode
        return True

    def get_time_remap(self, clip_id):
        c = self.clips.get(clip_id)
        if c is None:
            return {}
        if not c.get("remap"):
            return {"enabled": False}
        return {"enabled": True, **c["remap"]}

    def set_clip_speed(self, clip_id, speed, pitch_compensate=False):
        self._check_fail("set_clip_speed", clip_id, speed)
        if clip_id not in self.clips or speed <= 0:
            return False
        self._change("set_clip_speed", clip_id, speed, pitch_compensate)
        self._reinserted(clip_id)
        for m in self._group(clip_id):
            o = self.clips[m]
            old = o.get("speed", 100.0)
            o["duration"] = max(1, round(o["duration"] * old / speed))
            o["in"] = round(o["in"] * old / speed)  # live 26.12 fork: in counts sped-up frames (10 -> 20 at 50 %)
            o["speed"] = float(speed)
        return True

    # -- effects ---------------------------------------------------------------------

    def get_clip_effects(self, clip_id):
        names = getattr(self, "effect_names", EFFECT_NAMES)
        return ",".join(names.get(e, e) for e in self.effects.get(clip_id, {}))

    def get_clip_effect_ids(self, clip_id):
        """Effect ids in stack order (kdenlive-api: scriptGetClipEffectIds). Set the attribute to
        None on an instance to model a client without it."""
        return [e.split("~")[0] for e in self.effects.get(clip_id, {})]

    def add_clip_effect(self, clip_id, effect_id, params=None):
        self._check_fail("add_clip_effect", clip_id, effect_id, params)
        if clip_id not in self.clips:
            return False
        self._change("add_clip_effect", clip_id, effect_id, params)
        self.effects.setdefault(clip_id, {})[effect_id] = _as_kdenlive_writes(dict(params or {}))
        return True

    def set_effect_param(self, clip_id, effect_id, param_name, value):
        self._check_fail("set_effect_param", clip_id, effect_id, param_name, value)
        if effect_id not in self.effects.get(clip_id, {}):
            return False
        self._change("set_effect_param", clip_id, effect_id, param_name, value)
        self.effects[clip_id][effect_id][param_name] = value
        self.effects[clip_id][effect_id] = _aligned_keys(_as_kdenlive_writes(self.effects[clip_id][effect_id]), param_name)
        return True

    def get_effect_param(self, clip_id, effect_id, param_name):
        return self.effects.get(clip_id, {}).get(effect_id, {}).get(param_name, "")

    def install_effect(self, name, descriptor):
        """As the client (fork bb8df463c4): gen_<name>.json in the user's effect folder, reload, the id.
        Recorded only. Not an undo step."""
        import re
        if not re.fullmatch(r"[a-z][a-z0-9_]*", name or ""):
            raise ValueError(f"effect name {name!r}: use lower-case letters, digits and underscores")
        if not descriptor.get("effectId") or not descriptor.get("shader"):
            raise ValueError("descriptor needs effectId and shader")
        self.installed[name] = descriptor
        return descriptor["effectId"]

    def reopen(self):
        """Save and open the project again. Kdenlive saves with the XML consumer's time_format "clock"
        (projectitemmodel.cpp), so every key reads back as a clock time (``00:00:00.400=0.5``) until it
        is set again; undo history is gone."""
        for params in self.effects.values():
            for fx in params.values():
                for name, value in fx.items():
                    fx[name] = _clock_keys(value, float(self.fps))
        self.undo_stack.clear()

    def remove_clip_effect(self, clip_id, effect_id):
        if effect_id not in self.effects.get(clip_id, {}):
            return False
        self._change("remove_clip_effect", clip_id, effect_id)
        del self.effects[clip_id][effect_id]
        return True

    # -- sound (scriptapi_effects.cpp: a volume effect, Kdenlive's fadein and fadeout) ----

    def set_clip_volume(self, clip_id, dB):
        """As scriptSetClipVolume since fork a7fa090d86: sets the clip's one volume effect, or adds it;
        one undo step per change, none when the value is unchanged."""
        if clip_id not in self.clips:
            return False
        stack = self.effects.setdefault(clip_id, {})
        if "volume" in stack and stack["volume"].get("level") == str(dB):
            return True
        self._change("set_clip_volume", clip_id, dB)
        stack.setdefault("volume", {})["level"] = str(dB)
        return True

    def get_clip_volume(self, clip_id):
        return float(self.effects.get(clip_id, {}).get("volume", {}).get("level", 0.0))

    def set_audio_fade(self, clip_id, fade_in_frames, fade_out_frames):
        if clip_id not in self.clips:
            return False
        self._change("set_audio_fade", clip_id, fade_in_frames, fade_out_frames)
        stack = self.effects.setdefault(clip_id, {})
        for name, n in (("fadein", fade_in_frames), ("fadeout", fade_out_frames)):
            if n >= 0:
                stack.setdefault(name, {})["out"] = n
        return True

    # -- mixes (scriptapi_effects.cpp: a centred luma mix; the later clip starts earlier) ----

    def _move_edge_keys(self, kid, old, new):
        """As Kdenlive's ``KeyframeModelList::resizeKeyframes`` when a mix resizes a clip that has
        keys: the key at the old in (or out) point moves to the new one, so the ramp stretches."""
        if old == new:
            return
        for params in self.effects.get(kid, {}).values():
            for name, value in list(params.items()):
                if not isinstance(value, str) or "=" not in value:
                    continue
                parts = []
                for part in value.split(";"):
                    pos, _, rest = part.partition("=")
                    digits = pos.rstrip("~|abcdefghijklmnopqrstuvwxyz")
                    if digits.lstrip("-").isdigit() and int(digits) == old:
                        part = f"{new}{pos[len(digits):]}={rest}"
                    parts.append(part)
                params[name] = ";".join(parts)

    def _sound_part(self, kid):
        """The member of a clip's group on an audio track, or None."""
        if kid not in self.clips or self.clips[kid]["group"] is None:
            return None
        return next((m for m in self._group(kid) if m != kid and self._track(self.clips[m]["trackId"])["audio"]
                     and not self._track(self.clips[kid]["trackId"])["audio"]), None)

    def _can_mix(self, clip_id_a, clip_id_b, duration_frames):
        a, b = self.clips.get(clip_id_a), self.clips.get(clip_id_b)
        if not a or not b or a["trackId"] != b["trackId"] or a["position"] + a["duration"] != b["position"] \
                or clip_id_b in self.mixes:
            return False
        lost = self.lose_slipped_in and b.get("slipped")
        return (0 if lost else b["in"]) >= duration_frames - duration_frames // 2

    def add_mix(self, clip_id_a, clip_id_b, duration_frames):
        """As the 26.12 fork (fork's entry of 2026-12-07 10:55): on two clips with sound parts the
        sound parts get the same mix, in the same undo step."""
        if not self._can_mix(clip_id_a, clip_id_b, duration_frames):
            return False
        self._change("add_mix", clip_id_a, clip_id_b, duration_frames)
        self._reinserted(clip_id_a)
        self._reinserted(clip_id_b)
        self._make_mix(clip_id_a, clip_id_b, duration_frames)
        sa, sb = self._sound_part(clip_id_a), self._sound_part(clip_id_b)
        if sa is not None and sb is not None and self._can_mix(sa, sb, duration_frames):
            self._make_mix(sa, sb, duration_frames)
        return True

    def _make_mix(self, clip_id_a, clip_id_b, duration_frames):
        a, b = self.clips[clip_id_a], self.clips[clip_id_b]
        before, after = duration_frames - duration_frames // 2, duration_frames // 2
        self._move_edge_keys(clip_id_b, b["in"], b["in"] - before)
        self._move_edge_keys(clip_id_a, a["in"] + a["duration"] - 1, a["in"] + a["duration"] - 1 + after)
        b["position"] -= before
        b["in"] -= before
        b["duration"] += before
        a["duration"] += after
        self.mixes[clip_id_b] = (clip_id_a, duration_frames)

    def get_mix_params(self, clip_id):
        if clip_id not in self.clips:
            return {}
        a, d = self.mixes.get(clip_id, (None, 0))
        return {"clipId": clip_id, "duration": d, **({"mixCut": d - d // 2} if d else {}),
                "params": dict(self.mix_params.get(clip_id, {}))}

    def set_mix_duration(self, clip_id, new_duration):
        """Only this clip's mix: the mix of its sound part stays (as Kdenlive's own mix panel). A size
        that does not fit the source frames beyond the cut changes nothing and still returns True
        (``scriptSetMixDuration`` ignores the result of ``requestResizeMix``; fork's entry of 10:55)."""
        if clip_id not in self.mixes or new_duration < 1:
            return False
        a_id, d = self.mixes[clip_id]
        a, b = self.clips[a_id], self.clips[clip_id]
        old_before, old_after = d - d // 2, d // 2
        before, after = new_duration - new_duration // 2, new_duration // 2
        # As the fork: a duration the footage does not allow is refused and changes nothing. Live
        # measured both sides with a file source (right clip short, left clip short). Colour and title clips,
        # which Kdenlive can stretch: GUESS, they are limited here by their bin duration as file clips are
        if (b["in"] + old_before - before < 0
                or a["in"] + a["duration"] + after - old_after > self.bin[a["binId"]]["duration"]):
            return False
        self._change("set_mix_duration", clip_id, new_duration)
        self._move_edge_keys(clip_id, b["in"], b["in"] + old_before - before)
        self._move_edge_keys(a_id, a["in"] + a["duration"] - 1, a["in"] + a["duration"] - 1 + after - old_after)
        b["position"] += old_before - before
        b["in"] += old_before - before
        b["duration"] += before - old_before
        a["duration"] += after - old_after
        self.mixes[clip_id] = (a_id, new_duration)
        return True

    def add_mix_of_type(self, clip_id_a, clip_id_b, duration_frames, transition_id="luma"):
        if transition_id != "luma" or not self.add_mix(clip_id_a, clip_id_b, duration_frames):
            return False
        self.mix_params[clip_id_b] = {}
        return True

    def set_mix_param(self, clip_id, name, value):
        if clip_id not in self.mixes:
            return False
        self._change("set_mix_param", clip_id, name, value)
        self.mix_params.setdefault(clip_id, {})[name] = str(value)
        return True

    def remove_mix(self, clip_id):
        """As the 26.12 fork: only the mix goes, both clips get their lengths back."""
        if clip_id not in self.mixes:
            return False
        a_id, d = self.mixes[clip_id]
        a, b = self.clips[a_id], self.clips[clip_id]
        before, after = d - d // 2, d // 2
        self._change("remove_mix", clip_id)
        self._move_edge_keys(clip_id, b["in"], b["in"] + before)
        self._move_edge_keys(a_id, a["in"] + a["duration"] - 1, a["in"] + a["duration"] - 1 - after)
        b["position"] += before
        b["in"] += before
        b["duration"] -= before
        a["duration"] -= after
        del self.mixes[clip_id]
        self.mix_params.pop(clip_id, None)
        return True


    # -- guides ----------------------------------------------------------------------

    def add_guide(self, frame, comment, category):
        self._check_fail("add_guide", frame, comment, category)
        self._change("add_guide", frame, comment, category)
        self.guides[frame] = {"frame": frame, "comment": comment, "category": category}
        return True

    def get_guides(self):
        return [dict(g) for g in self.guides.values()]

    def delete_guide(self, frame):
        if frame not in self.guides:
            return False
        self._change("delete_guide", frame)
        del self.guides[frame]
        return True


class FakeClientWithNotes(FakeClient):
    """A client that has the planned ``get_clip_note`` / ``set_clip_note`` methods."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.notes: dict[int, str] = {}

    def get_clip_note(self, clip_id):
        return self.notes.get(clip_id, "") if clip_id in self.clips else ""

    def set_clip_note(self, clip_id, text):
        if clip_id not in self.clips:
            return False
        self.notes[clip_id] = text
        return True


    def cut_clip(self, clip_id, position):
        """A cut by hand (razor): the part after ``position`` is a new clip with the same note and effects."""
        c = self.clips.get(clip_id)
        if c is None or not c["position"] < position < c["position"] + c["duration"]:
            return False
        self._change("cut_clip", clip_id, position)
        off = position - c["position"]
        k = self._new_id()
        self.clips[k] = dict(copy.deepcopy(c), id=k, position=position, duration=c["duration"] - off,
                             group=None, **{"in": c["in"] + off})
        c["duration"] = off
        self.effects[k] = copy.deepcopy(self.effects.get(clip_id, {}))
        if clip_id in self.notes:
            self.notes[k] = self.notes[clip_id]
        return True


class FakeClientWithUndoGroup(FakeClientWithNotes):
    """A client with ``begin_undo_group(label)`` / ``end_undo_group()``: the steps between them
    collapse into one undo step. ``begin_undo_group`` returns None, as a void D-Bus call does."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.groups: list[tuple[str, str]] = []
        self._group_start: int | None = None

    def begin_undo_group(self, label):
        self.groups.append(("begin", label))
        self._group_start = len(self.undo_stack)

    def end_undo_group(self):
        self.groups.append(("end", ""))
        if self._group_start is not None:
            del self.undo_stack[self._group_start + 1:]
        self._group_start = None


class FakeClientOldMixes(FakeClient):
    """A program before the 26.12 fork: remove_mix deletes the clip, no typed mixes."""

    add_mix_of_type = None
    set_mix_param = None

    def remove_mix(self, clip_id):
        return self.delete_timeline_clip(clip_id)  # as the old scriptRemoveMix: requestItemDeletion
