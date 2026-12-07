"""``TimelineBackend`` on a running Kdenlive through the ``kdenlive_api.dbus_client`` client (M1 live, C1).

Rules implemented here (every point marked GUESS is behaviour of the real program that was
not measured yet; ``docs/agent-guide/LIVE_TEST.md`` turns them into a checklist):

- Transport (task 17). Every client call goes through one plan of calls (``kdenlive_calls.Call``:
  method, arguments, ``expect``, what a failure means). Two executors run that plan, chosen once
  in ``__init__`` (``transport``):
  * ``"batch"``: the client has ``batch`` and ``get_version()["scripting"] >= 3``. ``snapshot``
    is two batches (the second needs the clip ids of the first; the clips of each track are read
    in the first through ``{"$ref"}`` into the track list). An apply sends its changes as one
    labelled batch at ``commit``: one undo step, undone by Kdenlive when a call or its
    ``expect`` fails. A new clip's id is a reference to its insert. An operation that needs a
    value only Kdenlive knows (the sound part of a clip inserted in the same apply) sends what
    is queued first, inside an explicit undo group (``begin_undo_group``), so the apply is still
    one undo step.
  * ``"single"``: one client call at a time, for a client without ``batch``. The same calls,
    the same ``expect`` checked here with the same rules, the same problem texts.
  Between calls no state is read back: decisions come from a model of the timeline built by
  ``snapshot`` and updated by each operation, and every change is checked by an ``expect``
  (on its reply, or on a read right after it).
- Identity. The planner needs each clip's spec id, ``managed`` flag, ``animate`` list,
  compiled ``animation``, ``speed``, spec ``source``, ``in`` and component note (``from``) to
  survive in the project. They are kept as one JSON note per timeline clip:
  * ``identity == "clip notes"``: the client has ``get_clip_note`` / ``set_clip_note``.
  * ``identity == "sidecar"``: otherwise, a file ``<project>.agent.json`` next to the
    project (or ``sidecar_path``). Entries are keyed by Kdenlive clip id, track, start and
    source, and re-matched on every ``snapshot``: by id and source first, then by track,
    start and source, then by source alone when only one unmatched clip has it. Entries
    that match nothing are listed in ``identity_report()["lost"]`` (a clip deleted by hand).
  Notes are written once per clip at ``commit`` (in the same batch), not after every operation.
- Clips without a note were made by hand: ``managed: False``, id ``kdenlive:<clip id>``.
- Managed markers (guides) are listed in the same store (``"markers"``). In clip-notes
  mode they go to the project property ``kdenlive_agent_markers``.
- Tracks: a spec track id is the track's own name (``get_track_name``), or its tag (``V1``,
  ``A2``) when the name is empty. ``kind`` is ``audio`` when the track info says ``audio``.
  ``snapshot`` lists the video tracks by ``position`` (bottom first), then the audio tracks.
  ``add_track`` adds on top (source: ``scriptAddTrack``) and ignores the index.
- Bin: a timeline clip with the same file (case and slash direction ignored) gives the bin
  id; otherwise ``import_media``, which returns the existing bin id for a file already in the
  bin. ``expect_sources(paths)`` (called by ``apply_edit`` before its ``snapshot``, not in a
  dry run) imports the spec's files with the first read, so new media cost no extra round trip.
  An imported id is checked against ``get_all_clip_ids``. Imports make undo steps in Kdenlive
  (live 2026-12-07: 6 files, 5 steps), so with ``begin_undo_group`` the same read opens the apply's
  undo group before ``import_media`` (``expect_sources(paths, label)``), ``begin`` keeps it open and
  ``commit`` closes it: one Ctrl+Z takes back the apply and its imports. An apply that stops
  before ``begin`` (a problem, nothing to change) closes it at once (``close_import_group``), so
  the imports are one undo step of their own. A client without the group call: the undo index is
  read before the imports (``get_undo_state``) and the apply counts their steps
  (``last_undo_steps``, ``last_import_steps``, the summary); ``undo_last_apply`` takes them back.
- Insert: ``insert_clip(bin, track, start, in_point=, out_point=)`` puts the clip in with its
  source window in one step (live 2026-12-07: a clip whose in point came from a slip falls back
  to in 0 when Kdenlive inserts it again for a mix, a move or a speed change). When the model
  says the place is taken (on the track, or for a clip with sound on any audio track) the clip
  goes in past the end of everything and is moved. A client without the zone insert gets the old
  way: insert, ``resize_clip``, ``slip_clip``, ``move_clip``. On an audio track or with
  ``streams="audio"`` the bin id gets the ``A`` prefix, ``streams="video"`` the ``V`` prefix.
  A video clip with sound on a video track also creates a grouped sound part on the mirror
  audio track; ``get_group_info`` finds it (``backend.partners``). Partners are not spec
  clips: ``snapshot`` hides them as ``<clip>.audio`` with ``partner_of``. Deleting a clip
  deletes its group (Kdenlive's ``requestItemDeletion`` of a grouped item; GUESS for the fork).
- Trim: ``slip_clip`` changes the in point at the same place and ``resize_clip`` from the
  right the duration; the shrinking step runs first; each is read back (``expect``). Kdenlive
  before fork 1ba160fad1 dropped a slipped in point when it inserted the clip again for a move, a
  speed change or a mix; ``move_clip`` reads the in point back, so such a build fails the apply
  (rolled back) instead of passing silently. A clip is never deleted and inserted again to change
  its in point: that would take effects a person added by hand with it.
- Parameters: Kdenlive keys every animatable parameter of an effect when one is keyed, and keeps
  6 significant digits in keys; ``animate.same_param`` compares values that way.
- Speed: ``set_clip_speed`` takes percent. Kdenlive's in point counts sped-up frames (live
  26.12: in 10 reads 20 after 50 %); the spec's ``in`` is a source frame. The model predicts
  the new duration as ``round(duration * old / new)`` (GUESS) and resizes back to the old one
  when it differs (the planner's contract: ``set_speed`` keeps the timeline duration); an
  ``expect`` on the duration catches a wrong prediction.
- Animation: the transform effect is ``qtblend`` with ``rect`` / ``rotation``. Whether a clip
  has it comes from ``get_clip_effect_ids`` (ids), else from the display names of
  ``get_clip_effects`` (``TRANSFORM_EFFECT_NAMES``) or a non-empty ``rect``.
- Markers: guide category from colour: Purple 0, Blue 1, Green 2, Yellow 3, Orange 4, Red 5.
- Transactions in ``"single"``: with ``begin_undo_group(label)`` / ``end_undo_group()`` an
  apply is one undo step (``undo_grouped``). Without them ``begin`` notes the undo index
  (``undo_status``) and ``rollback`` / ``undo_last_apply`` undo the steps made since then.
- Errors: a call that fails (returns False, -1, "false" or "-1", raises, or fails its
  ``expect``) raises ``BackendError`` naming the client method and the spec clip id; in a
  batch the error carries ``operation``, the index of the planner operation that queued the
  call (``start_operation``). ``apply_edit`` then rolls back and returns it as a problem; a
  rollback Kdenlive refused is "PARTLY CHANGED".
"""

from __future__ import annotations

import copy
import inspect
import json
import os
from pathlib import Path
from typing import Any, Callable

from . import kdenlive_calls as K
from .animate import is_keyframed, same_param, shift_keyframes
from .colour import colour_key, colour_png, is_colour, kdenlive_colour
from .effects import SHADER
from .backend import BackendError
from .mixes import WIPE_OPTIONS, luma_file, mix_options, split
from .remap import compile_remap, remap_state, speed_tracks
from .sound import SOUND_FIELDS, level as sound_level, motion_tracks, sound_state, volume_tracks
from .spec import DEFAULT_FRAME_SIZE, SPEC_VERSION, sort_canonical

TRANSFORM_EFFECT = "qtblend"
# get_clip_effects returns display names, not ids (live test 2026-12-07: "Transform" for qtblend)
TRANSFORM_EFFECT_NAMES = ("qtblend", "Transform")
MARKER_CATEGORY = {"Purple": 0, "Blue": 1, "Green": 2, "Yellow": 3, "Orange": 4, "Red": 5}
CATEGORY_COLOR = {v: k for k, v in MARKER_CATEGORY.items()}
MARKER_PROPERTY = "kdenlive_agent_markers"
TRACK_MARGIN = 16  # tracks read through references in the first snapshot batch
NOTE_KEYS = ("id", "source", "speed", "animate", "animation", "from", "partners")


def _source_in(clip: dict, speed, asked=None) -> int:
    """Kdenlive counts a clip's in point in sped-up frames (live 26.12: in 10 reads 20 after 50 %);
    the spec's ``in`` is a frame of the source file. ``asked`` is the source in point the adapter
    last set (clip note); it is given back while Kdenlive still holds the value it maps to, because
    rounding does not always return the same number (speed 1.5: 11 -> 7 -> 10)."""
    speed = float(speed or 1.0)
    kd = int(clip.get("in", 0))
    if asked is not None and round(int(asked) / speed) == kd:
        return int(asked)
    return round(kd * speed)


def same_file(a: str, b: str) -> bool:
    """True when two paths name the same file (case and slash direction ignored), or two sources the
    same colour (``color:#rrggbb``, MLT's ``0xrrggbbaa``, the PNG of ``colour.colour_png``)."""
    ka, kb = colour_key(a), colour_key(b)
    if ka or kb:
        return ka == kb
    norm = lambda p: os.path.normcase(os.path.normpath(str(p).replace("\\", "/")))  # noqa: E731
    return bool(a) and bool(b) and norm(a) == norm(b)


def source_has_audio(source: str) -> bool:
    """True when ffprobe finds an audio stream in ``source``; False for titles and missing files."""
    path = Path(str(source))
    if path.suffix.lower() in (".kdenlivetitle", ".png", ".jpg", ".jpeg", ".svg", ".json", ".rawr") or not path.is_file():
        return False
    import subprocess

    from ..audio_analysis.decode import tool
    proc = subprocess.run([tool("ffprobe"), "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                           "-of", "csv=p=0", str(path)], capture_output=True, timeout=60)
    return bool(proc.stdout.strip())


def source_frames(source: str, fps: float) -> int | None:
    """Length of a video or sound file in frames at ``fps`` (``sources.source_length``: ffprobe, cached);
    None for stills, titles, missing files."""
    from ..sources import source_length
    return source_length(source, fps)


def _as_bool(v: Any) -> bool:
    return v.lower() == "true" if isinstance(v, str) else bool(v)


def _int(v: Any, default: int = 0) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return default


class Ref:
    """The value of call ``g`` of the open transaction (a new clip id) before Kdenlive answered."""

    __slots__ = ("g",)

    def __init__(self, g: int):
        self.g = g

    def __repr__(self) -> str:
        return f"<result of call {self.g}>"


def _undo_refused(message: str, fix: str) -> BackendError:
    """``undo_last_apply`` refuses: the error carries ``problem`` (code ``undo_refused``) with the fix line."""
    from .spec import Problem
    err = BackendError(f"{message}. {fix}")
    err.problem = Problem("undo_refused", "undo_last_apply", message, fix)  # type: ignore[attr-defined]
    return err


def _refused(value: Any) -> bool:
    return value is False or (isinstance(value, int) and not isinstance(value, bool) and value < 0) or (
        isinstance(value, str) and value.strip().lower() in ("false", "-1"))


def dismiss_dialogs() -> list[dict]:
    """Answer Kdenlive's known modal dialogs (File Recovery, Project Already Opened) with their safe
    button: an open modal dialog blocks every call. Returns the dialogs found; [] without kdenlive_api."""
    try:
        from kdenlive_api.dialogs import dismiss_known
    except ImportError:
        return []
    try:
        return list(dismiss_known() or [])
    except Exception:  # noqa: BLE001 - no window access (not Windows, no session): the calls report it
        return []


def save(client: Any, fallback_path: str | Path | None = None) -> str:
    """Save the open project and return its path. ``save_project`` returns False for an untitled
    project (Kdenlive would open the Save As dialog, which blocks); then ``save_project_as(fallback_path)``.
    Raises BackendError when neither works."""
    if client.save_project():
        return str(client.get_project_path() or "")
    if fallback_path and callable(getattr(client, "save_project_as", None)):
        Path(fallback_path).parent.mkdir(parents=True, exist_ok=True)
        if client.save_project_as(str(fallback_path)):
            return str(fallback_path)
    raise BackendError("the project was not saved: it is untitled" + (" and save_project_as failed"
                       if fallback_path else "") + "; save it in Kdenlive or pass a file path")


class KdenliveBackend:
    """``TimelineBackend`` for a running Kdenlive. See the module docstring."""

    @classmethod
    def connect(cls, client: Any, dismiss: Callable[[], list] | None = None, **kwargs) -> "KdenliveBackend":
        """The backend for a client that has just connected: answers known dialogs first (``dismissed``).
        ``dismiss`` defaults to ``dismiss_dialogs``, looked up at call time so tests can replace it."""
        dismissed = (dismiss or dismiss_dialogs)()
        backend = cls(client, **kwargs)
        backend.dismissed = dismissed
        return backend

    def __init__(self, client: Any, sidecar_path: str | Path | None = None, has_audio=None,
                 lumas_dir: str | Path | None = None, transport: str | None = None):
        self.client = client
        self.dismissed: list[dict] = []
        self._lumas_dir = Path(lumas_dir) if lumas_dir else None
        self._has_audio = has_audio
        self._audio_cache: dict[str, bool] = {}
        has_notes = callable(getattr(client, "get_clip_note", None)) and callable(getattr(client, "set_clip_note", None))
        self.identity = "clip notes" if has_notes else "sidecar"
        self._sidecar_path = Path(sidecar_path) if sidecar_path else None
        self._kid: dict[str, Any] = {}          # spec clip id -> Kdenlive clip id (or Ref)
        self._notes: dict[Any, dict] = {}       # Kdenlive clip id -> note
        self._items: dict[Any, dict] = {}       # Kdenlive clip id -> model of the clip on the timeline
        self._track_ids: dict[str, int] = {}    # spec track id -> Kdenlive track id
        self._audio_tracks: set[int] = set()
        self._managed_markers: set[int] = set()
        self._guides: set[int] = set()
        self._report: dict = {"lost": [], "rematched": []}
        self._open: dict | None = None
        self._last_apply: dict | None = None
        self._fps: float | None = None
        self._frame_size: tuple[int, int] | None = None
        self._installed: dict[str, str] = {}    # library shader -> installed effect id ("" when it failed)
        self.install_errors: dict[str, str] = {}  # library shader -> why install_effect failed
        self._bins: dict[str, str] = {}         # source file -> bin id
        self._wanted_sources: list[str] = []
        self._pending: list[K.Call] = []
        self._results: dict[int, Any] = {}
        self._g = 0
        self._op: int | None = None
        self.calls: list[tuple[str, tuple]] = []  # changing client calls, in order
        self.partners: dict[str, list | None] = {}
        self.transport = transport or self._choose_transport()

    def _choose_transport(self) -> str:
        if self.client is None or not callable(getattr(self.client, "batch", None)):
            return "single"
        version = getattr(self.client, "get_version", None)
        try:
            scripting = int((version() or {}).get("scripting", 0)) if callable(version) else 0
        except Exception:  # noqa: BLE001 - an older program: one call at a time
            scripting = 0
        return "batch" if scripting >= 3 else "single"

    # -- identity store -----------------------------------------------------------

    def sidecar_path(self) -> Path:
        if self._sidecar_path is None:
            project = ""
            getter = getattr(self.client, "get_project_path", None)
            if callable(getter):
                project = getter() or ""
            if not project:
                raise BackendError("the project has no file path, so the sidecar file has no place; save the "
                                   "project first (save_project_as) or pass sidecar_path")
            self._sidecar_path = Path(str(project) + ".agent.json")
        return self._sidecar_path

    def _load_sidecar(self) -> dict:
        path = self.sidecar_path()
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return {"clips": [], "markers": []}

    def _write_sidecar(self) -> None:
        entries = []
        for kid, note in self._notes.items():
            item = self._items.get(kid)
            if item and not isinstance(kid, Ref):
                note = dict(note)
                partners = self.partners.get(note.get("id"))
                if partners:
                    note["partners"] = [p for p in partners if not isinstance(p, Ref)]
                entries.append({"kid": kid, "track": self._track_name(item["tid"]), "start": item["pos"],
                                "source": item.get("url", ""), "note": note})
        self.sidecar_path().write_text(json.dumps({"version": 1, "clips": entries,
                                                   "markers": sorted(self._managed_markers)}, indent=1) + "\n",
                                       encoding="utf-8")

    def identity_report(self) -> dict:
        """Which identity path is in use, and what the last snapshot could not match."""
        where = str(self._sidecar_path) if self.identity == "sidecar" and self._sidecar_path else ""
        return {"identity": self.identity, "sidecar": where, "transport": self.transport,
                **copy.deepcopy(self._report)}

    # -- the call plan --------------------------------------------------------------------

    def start_operation(self, index: int) -> None:
        """``apply_edit`` names the operation that the next calls belong to (batch error mapping)."""
        self._op = index

    def _val(self, x: Any) -> Any:
        if isinstance(x, Ref):
            return self._results.get(x.g, x)
        if isinstance(x, (list, tuple)):
            return type(x)(self._val(v) for v in x)
        return x

    def _where(self, clip: str | None) -> str:
        return f" for clip {clip!r}" if clip else ""

    def _returned(self, call: K.Call, value: Any) -> str:
        return f"{call.method}{self._val(call.args)} returned {value!r}{self._where(call.clip)}"

    def _failed(self, call: K.Call, why: str) -> str:
        return f"{call.method}{self._val(call.args)} failed{self._where(call.clip)}: {why}"

    def _expect_text(self, call: K.Call, value: Any, error: str) -> str:
        if call.message:
            return call.message(value)
        return f"{call.method}{self._val(call.args)} {error}{self._where(call.clip)}"

    def _emit(self, method: str, *args: Any, clip: str | None = None, expect: dict | None = None,
              check: bool = True, undoable: bool = True, message: Callable[[Any], str] | None = None,
              on_value: Callable[[Any], None] | None = None) -> Any:
        """Add one call to the plan. In a batch transaction it waits for ``commit`` and a ``Ref``
        stands for its value; otherwise it runs now and its value is returned."""
        if not callable(getattr(self.client, method, None)):
            raise BackendError(f"the Kdenlive client has no method {method}")
        call = K.Call(method, tuple(args), expect, clip, message, undoable, self._op)
        call.check, call.g = check, self._g  # type: ignore[attr-defined]
        self._g += 1
        if on_value:
            call.on_value.append(on_value)
        if undoable and self._open is not None:
            self.calls.append((method, tuple(args)))
        if self.transport == "batch" and self._open is not None:
            self._pending.append(call)
            return Ref(call.g)
        return self._run_one(call)

    def _done(self, call: K.Call, value: Any) -> None:
        self._results[call.g] = value  # type: ignore[attr-defined]
        if call.undoable and self._open is not None:
            self._open["steps"] += 1
        for fn in call.on_value:
            fn(value)

    def _run_one(self, call: K.Call) -> Any:
        """The ``"single"`` executor: run one call now and check it as the batch would."""
        sig = K.SIGNATURES.get(K.SCRIPT[call.method][0], ()) if call.method in K.SCRIPT else ()
        args = []
        for n, a in enumerate(call.args):
            v = self._val(a)
            if isinstance(v, Ref):
                raise BackendError(f"internal: {call.method} needs the result of call {v.g}, which did not run")
            if a is not v and n < len(sig) and sig[n] == "int" and isinstance(v, str):
                v = _int(v, v)
            args.append(v)
        try:
            value = getattr(self.client, call.method)(*args)
        except Exception as exc:  # noqa: BLE001 - any client failure stops the apply
            raise BackendError(self._failed(call, str(exc))) from exc
        if getattr(call, "check", True) and _refused(value):
            raise BackendError(self._returned(call, value))
        error = K.expect_error(call.expect, value)
        if error:
            raise BackendError(self._expect_text(call, value, error))
        self._done(call, value)
        return value

    def _translate(self, a: Any, local: dict[int, int]) -> Any:
        if isinstance(a, Ref):
            if a.g in local:
                return K.ref(local[a.g])
            if a.g in self._results:
                return self._results[a.g]
            raise BackendError(f"internal: a call needs the result of call {a.g}, which did not run")
        if isinstance(a, (list, tuple)):
            return [self._translate(x, local) for x in a]
        if isinstance(a, dict):
            return {k: self._translate(v, local) for k, v in a.items()}
        return a

    def _entry(self, call: K.Call, local: dict[int, int]) -> dict:
        name, args = K.script_call(call.method, [self._translate(a, local) for a in call.args])
        expect = dict(call.expect or {})
        if getattr(call, "check", True):
            assert "key" not in expect and "index" not in expect, call.method
            expect["not"] = list(K.REFUSED) + list(expect.get("not", []))
        entry = {"method": name, "args": args}
        if expect:
            entry["expect"] = expect
        return entry

    def _flush(self, final: bool) -> None:
        """The ``"batch"`` executor: send the queued calls of the open transaction as one batch."""
        calls, self._pending = self._pending, []
        o = self._open
        undoable = any(c.undoable for c in calls)
        has_group = callable(getattr(self.client, "begin_undo_group", None))
        # An explicit group (begin ... end in the batch) when the undo index can be read around it
        # (get_undo_state after the group is closed: the measured step count), or when the apply needs
        # more than one batch. No group at all for calls that change nothing undoable: opening one
        # drops the person's redo history even when it stays empty (live, contract 4).
        explicit = o["explicit"] or (undoable and has_group and (self._measured() or not final))
        entries: list[dict] = []
        owners: list[Any] = []
        if explicit and not o["explicit"]:
            if self._measured():
                entries.append({"method": "scriptGetUndoIndex", "args": []})
                owners.append("before")
            entries.append({"method": "scriptBeginUndoGroup", "args": [o["label"]]})
            owners.append(None)
        local = {c.g: len(entries) + i for i, c in enumerate(calls)}  # type: ignore[attr-defined]
        for c in calls:
            entries.append(self._entry(c, local))
            owners.append(c)
        if final and explicit:
            entries.append({"method": "scriptEndUndoGroup", "args": []})
            owners.append(None)
            if self._measured():
                entries.append({"method": "scriptGetUndoIndex", "args": []})
                owners.append("after")
        if not entries:
            return
        label = None if explicit or not undoable else o["label"]
        if explicit:
            o["explicit"] = True
        try:
            reply = self.client.batch(entries, label=label, stop_on_error=True)
        except Exception as exc:  # noqa: BLE001 - the transport itself failed: what ran is unknown
            o["unknown"] = str(exc)
            err = BackendError(f"the batch of {len(calls)} call(s) failed before Kdenlive answered: {exc}")
            err.operation = calls[0].op if calls else None  # type: ignore[attr-defined]
            raise err from exc
        changed = False  # an undoable call ran: the labelled batch is one undo step
        for i, res in enumerate(reply):
            call = owners[i]
            if res.get("ok"):
                if call in ("before", "after"):
                    o[call] = _int((res.get("value") or {}).get("index"), -1)
                elif call is not None:
                    self._done(call, res.get("value"))
                    changed = changed or call.undoable
                elif entries[i]["method"] == "scriptEndUndoGroup":
                    o["explicit_closed"] = True
                continue
            error = str(res.get("error", "failed"))
            if call is None or isinstance(call, str):
                raise BackendError(f"{entries[i]['method']} failed in the batch: {error}")
            value = res.get("value", K.MISSING)
            if error.startswith("expect failed") and value is not K.MISSING:
                if getattr(call, "check", True) and _refused(value):
                    text = self._returned(call, value)
                else:
                    text = self._expect_text(call, value, K.expect_error(call.expect, value) or error)
            else:
                text = self._failed(call, error[len("exception: "):] if error.startswith("exception: ") else error)
            if label:  # Kdenlive undoes the group it pushed; rolled_back is false when it pushed nothing
                o["labelled_failed"] = True
            err = BackendError(text)
            err.operation = call.op  # type: ignore[attr-defined]
            raise err
        if label and changed:
            o["batches"] += 1
        self._rekey()

    def _barrier(self) -> None:
        """Send what is queued now: the next operation needs a value only Kdenlive knows."""
        if self.transport == "batch" and self._open is not None and self._pending:
            self._flush(final=False)

    def _rekey(self) -> None:
        """Replace answered ``Ref`` ids by Kdenlive's clip ids everywhere."""
        fix = lambda k: self._results.get(k.g, k) if isinstance(k, Ref) else k  # noqa: E731
        self._kid = {c: fix(k) for c, k in self._kid.items()}
        self._track_ids = {n: fix(t) for n, t in self._track_ids.items()}
        self._audio_tracks = {fix(t) for t in self._audio_tracks}
        for item in self._items.values():
            item["tid"] = fix(item["tid"])
        self._notes = {fix(k): n for k, n in self._notes.items()}
        self._items = {fix(k): v for k, v in self._items.items()}
        if self._open is not None:
            self._open["dirty"] = {fix(k) for k in self._open["dirty"]}
        self.partners = {c: ([fix(p) for p in ps] if ps is not None else None) for c, ps in self.partners.items()}

    def _read_set(self, calls: list[tuple[str, list]]) -> list[Any]:
        """Reads that may refer to earlier reads of the same set (``K.ref``); a failed read is None.
        One batch, or one call at a time with the same reference rules."""
        if not calls:
            return []
        if self.transport == "batch":
            entries = []
            for method, args in calls:
                name, shaped = K.script_call(method, args)
                entries.append({"method": name, "args": shaped})
            try:
                reply = self.client.batch(entries, stop_on_error=False)
            except Exception as exc:  # noqa: BLE001
                raise BackendError(f"reading the timeline failed: {exc}") from exc
            out = [r.get("value") if r.get("ok") else None for r in reply]
            return out + [None] * (len(calls) - len(out))
        results: list[dict] = []
        for n, (method, args) in enumerate(calls):
            res: dict = {"method": method}
            fn = getattr(self.client, method, None)
            try:
                sig = K.SIGNATURES.get(K.SCRIPT[method][0], ())
                real = [K.convert(K.resolve(a, results, n), sig[i], True) if K.is_ref(a) and i < len(sig)
                        else K.resolve(a, results, n) for i, a in enumerate(args)]
                if not callable(fn):
                    raise LookupError("no such method")
                res.update(ok=True, value=fn(*real))
            except Exception as exc:  # noqa: BLE001 - a failed read is None
                res.update(ok=False, error=str(exc))
            results.append(res)
        return [r.get("value") if r.get("ok") else None for r in results]

    # -- small helpers ----------------------------------------------------------------------

    def _track_name(self, tid: int) -> str:
        for name, t in self._track_ids.items():
            if t == tid:
                return name
        return f"track{tid}"

    def _fps_now(self) -> float:
        if self._fps is None:
            self._fps = float(self.client.get_project_fps())
        return self._fps

    def has_audio(self, source: str) -> bool:
        """True when the source file has an audio stream (ffprobe), or as ``has_audio=`` says."""
        if self._has_audio is not None:
            return bool(self._has_audio(source))
        if source not in self._audio_cache:
            self._audio_cache[source] = source_has_audio(source)
        return self._audio_cache[source]

    def source_length(self, source: str) -> int | None:
        """Frames of a video or sound file (ffprobe); None for stills, titles and unreadable files."""
        return source_frames(source, self._fps_now())

    def expect_sources(self, sources: list[str], label: str | None = None) -> None:
        """Files the next apply may insert: the next ``snapshot`` imports the ones not in the bin, inside
        the undo group of the apply ``label`` when the client has one."""
        self._wanted_sources = [str(s) for s in sources if s and not str(s).startswith(("color:", "kdenlive:"))]
        self._import_label = label

    _import_label: str | None = None
    _held_group: dict | None = None  # the apply's undo group, opened before the imports and still open

    def close_import_group(self) -> None:
        """Close the undo group that ``snapshot`` opened for the imports when no ``begin`` took it over."""
        held, self._held_group = self._held_group, None
        if held is not None:
            try:
                self.client.end_undo_group()
            except Exception:  # noqa: BLE001 - nothing to roll back: the imports stay as their own step
                pass

    # -- reading -----------------------------------------------------------------------

    def snapshot(self) -> dict:
        c = self.client
        has = lambda m: callable(getattr(c, m, None))  # noqa: E731
        first: list[tuple[str, list]] = [("get_project_fps", []), ("get_project_resolution_width", []),
                                         ("get_project_resolution_height", []), ("get_all_tracks_info", []),
                                         ("get_guides", [])]
        marker_at = path_at = import_at = None
        if self.identity == "clip notes":
            marker_at = len(first)
            first.append(("get_project_property", [MARKER_PROPERTY]))
        elif self._sidecar_path is None and has("get_project_path"):
            path_at = len(first)
            first.append(("get_project_path", []))
        wanted, self._wanted_sources = self._wanted_sources, []
        self._import_index = None
        self.close_import_group()  # a group left open by an earlier read that no apply took over
        label, self._import_label = self._import_label, None
        margin = max(TRACK_MARGIN, len(self._track_ids) + 4)
        track_at = len(first)
        per_track = 2 if has("get_track_name") else 1
        for k in range(margin):
            first.append(("get_clips_on_track", [K.ref(3, key="id", item=k)]))
            if per_track == 2:
                first.append(("get_track_name", [K.ref(3, key="id", item=k)]))
        got = self._read_set(first)
        self._fps = float(got[0] or 0) or self._fps_now()
        size = [_int(got[1]) or DEFAULT_FRAME_SIZE[0], _int(got[2]) or DEFAULT_FRAME_SIZE[1]]
        self._frame_size = tuple(size)
        infos = [dict(t) for t in (got[3] or [])]
        on_track = {int(t["id"]): (got[track_at + per_track * k] or [], got[track_at + per_track * k + 1]
                                   if per_track == 2 else "") for k, t in enumerate(infos[:margin])}
        if len(infos) > margin:  # more tracks than the first batch read: one more read
            rest = infos[margin:]
            calls = [(m, [int(t["id"])]) for t in rest for m in (("get_clips_on_track", "get_track_name")
                                                                 if per_track == 2 else ("get_clips_on_track",))]
            more = self._read_set(calls)
            for k, t in enumerate(rest):
                on_track[int(t["id"])] = (more[per_track * k] or [], more[per_track * k + 1] if per_track == 2 else "")
        if path_at is not None and got[path_at]:
            self._sidecar_path = Path(str(got[path_at]) + ".agent.json")
        tracks = self._tracks(infos, on_track)
        timeline = []
        for name, tid in self._track_ids.items():
            for clip in on_track.get(tid, ([], ""))[0]:
                clip = dict(clip)
                clip["_track"] = name
                clip["_tid"] = tid
                timeline.append(clip)
        # second batch: the imports of files not on the timeline yet (in the apply's undo group, E24),
        # then per clip what needs its id
        second: list[tuple[str, list]] = []
        known = list(self._bins) + [str(c.get("url")) for c in timeline if c.get("url")]
        imports = [s for s in wanted if not any(same_file(s, k) for k in known)]
        undo_at = group_at = import_at = None
        if imports and has("import_media"):
            if has("get_undo_state"):  # the index before the imports: the apply counts their undo steps
                undo_at = len(second)
                second.append(("get_undo_state", []))
            if label is not None and undo_at is not None and self._measured() and has("end_undo_group"):
                group_at = len(second)  # the apply's own group, opened before the imports
                second.append(("begin_undo_group", [label]))
            import_at = len(second)
            second += [("import_media", [imports]), ("get_all_clip_ids", [])]
        slots: dict[int, dict[str, int]] = {}
        for clip in timeline:
            kid = _int(clip["id"])
            s = slots[kid] = {}
            if self.identity == "clip notes":
                s["note"] = len(second)
                second.append(("get_clip_note", [kid]))
            if has("get_clip_effect_ids"):
                s["fx"] = len(second)
                second.append(("get_clip_effect_ids", [kid]))
            elif has("get_clip_effects"):
                s["names"] = len(second)
                second.append(("get_clip_effects", [kid]))
                s["rect"] = len(second)
                second.append(("get_effect_param", [kid, TRANSFORM_EFFECT, "rect"]))
            if has("get_mix_params"):
                s["mix"] = len(second)
                second.append(("get_mix_params", [kid]))
            if has("get_group_info"):
                s["group"] = len(second)
                second.append(("get_group_info", [kid]))
        more = self._read_set(second)
        part = lambda kid, key: more[slots[kid][key]] if key in slots[kid] else None  # noqa: E731
        if undo_at is not None and isinstance(more[undo_at], dict):
            index = _int(more[undo_at].get("index"), -1)
            self._import_index = index if index >= 0 else None
        if group_at is not None and more[group_at] is not False:
            self._held_group = {"label": label, "before": self._import_index}
        if import_at is not None:
            ids, in_bin = more[import_at] or [], {str(b) for b in more[import_at + 1] or []}
            for source, bid in zip(imports, ids):
                if str(bid) in in_bin:
                    self._bins[source] = str(bid)
        self._items, self._bins = {}, dict(self._bins)
        for clip in timeline:
            kid = _int(clip["id"])
            if part(kid, "fx") is not None:
                fx = [str(e).strip() for e in part(kid, "fx") or []]
            else:
                names = [e.strip() for e in str(part(kid, "names") or "").split(",") if e.strip()]
                fx = names + ([TRANSFORM_EFFECT] if names and not any(n in TRANSFORM_EFFECT_NAMES for n in names)
                              and str(part(kid, "rect") or "").strip() else [])
            group = part(kid, "group") or {}
            members = [_int(m.get("id")) for m in group.get("members", []) or []] if _as_bool(
                group.get("isInGroup", False)) else []
            self._items[kid] = {"tid": clip["_tid"], "pos": _int(clip.get("position")),
                                "dur": _int(clip.get("duration")), "in": _int(clip.get("in")),
                                "bin": str(clip.get("binId", "")), "url": str(clip.get("url", "")), "fx": fx,
                                "mix": _int((part(kid, "mix") or {}).get("duration", 0)),
                                "group": [m for m in members if m != kid]}
            if clip.get("binId") not in (None, "") and clip.get("url"):
                self._bins.setdefault(str(clip["url"]), str(clip["binId"]))
        notes_text = {kid: part(kid, "note") for kid in slots if "note" in slots[kid]}
        self._notes, self._report = self._read_notes(timeline, notes_text), {"lost": [], "rematched": []}
        if self._copied_notes:
            self._report["copied"] = self._copied_notes
        if self.identity == "sidecar":
            self._notes = self._match_sidecar(timeline)
        for kid, note in self._notes.items():  # the sound part: the group, else the note (older stores)
            own = self._items.get(kid, {})
            group = [g for g in own.get("group") or [] if g in self._items and self._items[g]["tid"] in self._audio_tracks
                     and self._items[g]["pos"] == own["pos"] and same_file(self._items[g]["url"], own["url"])]
            note["partners"] = group or [p for p in note.get("partners", []) if p in self._items]
            own["group"] = list(note["partners"])
        hidden = {p: n["id"] for n in self._notes.values() for p in n.get("partners", [])}
        self._kid, self.partners = {}, {}
        clips = []
        for clip in timeline:
            kid = _int(clip["id"])
            url = str(clip.get("url", ""))
            if kid in hidden:  # sound part grouped with a managed clip
                owner = self._notes.get(self._kid_by_note(hidden[kid]), {})
                clips.append({"id": hidden[kid] + ".audio", "source": owner.get("source", url), "track": clip["_track"],
                              "start": _int(clip["position"]), "duration": _int(clip["duration"]),
                              "in": _source_in(clip, owner.get("speed", 1.0), owner.get("in")),
                              "speed": float(owner.get("speed", 1.0)), "animate": [], "animation": None,
                              "managed": True, "partner_of": hidden[kid]})
                continue
            note = self._notes.get(kid)
            if note:
                self._kid[note["id"]] = kid
                self.partners[note["id"]] = list(note.get("partners", []))
                # a colour clip whose url Kdenlive leaves empty keeps the note's source (LIVE_TEST row 65)
                source = note.get("source") if same_file(note.get("source", ""), url) or (
                    not url and is_colour(note.get("source"))) else url
                clips.append({"id": note["id"], "source": source, "track": clip["_track"],
                              "start": _int(clip["position"]), "duration": _int(clip["duration"]),
                              "in": _source_in(clip, note.get("speed", 1.0), note.get("in")),
                              "speed": float(note.get("speed", 1.0)), "animate": copy.deepcopy(note.get("animate", [])),
                              "animation": copy.deepcopy(note.get("animation")), "managed": True,
                              **({"streams": note["streams"]} if note.get("streams", "both") != "both" else {}),
                              **({"from": copy.deepcopy(note["from"])} if note.get("from") else {})})
                clips[-1].update({k: note[k] for k in SOUND_FIELDS if k in note})
                clips[-1].update({k: copy.deepcopy(note[k]) for k in ("remap", "pitch") if k in note})
                if remap_state(note):  # the chain starts at source frame 0; in is where the lane starts
                    clips[-1]["in"] = int(note.get("in", 0))
                fx = self._snapshot_effects(kid, note)
                if fx:
                    clips[-1]["effects"] = fx
            else:
                clips.append({"id": f"kdenlive:{kid}", "source": url, "track": clip["_track"],
                              "start": _int(clip["position"]), "duration": _int(clip["duration"]),
                              "in": _int(clip.get("in", 0)), "speed": 1.0, "animate": [], "animation": None,
                              "managed": False})
        if self.identity == "clip notes":
            try:
                self._managed_markers = {int(f) for f in json.loads(got[marker_at] or "[]")}
            except (ValueError, TypeError):
                self._managed_markers = set()
        else:
            self._managed_markers = {int(f) for f in self._load_sidecar().get("markers", [])}
        markers = []
        self._guides = set()
        for g in got[4] or []:
            frame = _int(g.get("frame", 0))
            self._guides.add(frame)
            markers.append({"at": frame, "label": str(g.get("comment", "")),
                            "color": CATEGORY_COLOR.get(_int(g.get("category", 0)), "Purple"),
                            "managed": frame in self._managed_markers})
        self._read_mixes(clips)
        return sort_canonical({"version": SPEC_VERSION, "fps": self._fps, "frame_size": size, "tracks": tracks,
                               "clips": clips, "markers": markers})

    def _tracks(self, infos: list[dict], on_track: dict) -> list[dict]:
        infos = sorted(infos, key=lambda t: (_as_bool(t.get("audio")), _int(t.get("position")), _int(t.get("id"))))
        self._track_ids, self._audio_tracks = {}, set()
        out = []
        for t in infos:
            tid = _int(t["id"])
            own = on_track.get(tid, ([], ""))[1]
            name = str(own or t.get("name") or f"track{tid}")
            self._track_ids[name] = tid
            kind = "audio" if _as_bool(t.get("audio")) else "video"
            if kind == "audio":
                self._audio_tracks.add(tid)
            out.append({"id": name, "kind": kind})
        return out

    # -- mixes ---------------------------------------------------------------------------
    # add_mix makes Kdenlive's centred same-track mix: a ``luma`` transition, a dissolve while
    # its ``resource`` is empty. A wipe is ``add_mix_of_type(a, b, d, "luma")`` and then
    # ``set_mix_param(b, "resource", <lumas>/<name>.pgm)``; a type change sets ``resource``
    # again. ``remove_mix`` takes only the mix away (Kdenlive 26.12 fork, live 2026-12-07; an
    # older program deleted the clip, so the backend checks the clip is still there).
    # Kdenlive then reports the later clip starting earlier and the earlier clip ending later;
    # describe gives back the cut, as in the edit spec.

    def lumas_dir(self) -> Path:
        """Kdenlive's ``lumas/HD`` folder: ``lumas_dir=``, ``KDENLIVE_LUMAS_DIR``, or beside melt."""
        if self._lumas_dir:
            return self._lumas_dir
        env = os.environ.get("KDENLIVE_LUMAS_DIR")
        if env:
            return Path(env)
        import shutil
        for exe in (shutil.which("kdenlive"), shutil.which("melt"), "F:/CraftRoot/bin/melt.exe"):
            if exe:
                d = Path(exe).resolve().parent / "data" / "kdenlive" / "lumas" / "HD"
                if d.is_dir():
                    return d
        raise BackendError("Kdenlive's lumas folder was not found for a wipe mix; pass "
                           "KdenliveBackend(..., lumas_dir='<kdenlive>/data/kdenlive/lumas/HD') or set "
                           "KDENLIVE_LUMAS_DIR")

    def _mix_resource(self, type: str) -> str:
        if type == "dissolve":
            return ""
        path = luma_file(type, self.lumas_dir())
        if not path.exists():
            raise BackendError(f"wipe {type!r}: {path} does not exist; point lumas_dir at Kdenlive's lumas/HD folder")
        return path.as_posix()

    def _can_wipe(self) -> bool:
        return all(callable(getattr(self.client, m, None)) for m in ("add_mix_of_type", "set_mix_param"))

    @staticmethod
    def _uncut(clips: list[dict], b: dict, d: int) -> None:
        """Give back the cut of a ``d``-frame mix whose later clip is ``b``: Kdenlive reports ``b``
        starting ``before`` frames earlier and the clip before it ending ``after`` frames later."""
        before, after = split(d)
        cut_end = b["start"] + d  # where the earlier clip now ends
        a = next((c for c in clips if c["track"] == b["track"] and c is not b
                  and c["start"] + c["duration"] == cut_end), None)
        b["start"] += before
        b["in"] += round(before * b["speed"])
        b["duration"] -= before
        if a:
            a["duration"] -= after

    def _read_mixes(self, clips: list[dict]) -> None:
        by_id = {c["id"]: c for c in clips}
        for b in [c for c in clips if c["managed"] and not c.get("partner_of")]:
            kid = self._kid.get(b["id"])
            if kid is None:
                continue
            mix = (self._notes.get(kid) or {}).get("mix")
            d = self._items.get(kid, {}).get("mix", 0)
            if mix and d > 0:
                self._uncut(clips, b, d)
                b["mix"] = {"duration": d, "type": mix.get("type", "dissolve"), **mix_options(mix)}
            # the sound part has its own mix: Kdenlive's add_mix makes both, but a resize or a removal on
            # the clip changes only the clip's (fork's entry of 2026-12-07 10:55)
            part, sound = by_id.get(b["id"] + ".audio"), self._sound_of(b["id"])
            ds = self._items.get(sound, {}).get("mix", 0) if sound is not None else 0
            if part and ds > 0:
                self._uncut(clips, part, ds)

    def _sound_of(self, clip_id: str | None) -> Any:
        """The sound part of ``clip_id`` (the clip grouped with it on an audio track), or None."""
        if not clip_id:
            return None
        if self.partners.get(clip_id) is None and callable(getattr(self.client, "get_group_info", None)):
            self._barrier()  # the sound part of a clip inserted in this apply
        parts = self.partners.get(clip_id) or []
        return parts[0] if parts else None

    def _sound_mix(self, clip_id: str, previous_id: str | None, want: int) -> None:
        """Bring the mix of ``clip_id``'s sound part to ``want`` frames (0: no mix) and read it back.
        Kdenlive changes or removes only the mix of the clip it is given."""
        sb = self._sound_of(clip_id)
        if sb is None:
            return
        have = int(self._items.get(sb, {}).get("mix", 0))
        if have == want or (have == 0 and want > 0):  # no sound mix to change: add_mix makes it
            return
        sa = self._sound_of(previous_id)
        if want:
            self._emit("set_mix_duration", sb, int(want), clip=clip_id)
            self._mix_model(sb, sa, have, int(want))
            self._emit("get_mix_params", sb, check=False, undoable=False, clip=clip_id,
                       expect={"key": "duration", "equals": int(want)},
                       message=lambda v: (f"the mix of the sound part of clip {clip_id!r} did not change: wanted "
                                          f"{want} frames, the timeline has {_int((v or {}).get('duration'))} (is there "
                                          "source material beyond the cut?)"))
            return
        self._emit("remove_mix", sb, clip=clip_id)
        self._mix_model(sb, sa, have, 0)
        pos = self._items.get(sb, {}).get("pos", 0)
        self._emit("get_timeline_clip_info", sb, check=False, undoable=False, clip=clip_id,
                   expect={"key": "position", "equals": pos},
                   message=lambda v: (f"the mix of the sound part of clip {clip_id!r} was not removed: wanted the "
                                      f"sound part at {pos}, the timeline has it at {_int((v or {}).get('position'))}"))

    def _set_wipe_options(self, kid: Any, clip_id: str, options: dict, old: dict) -> None:
        """Kdenlive's luma mix parameters: softness 0 to 1 (the MLT value), invert 0 or 1."""
        for key in WIPE_OPTIONS:
            want, had = options.get(key), old.get(key)
            if bool(want) != bool(had) or (key == "softness" and want != had):
                value = f"{float(want or 0):g}" if key == "softness" else ("1" if want else "0")
                self._emit("set_mix_param", kid, key, value, clip=clip_id)

    def _mix_model(self, kid_b: Any, kid_a: Any, old: int, new: int) -> None:
        """Kdenlive's centred mix: the later clip starts ``before`` frames earlier, the earlier ends ``after`` later."""
        ob, oa = split(old) if old else (0, 0)
        nb, na = split(new) if new else (0, 0)
        b = self._items.get(kid_b)
        if b:
            b["pos"] -= nb - ob
            b["in"] -= nb - ob
            b["dur"] += nb - ob
            b["mix"] = new
        a = self._items.get(kid_a) if kid_a is not None else None
        if a:
            a["dur"] += na - oa

    def add_mix(self, clip_id: str, previous_id: str, duration: int, type: str,
                options: dict | None = None) -> None:
        self._require_open()
        if type != "dissolve" and not self._can_wipe():
            raise BackendError(f"mix type {type!r} for clip {clip_id!r}: this Kdenlive client has no "
                               "add_mix_of_type / set_mix_param, so it makes only dissolves; use 'dissolve' or "
                               "update the client")
        sb, sa = self._sound_of(clip_id), self._sound_of(previous_id)  # before the model moves the clips
        kid_b, kid_a = self._kid_of(clip_id), self._kid_of(previous_id)
        if type == "dissolve":
            self._emit("add_mix", kid_a, kid_b, int(duration), clip=clip_id)
        else:
            resource = self._mix_resource(type)
            self._emit("add_mix_of_type", kid_a, kid_b, int(duration), "luma", clip=clip_id)
            self._emit("set_mix_param", kid_b, "resource", resource, clip=clip_id)
            self._set_wipe_options(kid_b, clip_id, options or {}, {})
        if callable(getattr(self.client, "get_mix_params", None)):
            self._emit("get_mix_params", kid_b, check=False, undoable=False, clip=clip_id,
                       expect={"key": "duration", "equals": int(duration)},
                       message=lambda v: (f"add_mix for clip {clip_id!r} did not take effect: wanted a {duration}-frame "
                                          f"mix, the timeline has {_int((v or {}).get('duration'))} (is there source "
                                          "material beyond the cut?)"))
        self._mix_model(kid_b, kid_a, 0, int(duration))
        if sb is not None and sa is not None and callable(getattr(self.client, "get_mix_params", None)):
            # Kdenlive mixes the sound parts too (measured for adjacent parts with source to spare): model
            # what it reports, not what it should have done
            def sound(v: Any, sb: Any = sb, sa: Any = sa) -> None:
                d, kb = _int((v or {}).get("duration")), self._val(sb)
                if d > 0 and not self._items.get(kb, {}).get("mix"):
                    self._mix_model(kb, self._val(sa), 0, d)
            self._emit("get_mix_params", sb, check=False, undoable=False, clip=clip_id, on_value=sound)
        note = self._note(clip_id)
        note["mix"] = {"duration": int(duration), "type": type, **(options or {})}
        self._set_note(clip_id, kid_b, note)
        self._resend_keyframes(previous_id)
        self._resend_keyframes(clip_id)

    def set_mix(self, clip_id: str, duration: int, type: str, options: dict | None = None) -> None:
        self._require_open()
        note = self._note(clip_id)
        old = note.get("mix") or {}
        kid = self._kid_of(clip_id)
        if type != old.get("type", "dissolve"):
            if not self._can_wipe():
                raise BackendError(f"mix type of clip {clip_id!r}: this Kdenlive client has no set_mix_param, so it "
                                   "cannot change a mix's type")
            self._emit("set_mix_param", kid, "resource", self._mix_resource(type), clip=clip_id)
        if mix_options(options or {}) != mix_options(old):
            if not self._can_wipe():
                raise BackendError(f"wipe options of clip {clip_id!r}: this Kdenlive client has no set_mix_param")
            self._set_wipe_options(kid, clip_id, options or {}, old)
        resized = int(duration) != int(old.get("duration", duration))
        before = self._previous_of(kid) if resized else None
        if resized:
            self._emit("set_mix_duration", kid, int(duration), clip=clip_id)
            if callable(getattr(self.client, "get_mix_params", None)):  # True alone proves nothing (fork, 10:55)
                self._emit("get_mix_params", kid, check=False, undoable=False, clip=clip_id,
                           expect={"key": "duration", "equals": int(duration)},
                           message=lambda v: (f"set_mix for clip {clip_id!r} did not take effect: wanted a {duration}-"
                                              f"frame mix, the timeline has {_int((v or {}).get('duration'))} (is "
                                              "there source material beyond the cut?)"))
            self._mix_model(kid, self._kid.get(before) if before else None, int(old.get("duration", 0)), int(duration))
            self._sound_mix(clip_id, before, int(duration))
        note["mix"] = {"duration": int(duration), "type": type, **(options or {})}
        self._set_note(clip_id, kid, note)
        if resized:
            if before:
                self._resend_keyframes(before)
            self._resend_keyframes(clip_id)

    def remove_mix(self, clip_id: str) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        note = self._note(clip_id)
        item = self._items.get(kid, {})
        live = item.get("mix", 0) if callable(getattr(self.client, "get_mix_params", None)) else 1
        before = self._previous_of(kid)
        self._sound_mix(clip_id, before, 0)  # Kdenlive's remove_mix on the clip leaves the sound mix
        if live <= 0:  # gone with the deleted clip before it
            note.pop("mix", None)
            self._set_note(clip_id, kid, note)
            return
        self._emit("remove_mix", kid, clip=clip_id)
        self._mix_model(kid, self._kid.get(before) if before else None, int(item.get("mix", 0)), 0)
        want = self._items.get(kid, {}).get("pos", 0)
        self._emit("get_timeline_clip_info", kid, check=False, undoable=False, clip=clip_id,
                   expect={"key": "position", "equals": want},
                   message=lambda v: (f"remove_mix deleted clip {clip_id!r} instead of its mix (a Kdenlive older than "
                                      "the 26.12 fork); delete the mix by hand in Kdenlive (select it, Delete), then "
                                      "apply again") if not v else
                   f"remove_mix for clip {clip_id!r} did not take effect: wanted the clip at {want}, the timeline has "
                   f"it at {_int(v.get('position'))}")
        note.pop("mix", None)
        self._set_note(clip_id, kid, note)
        if before:
            self._resend_keyframes(before)
        self._resend_keyframes(clip_id)

    # -- keyframe time base ---------------------------------------------------------------
    # Kdenlive puts no in point on a clip's filters, so MLT reads their keys as SOURCE frames
    # (``KeyframeModel`` does too; measured with melt). Spec keys count from the clip's start at
    # its cut, so every key is written at ``cut_in + frame``: the clip's in point (sped-up frames
    # after a speed change, live 26.12) plus the head a mix adds before the cut. The head and
    # tail a mix adds then show the first and last key's value held. Kdenlive itself moves the
    # key at the old in or out point when a mix or a trim resizes a clip that already has keys
    # (``resizeKeyframes``), which would stretch the ramp; so after every mix change, trim and
    # speed change the keys of the clips concerned are written again.

    def _cut_in(self, kid: Any) -> int:
        item = self._items.get(kid, {})
        cut = int(item.get("in", 0))
        if item.get("mix", 0) > 0:
            cut += split(item["mix"])[0]
        return cut

    def _previous_of(self, kid: Any) -> str | None:
        """The managed clip just before clip ``kid`` on its track (the earlier clip of its mix)."""
        item = self._items.get(kid)
        if not item:
            return None
        best = None
        for k, other in self._items.items():
            if k is not kid and k != kid and other["tid"] == item["tid"] and other["pos"] < item["pos"] and (
                    best is None or other["pos"] > best[0]):
                best = (other["pos"], k)
        return (self._notes.get(best[1]) or {}).get("id") if best else None

    def _sound_target(self, clip_id: str, kid: Any) -> Any:
        """The clip that carries the sound effects: the grouped sound part, else the clip."""
        if self.partners.get(clip_id) is None and callable(getattr(self.client, "get_group_info", None)):
            self._barrier()  # the sound part of a clip inserted in this apply: ask Kdenlive first
        return (self.partners.get(clip_id) or [self._kid_of(clip_id)])[0]

    def _resend_keyframes(self, clip_id: str) -> None:
        """Write the clip's keyed parameters again at the current cut (see above)."""
        kid = self._kid.get(clip_id)
        note = self._notes.get(kid) if kid is not None else None
        if not note:
            return
        anim = note.get("animation") or {}
        writes = [(kid, TRANSFORM_EFFECT, k, anim[k]) for k in ("rect", "rotation") if is_keyframed(anim.get(k))]
        for e in note.get("effects", []):
            mlt = e.get("mlt") or {}
            if not mlt:
                continue
            lid, props = self._present_properties(kid, mlt)
            writes += [(kid, lid, k, v) for k, v in props.items() if is_keyframed(v)]
        if note.get("envelope"):
            level_value, _ = sound_level(sound_state(note), self._fps_now())
            if is_keyframed(level_value):
                writes.append((self._sound_target(clip_id, kid), "volume", "level", level_value))
        if not writes:
            return
        cut = self._cut_in(self._kid[clip_id])
        for k, effect, param, value in writes:
            self._emit("set_effect_param", k, effect, param, str(shift_keyframes(value, cut)), clip=clip_id)

    def _kid_by_note(self, clip_id: str) -> Any:
        return next((k for k, n in self._notes.items() if n.get("id") == clip_id), None)

    def _read_notes(self, timeline: list[dict], texts: dict[int, Any]) -> dict[int, dict]:
        if self.identity != "clip notes":
            self._copied_notes = []
            return {}
        notes = {}
        for kid, text in texts.items():
            if text:
                try:
                    note = json.loads(text)
                except (ValueError, TypeError):
                    continue
                if isinstance(note, dict) and note.get("id"):
                    notes[kid] = note
        # A cut in Kdenlive copies the note to both parts. The part that starts first (at the
        # original start) keeps the id; the others are hand-made until the spec names them.
        where = {_int(c["id"]): _int(c.get("position", 0)) for c in timeline}
        owner: dict[str, int] = {}
        for kid in sorted(notes, key=lambda k: (where.get(k, 0), k)):
            owner.setdefault(notes[kid]["id"], kid)
        self._copied_notes = sorted(
            ({"id": n["id"], "kdenlive": k, "start": where.get(k, 0)} for k, n in notes.items() if owner[n["id"]] != k),
            key=lambda e: (e["id"], e["start"]))
        return {k: n for k, n in notes.items() if owner[n["id"]] == k}

    def _match_sidecar(self, timeline: list[dict]) -> dict[int, dict]:
        entries = self._load_sidecar().get("clips", [])
        by_id = {_int(c["id"]): c for c in timeline}
        free = dict(by_id)
        notes: dict[int, dict] = {}
        pending = []
        for e in entries:  # 1. same Kdenlive id and same source
            c = free.get(_int(e.get("kid", -1), -1))
            if c is not None and same_file(c.get("url", ""), e.get("source", "")):
                notes[_int(c["id"])] = e["note"]
                del free[_int(c["id"])]
            else:
                pending.append(e)
        rest = []
        for e in pending:  # 2. same track, start and source
            hit = next((c for c in free.values() if c["_track"] == e.get("track") and _int(c["position"]) == e.get("start")
                        and same_file(c.get("url", ""), e.get("source", ""))), None)
            if hit is not None:
                notes[_int(hit["id"])] = e["note"]
                del free[_int(hit["id"])]
            else:
                rest.append(e)
        for e in rest:  # 3. the only free clip with that source (moved or re-inserted)
            hits = [c for c in free.values() if same_file(c.get("url", ""), e.get("source", ""))]
            if len(hits) == 1:
                notes[_int(hits[0]["id"])] = e["note"]
                del free[_int(hits[0]["id"])]
                self._report["rematched"].append({"id": e["note"].get("id"), "kdenlive_id": _int(hits[0]["id"]),
                                                  "was": {"track": e.get("track"), "start": e.get("start")}})
            else:
                self._report["lost"].append({"id": e["note"].get("id"), "track": e.get("track"),
                                             "start": e.get("start"), "source": e.get("source")})
        for note in notes.values():  # partners of a matched clip keep their ids only when they still exist
            note["partners"] = [p for p in note.get("partners", []) if p in by_id]
        return notes

    # -- transactions -----------------------------------------------------------------

    def _measured(self) -> bool:
        """The client reads the undo index (``get_undo_state``, contract 4) and groups undo steps."""
        return callable(getattr(self.client, "get_undo_state", None)) and \
            callable(getattr(self.client, "begin_undo_group", None))

    def _undo_index(self) -> int | None:
        """The undo stack's index: ``get_undo_state`` (contract 4), else ``undo_status``; None when unknown.
        Only the index is compared, never the count: opening a group drops redo entries."""
        for name in ("get_undo_state", "undo_status"):
            fn = getattr(self.client, name, None)
            if callable(fn):
                try:
                    return int((fn() or {}).get("index"))
                except Exception:  # noqa: BLE001 - an older client or a refused call: try the next
                    continue
        return None

    def begin(self, label: str) -> None:
        if self._open is not None:
            raise BackendError("begin called while a transaction is open")
        sidecar = None
        if self.identity == "sidecar":
            path = self.sidecar_path()
            sidecar = path.read_text(encoding="utf-8") if path.exists() else ""
        self._pending, self._results, self._g, self._op = [], {}, 0, None
        self._open = {"label": label, "steps": 0, "index": None, "sidecar": sidecar,
                      "notes": copy.deepcopy(self._notes), "kid": dict(self._kid), "items": copy.deepcopy(self._items),
                      "partners": copy.deepcopy(self.partners), "markers": set(self._managed_markers),
                      "guides": set(self._guides), "group": False, "dirty": set(), "written": set(),
                      "explicit": False, "explicit_closed": False, "batches": 0, "unknown": None,
                      "labelled_failed": False, "before": None, "after": None,
                      "imported_from": self._import_index, "import_steps": 0, "held": False}
        self._import_index = None
        held, self._held_group = self._held_group, None
        if held is not None and held["label"] != label:  # not this apply's group: close it, count the steps
            self._held_group = held
            self.close_import_group()
            held = None
        if held is not None:  # the group is open since the imports: this apply goes on in it
            self._open.update(held=True, imported_from=None, before=held["before"], index=held["before"])
            if self.transport == "batch":
                self._open["explicit"] = True
            else:
                self._open["group"] = True
            return
        if self.transport == "batch":
            return
        self._open["index"] = self._open["before"] = self._undo_index()
        begin_group = getattr(self.client, "begin_undo_group", None)
        if callable(begin_group):
            try:  # a void D-Bus call answers None: only an explicit False means no group
                self._open["group"] = begin_group(label) is not False
                self._group_failed = not self._open["group"]
            except Exception:  # noqa: BLE001 - a program without the method: count undo steps instead
                self._group_failed = True

    def _end_group(self) -> None:
        """Close the undo group that begin opened, so the whole apply is one undo step."""
        if self._open and self._open.get("group"):
            self._open["group"] = False
            self.client.end_undo_group()

    def _steps(self, imports: bool = True) -> int:
        """Undo steps the open apply made: measured from the undo index when it was read before and
        after (``o["after"]``), else counted. With ``imports`` the steps of the bin imports before
        ``begin`` are counted too (``o["import_steps"]``), when the index was read before them."""
        o = self._open
        if self.transport != "batch":
            o["after"] = self._undo_index()
        before, after = o["before"], o["after"]
        start = o.get("imported_from")
        if imports and start is not None and self.transport == "batch" and (before is None or after is None):
            now = self._undo_index()  # a labelled batch without a measured group: read the index once after it
            if now is not None and now >= start:
                counted = (1 if o["explicit"] else 0) + o["batches"]
                o["import_steps"] = max(0, now - start - counted)
                o["before"], o["after"] = start, now
                return now - start
        if before is None or after is None or before < 0 or after < 0:
            return ((1 if o["explicit"] else 0) + o["batches"]) if self.transport == "batch" else o["steps"]
        start = o.get("imported_from")
        if imports and start is not None and 0 <= start <= before:
            o["import_steps"] = before - start
            before = start
        return max(0, after - before)

    def _queue_store(self) -> None:
        """The notes changed in this apply and the managed marker list, written once at commit."""
        o = self._open
        if self.identity == "clip notes":
            for kid in list(o["dirty"]):
                if kid in self._items and kid in self._notes:
                    self._emit("set_clip_note", kid, json.dumps(self._notes[kid]), undoable=False,
                               clip=self._notes[kid].get("id"), on_value=lambda v, k=kid: o["written"].add(k))
            if self._managed_markers != o["markers"]:
                self._emit("set_project_property", MARKER_PROPERTY, json.dumps(sorted(self._managed_markers)),
                           undoable=False)

    def commit(self) -> None:
        if self._open is None:
            raise BackendError("no open transaction; call begin first")
        self._op = None
        self._queue_store()
        if self.transport == "batch":
            self._flush(final=True)
        else:
            self._end_group()
        steps = self._steps()
        if self.identity == "sidecar":
            self._write_sidecar()
        o = self._open
        measured = o["before"] is not None and o["after"] is not None and min(o["before"], o["after"]) >= 0
        self._last_apply = {"label": o["label"], "steps": steps, "notes": o["notes"], "markers": o["markers"],
                            "sidecar": o["sidecar"], "after": o["after"] if measured else None,
                            "counted": o["steps"], "imports": o["import_steps"], "held": o["held"]}
        self._open = None

    def rollback(self) -> None:
        if self._open is None:
            raise BackendError("no open transaction; call begin first")
        o = self._open
        self._pending = []
        self.rollback_error = None
        if self.transport == "batch":
            steps = o["batches"]
            if o["explicit"] and not o["explicit_closed"]:
                try:
                    self.client.end_undo_group()
                except Exception as exc:  # noqa: BLE001
                    self.rollback_error = f"closing the undo group failed: {exc}"
                steps += 1
            elif o["explicit"]:
                steps += 1
            if o["unknown"]:
                self.rollback_error = o["unknown"]
            elif o["explicit"] and o["before"] is not None and o["before"] >= 0:
                now = self._undo_index()  # the group is closed: undo exactly what this apply pushed
                if now is not None:
                    steps = max(0, now - o["before"])
        else:
            self._end_group()
            steps = self._steps(imports=False)  # outside a held group the imported files stay in the bin
        if o["held"]:
            self._bins = {}  # the undo of the group took the imports out of the bin too
        if steps and self.client.undo(steps) is False:
            self.rollback_error = (f"Kdenlive refused undo({steps}), so the timeline keeps the {steps} change(s) made "
                                   "before the failure")
        written = {k for k in o["written"]}
        self._notes, self._kid, self._items = o["notes"], o["kid"], o["items"]
        self.partners, self._guides = o["partners"], o["guides"]
        self._managed_markers = o["markers"]
        self._open = None
        if self.identity == "clip notes" and written:
            restore = [("set_clip_note", [kid, json.dumps(self._notes.get(kid, {}))]) for kid in written
                       if not isinstance(kid, Ref) and kid in self._items]
            got = self._read_set(restore)
            if any(v is False or v is None for v in got):
                self.rollback_error = (self.rollback_error or "") + "; some clip notes were not restored"

    _group_failed = False
    rollback_error: str | None = None
    _copied_notes: list = []

    @property
    def undo_grouped(self) -> bool:
        """True when an apply is one undo step: a labelled batch, or begin_undo_group / end_undo_group."""
        if self.transport == "batch":
            return True
        return callable(getattr(self.client, "begin_undo_group", None)) and not self._group_failed

    _import_index: int | None = None

    @property
    def last_import_steps(self) -> int:
        """Undo steps of the bin imports before the last committed apply, included in ``last_undo_steps``."""
        return int(self._last_apply.get("imports", 0)) if self._last_apply else 0

    @property
    def last_undo_steps(self) -> int | None:
        """Undo steps the last committed apply took (None before the first apply)."""
        return self._last_apply["steps"] if self._last_apply else None

    def undo_last_apply(self) -> int:
        """Undo the whole last committed apply; return the number of undo steps used."""
        if self._last_apply is None:
            return 0
        la = self._last_apply
        steps = la["steps"]
        fix = "Undo in Kdenlive by hand (Edit > Undo), or apply the earlier spec again."
        if not steps:
            why = ("the last apply made no undo step in Kdenlive" if la.get("after") is not None else
                   "the last apply counted no undoable call and its undo step could not be verified (the client "
                   "has no get_undo_state)")
            raise _undo_refused(f"{why}, so undo_last_apply has nothing of its own to undo; undoing now would undo "
                                "an earlier change", fix)
        now = self._undo_index() if la.get("after") is not None else None
        if la.get("after") is not None and now != la["after"]:
            raise _undo_refused(f"the undo index is {now}, not {la['after']} as right after the last apply: the "
                                "timeline was changed since (in Kdenlive, or by another script), so undoing "
                                f"{steps} step(s) could undo that change", fix)
        if steps and self.client.undo(steps) is False:
            raise BackendError(f"Kdenlive refused undo({steps}); nothing was undone. Undo by hand (Edit > Undo, "
                               f"{steps} time(s)) or call undo_last_apply again")
        if la.get("imports") or la.get("held"):  # the undo took the imported files out of the bin
            self._bins = {}
        self._notes = self._last_apply["notes"]
        self._managed_markers = self._last_apply["markers"]
        if self.identity == "sidecar":  # the file as it was before the apply; snapshot re-matches it
            path = self.sidecar_path()
            if self._last_apply["sidecar"]:
                path.write_text(self._last_apply["sidecar"], encoding="utf-8")
            elif path.exists():
                path.unlink()
        else:
            calls = [("set_project_property", [MARKER_PROPERTY, json.dumps(sorted(self._managed_markers))])]
            calls += [("set_clip_note", [kid, json.dumps(note)]) for kid, note in self._notes.items()
                      if not isinstance(kid, Ref)]
            self._read_set(calls)  # a clip that the undo removed refuses its note: nothing to restore there
        self._last_apply = None
        return steps

    # -- helpers for operations -------------------------------------------------------------

    def _require_open(self) -> None:
        if self._open is None:
            raise BackendError("no open transaction; call begin first")

    def _kid_of(self, clip_id: str) -> Any:
        if clip_id not in self._kid:
            raise BackendError(f"clip {clip_id!r} is not on the timeline (or was made by hand)")
        return self._kid[clip_id]

    def _track(self, track: str) -> int:
        if track not in self._track_ids:
            raise BackendError(f"no track {track!r}")
        return self._track_ids[track]

    def _set_note(self, clip_id: str, kid: Any, note: dict) -> None:
        self._notes[kid] = note
        if self._open is not None:
            self._open["dirty"].add(kid)

    def _note(self, clip_id: str) -> dict:
        return self._notes.setdefault(self._kid_of(clip_id), {"id": clip_id})

    def _verify(self, kid: Any, clip_id: str, method: str, **want: int) -> None:
        """Read the clip back after a changing call and compare (an ``expect`` on the read)."""
        want = {k: v for k, v in want.items() if not isinstance(v, Ref)}  # a track made in this batch

        def message(info: Any) -> str:
            have = {k: (_int(info[k]) if k in info else None) for k in want} if info else None
            return (f"{method} for clip {clip_id!r} did not take effect: wanted {want}, "
                    f"the timeline has {have if info else 'no such clip'}")
        self._emit("get_timeline_clip_info", kid, check=False, undoable=False, clip=clip_id,
                   expect={"equals": dict(want)}, message=message)

    def _bin_id(self, source: str, clip_id: str) -> str:
        for url, bid in self._bins.items():
            if same_file(url, source):
                return bid
        if is_colour(source):
            return self._colour_bin_id(source, clip_id)
        # import_media returns the existing bin id for a file already in the bin (client docstring)
        got = self._read_set([("import_media", [[source]]), ("get_all_clip_ids", [])])
        ids, known = got[0] or [], {str(b) for b in (got[1] or [])}
        if not ids:
            raise BackendError(f"import_media({[source]!r}) imported nothing for clip {clip_id!r}")
        # scriptImportMedia was once known to return folder or sequence ids (tests/test_code_quality.py)
        if str(ids[0]) not in known:
            raise BackendError(f"import_media({source!r}) returned {ids[0]!r}, which is not a bin clip id")
        self._bins[source] = str(ids[0])
        return str(ids[0])

    COLOUR_FRAMES = 25 * 3600
    """Length of a colour clip made in the bin: one hour at 25 fps, so any clip cut from it fits."""

    def _colour_bin_id(self, source: str, clip_id: str) -> str:
        """A Kdenlive colour clip (``create_color_clip``, one undo step inside the apply's group), or the
        PNG of the colour imported as a picture for a client without it."""
        if not callable(getattr(self.client, "create_color_clip", None)):
            size = tuple(self._frame_size or DEFAULT_FRAME_SIZE)
            png = colour_png(source, size).as_posix()
            bid = self._bin_id(png, clip_id)
            self._bins[source] = bid
            return bid
        bid = self._emit("create_color_clip", f"colour {colour_key(source)}", kdenlive_colour(source),
                         self.COLOUR_FRAMES, "-1", clip=clip_id, expect={"not": ["-1", -1, ""]})
        if isinstance(bid, Ref):  # the zone insert names the bin id in its text: it must be known now
            self._flush(final=False)
            bid = self._results[bid.g]
        if str(bid) in ("-1", ""):
            raise BackendError(f"create_color_clip refused {source!r} for clip {clip_id!r}")
        self._bins[source] = str(bid)
        return str(bid)

    def _end_of_timeline(self) -> int:
        return max((i["pos"] + i["dur"] for i in self._items.values()), default=0)

    def _taken(self, tracks: set[int], start: int, duration: int, ignore: Any = None) -> bool:
        return any(i["tid"] in tracks and start < i["pos"] + i["dur"] and i["pos"] < start + duration
                   for k, i in self._items.items() if k is not ignore)

    def _zone_insert(self) -> bool:
        try:
            return "in_point" in inspect.signature(self.client.insert_clip).parameters
        except (TypeError, ValueError):
            return False

    def _group_move(self, kid: Any, dpos: int = 0, ddur: int = 0, din: int = 0, track: int | None = None) -> None:
        item = self._items.get(kid)
        if not item:
            return
        for k in [kid] + list(item.get("group") or []):
            o = self._items.get(k)
            if o:
                o["pos"] += dpos
                o["dur"] += ddur
                o["in"] += din
        if track is not None:
            item["tid"] = track

    def _resize(self, clip_id: str, kid: Any, cur_in: int, cur_dur: int, in_point: int, duration: int) -> None:
        """Set in point and duration at the same place: slip for the in point, right edge for the length."""
        steps = []
        if duration != cur_dur:
            steps.append(("resize_clip", (kid, duration, True), {"duration": duration}))
        if in_point != cur_in:
            steps.append(("slip_clip", (kid, in_point - cur_in), {"in": in_point}))
        if duration > cur_dur:  # grow after the slip, shrink before it, so the source window always fits
            steps.reverse()
        for method, args, want in steps:
            self._emit(method, *args, clip=clip_id)
            self._verify(kid, clip_id, method, **want)
        self._group_move(kid, ddur=duration - cur_dur, din=in_point - cur_in)

    # -- operations ------------------------------------------------------------------------

    def add_track(self, track_id: str, kind: str, index: int) -> None:
        self._require_open()
        if track_id in self._track_ids:
            raise BackendError(f"track {track_id!r} exists")
        tid = self._emit("add_track", track_id, kind == "audio")  # a Ref in a batch: later calls refer to it
        tid = tid if isinstance(tid, Ref) else _int(tid)
        self._track_ids[track_id] = tid
        if kind == "audio":
            self._audio_tracks.add(tid)

    def insert_clip(self, clip_id: str, source: str, track: str, start: int, duration: int,
                    in_point: int, speed: float, streams: str = "both") -> None:
        self._require_open()
        if clip_id in self._kid:
            raise BackendError(f"clip {clip_id!r} exists")
        tid = self._track(track)
        bid = self._bin_id(source, clip_id)
        if tid in self._audio_tracks or streams == "audio":
            bid = "A" + bid  # sound only (requestClipInsertion)
        elif streams == "video":
            bid = "V" + bid  # picture only
        sound_part = not bid[:1] in ("A", "V") and self.has_audio(source)
        pending_sound = any(ps is None for ps in self.partners.values())  # where those parts are is not known
        busy = self._taken({tid}, start, duration) or (sound_part and (
            pending_sound or self._taken(self._audio_tracks, start, duration)))
        pos = self._end_of_timeline() + 1 if busy else start
        if self._zone_insert():
            kid = self._emit("insert_clip", bid, tid, pos, int(in_point), int(in_point) + int(duration) - 1,
                             clip=clip_id)
            self._verify(kid, clip_id, "insert_clip", trackId=tid, position=pos, **{"in": int(in_point)},
                         duration=int(duration))
            self._items[kid] = {"tid": tid, "pos": pos, "dur": int(duration), "in": int(in_point), "bin": bid,
                                "url": source, "fx": [], "mix": 0, "group": []}
        else:  # an older client: insert the whole source, then cut it to size
            self._barrier()
            kid = self._emit("insert_clip", bid, tid, pos, clip=clip_id)
            if isinstance(kid, Ref):
                self._flush(final=False)
                kid = self._results[kid.g]
            tid = self._val(tid)
            info = self._read_set([("get_timeline_clip_info", [kid])])[0] or {}
            if (_int(info.get("trackId"), -1), _int(info.get("position"), -1)) != (tid, pos):
                raise BackendError(f"insert_clip for clip {clip_id!r} did not take effect: wanted "
                                   f"{{'trackId': {tid}, 'position': {pos}}}, the timeline has "
                                   f"{info and {'trackId': _int(info.get('trackId')), 'position': _int(info.get('position'))} or 'no such clip'}")
            self._items[kid] = {"tid": tid, "pos": pos, "dur": _int(info.get("duration")), "in": _int(info.get("in")),
                                "bin": bid, "url": source, "fx": [], "mix": 0, "group": []}
            self._resize(clip_id, kid, _int(info.get("in")), _int(info.get("duration"), duration), int(in_point),
                         int(duration))
        self._kid[clip_id] = kid
        self.partners[clip_id] = []
        if sound_part and callable(getattr(self.client, "get_group_info", None)):
            self.partners[clip_id] = None  # known when Kdenlive answers

            def found(info: Any, clip_id: str = clip_id, kid: Any = kid) -> None:
                own = self._val(kid)
                members = [m for m in ((info or {}).get("members") or []) if _int(m.get("id")) != _int(own, -1)]
                self.partners[clip_id] = [_int(m["id"]) for m in members]
                item = self._items.get(own) or self._items.get(kid) or {}
                item["group"] = list(self.partners[clip_id])
                for m in members:
                    self._items[_int(m["id"])] = dict(item, tid=_int(m.get("trackId")), group=[own], fx=[], mix=0)
            self._emit("get_group_info", kid, check=False, undoable=False, on_value=found)
        if pos != start:
            self._emit("move_clip", kid, tid, start, clip=clip_id)
            self._verify(kid, clip_id, "move_clip", trackId=tid, position=start)
            self._group_move(kid, dpos=start - pos)
        note = {"id": clip_id, "source": source, "speed": 1.0, "animate": [], "animation": None, "in": int(in_point)}
        if streams != "both":
            note["streams"] = streams
        self._set_note(clip_id, kid, note)
        if float(speed) != 1.0:
            self.set_speed(clip_id, speed)

    def move_clip(self, clip_id: str, track: str, start: int) -> None:
        self._require_open()
        kid, tid = self._kid_of(clip_id), self._track(track)
        self._emit("move_clip", kid, tid, start, clip=clip_id)
        item = self._items.get(kid)
        # the in point too: a Kdenlive build before fork 1ba160fad1 lost a slipped in point on a move
        self._verify(kid, clip_id, "move_clip", trackId=tid, position=start,
                     **({"in": item["in"]} if item else {}))
        if item:
            self._group_move(kid, dpos=start - item["pos"], track=tid)

    def trim_clip(self, clip_id: str, in_point: int, duration: int) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        item = self._items.get(kid)
        if not item:
            raise BackendError(f"clip {clip_id!r} is not on the timeline (get_timeline_clip_info found nothing)")
        speed = float(self._notes.get(kid, {}).get("speed", 1.0)) or 1.0
        cur_in = item["in"]
        self._resize(clip_id, kid, cur_in, item["dur"], round(in_point / speed), duration)
        note = self._note(clip_id)
        note["in"] = int(in_point)
        self._set_note(clip_id, kid, note)
        if cur_in != round(in_point / speed):
            self._resend_keyframes(clip_id)

    def set_speed(self, clip_id: str, speed: float) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        item = self._items.get(kid)
        if not item:
            raise BackendError(f"clip {clip_id!r} is not on the timeline (get_timeline_clip_info found nothing)")
        old = float(self._notes.get(kid, {}).get("speed", 1.0) or 1.0)
        duration = item["dur"]
        self._emit("set_clip_speed", kid, float(speed) * 100.0, False, clip=clip_id)
        # the model's guess at Kdenlive's new length (GUESS) and the in point the fork keeps (live 26.12)
        for k in [kid] + list(item.get("group") or []):
            o = self._items.get(k)
            if o:
                o["dur"] = max(1, round(o["dur"] * old / float(speed)))
                o["in"] = round(o["in"] * old / float(speed))
        if item["dur"] != duration:  # keep the timeline duration (planner contract)
            self._emit("resize_clip", kid, duration, True, clip=clip_id)
            self._group_move(kid, ddur=duration - item["dur"])
        self._verify(kid, clip_id, "set_clip_speed", duration=duration)
        note = self._note(clip_id)
        note["speed"] = float(speed)
        self._set_note(clip_id, kid, note)
        self._resend_keyframes(clip_id)

    def delete_clip(self, clip_id: str) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        self._emit("delete_timeline_clip", kid, clip=clip_id)
        item = self._items.get(kid) or {}
        self._emit("get_timeline_clip_info", kid, check=False, undoable=False, clip=clip_id,
                   expect={"key": "position", "not": [item.get("pos", -1)]},
                   message=lambda v: (f"delete_timeline_clip for clip {clip_id!r} did not take effect: clip "
                                      f"{self._val(kid)} is still there"))
        for gone in [item] + [self._items[g] for g in item.get("group") or [] if g in self._items]:
            after = min(((o["pos"], k) for k, o in self._items.items() if gone and o["tid"] == gone["tid"]
                         and o["pos"] > gone["pos"]), default=None, key=lambda t: t[0])
            if after and self._items[after[1]].get("mix", 0) > 0:  # the mix goes with its earlier clip (and
                self._items[after[1]]["mix"] = 0                 # the sound mix with its sound part)
        for k in [kid] + list(item.get("group") or []):  # the group goes with it
            self._items.pop(k, None)
        for o in self._items.values():
            if o.get("group"):
                o["group"] = [g for g in o["group"] if g is not kid and g != kid]
        self._notes.pop(kid, None)
        self.partners.pop(clip_id, None)
        del self._kid[clip_id]

    def _fx(self, kid: Any) -> list[str]:
        return self._items.setdefault(kid, {"tid": -1, "pos": 0, "dur": 0, "in": 0, "fx": [], "mix": 0}).setdefault(
            "fx", [])

    def _has_transform(self, kid: Any) -> bool:
        return any(e in TRANSFORM_EFFECT_NAMES for e in self._fx(kid))

    def set_animation(self, clip_id: str, animate: list, rect: str | None, rotation: str | None) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        has = self._has_transform(kid)
        if animate:
            params = {"rect": rect or "0=0 0 %d %d 1" % tuple(DEFAULT_FRAME_SIZE)}
            if rotation:
                params["rotation"] = rotation
            cut = self._cut_in(kid)
            params = {k: shift_keyframes(v, cut) for k, v in params.items()}
            if has:
                for k, v in params.items():
                    self._emit("set_effect_param", kid, TRANSFORM_EFFECT, k, v, clip=clip_id)
            else:
                self._emit("add_clip_effect", kid, TRANSFORM_EFFECT, params, clip=clip_id)
                self._fx(kid).append(TRANSFORM_EFFECT)
        elif has:
            self._emit("remove_clip_effect", kid, TRANSFORM_EFFECT, clip=clip_id)
            fx = self._fx(kid)
            for name in TRANSFORM_EFFECT_NAMES:
                if name in fx:
                    fx.remove(name)
        note = self._note(clip_id)
        note["animate"] = copy.deepcopy(animate) + volume_tracks(note) + speed_tracks(note)  # set_sound, set_remap
        note["animation"] = {"rect": rect, "rotation": rotation} if animate else None
        self._set_note(clip_id, kid, note)

    # -- effects -------------------------------------------------------------------------
    # Kdenlive addresses an effect on a clip by its effect id (validate keeps those unique per
    # clip). The client adds at the end of the stack and has no call to move an effect, so an
    # effect is put in place by taking off the managed effects after that place and adding them
    # again in the new order. Hand-made effects stay where they are.

    def _add_live(self, clip_id: str, kid: Any, effect: dict) -> None:
        lid, live = self._live_effect(effect["mlt"])
        if callable(getattr(self.client, "get_clip_effect_ids", None)) and lid in self._fx(kid):
            raise BackendError(f"clip {clip_id!r} already has a {lid} effect (added by hand?); "
                               "Kdenlive addresses effects by id, so a second one cannot be told apart")
        cut = self._cut_in(kid) if any(is_keyframed(v) for v in live.values()) else 0
        props = {k: shift_keyframes(v, cut) for k, v in live.items()}
        self._emit("add_clip_effect", kid, lid, props, clip=clip_id)
        self._fx(kid).append(lid)

    # A library generator (shaders.library) goes on the clip as its installed Kdenlive effect
    # ``gen.<name>`` when the client can install effects: it is in Kdenlive's effect list with its
    # controls, and the shader text is in the project, so it opens after a restart without the .hook
    # file. The clip note keeps the canonical ``placebo.shader`` form, so the plan, describe, the
    # preview and MemoryBackend do not see the difference. Without install_effect, or for a colour
    # with keys, it stays ``placebo.shader``.

    def _live_effect(self, mlt: dict) -> tuple[str, dict]:
        """The Kdenlive effect id and properties to write for an effect's canonical MLT form."""
        kid, props = mlt["kdenlive"], dict(mlt.get("properties", {}))
        if kid != SHADER or not callable(getattr(self.client, "install_effect", None)):
            return kid, props
        from ..shaders.library import installed_form
        form = installed_form(props)
        if form is None:
            return kid, props
        effect, live = form
        if effect.name not in self._installed:  # once per backend; a direct call, never in a batch
            try:
                self._installed[effect.name] = str(self.client.install_effect(effect.name, effect.descriptor))
            except Exception as exc:  # noqa: BLE001 - the effect still works as placebo.shader
                self._installed[effect.name] = ""
                self.install_errors[effect.name] = str(exc)
        lid = self._installed[effect.name]
        return (lid, live) if lid else (kid, props)

    def _present(self, kid: Any, mlt: dict) -> str:
        """The id under which the clip holds a managed effect: its ``gen.<name>`` when that is on the clip."""
        if mlt.get("kdenlive") == SHADER:
            from ..shaders.library import library_match
            effect = library_match(mlt.get("properties", {}).get("shader_path"))
            if effect is not None and effect.descriptor["effectId"] in self._fx(kid):
                return effect.descriptor["effectId"]
        return mlt["kdenlive"]

    def _present_properties(self, kid: Any, mlt: dict) -> tuple[str, dict]:
        lid = self._present(kid, mlt)
        return (lid, mlt["properties"]) if lid == mlt["kdenlive"] else (lid, self._live_effect(mlt)[1])

    def _rebuild(self, clip_id: str, kid: Any, note: dict, old: list[dict], new: list[dict], start: int) -> None:
        """Take ``old[start:]`` off the clip, add ``new[start:]``, store ``new`` in the note."""
        for e in old[start:]:
            lid = self._present(kid, e["mlt"])
            self._emit("remove_clip_effect", kid, lid, clip=clip_id)
            fx = self._fx(kid)
            if lid in fx:
                fx.remove(lid)
        for e in new[start:]:
            self._add_live(clip_id, kid, e)
        if new:
            note["effects"] = new
        else:
            note.pop("effects", None)
        self._set_note(clip_id, kid, note)

    def _stack(self, clip_id: str, effect_id: str | None = None) -> tuple[Any, dict, list[dict], int]:
        kid = self._kid_of(clip_id)
        note = self._note(clip_id)
        stack = copy.deepcopy(note.get("effects", []))
        if effect_id is None:
            return kid, note, stack, -1
        for i, e in enumerate(stack):
            if e["id"] == effect_id:
                return kid, note, stack, i
        raise BackendError(f"clip {clip_id!r} has no managed effect {effect_id!r}")

    def add_effect(self, clip_id: str, effect: dict, index: int) -> None:
        self._require_open()
        kid, note, stack, _ = self._stack(clip_id)
        if any(e["id"] == effect["id"] for e in stack):
            raise BackendError(f"clip {clip_id!r} already has effect {effect['id']!r}")
        index = min(index, len(stack))
        new = stack[:index] + [copy.deepcopy(effect)] + stack[index:]
        self._rebuild(clip_id, kid, note, stack, new, index)

    def remove_effect(self, clip_id: str, effect_id: str) -> None:
        self._require_open()
        kid, note, stack, i = self._stack(clip_id, effect_id)
        self._rebuild(clip_id, kid, note, stack, stack[:i] + stack[i + 1:], i)

    def set_effect(self, clip_id: str, effect: dict) -> None:
        self._require_open()
        kid, note, stack, i = self._stack(clip_id, effect["id"])
        old, new = stack[i]["mlt"], effect["mlt"]
        changed = stack[:i] + [copy.deepcopy(effect)] + stack[i + 1:]
        old_id, old_props = self._present_properties(kid, old)
        new_id, new_props = self._live_effect(new)
        if old["kdenlive"] != new["kdenlive"] or set(old_props) - set(new_props) or old_id != new_id:
            self._rebuild(clip_id, kid, note, stack, changed, i)  # a property must go, or the id changes
            return
        cut = self._cut_in(kid) if any(is_keyframed(v) for v in new_props.values()) else 0
        for k, v in new_props.items():
            if not same_param(old_props.get(k), v):  # 6 significant digits, constant keys
                self._emit("set_effect_param", kid, new_id, k, str(shift_keyframes(v, cut)), clip=clip_id)
        note["effects"] = changed
        self._set_note(clip_id, kid, note)

    def move_effect(self, clip_id: str, effect_id: str, index: int) -> None:
        self._require_open()
        kid, note, stack, i = self._stack(clip_id, effect_id)
        new = stack[:i] + stack[i + 1:]
        new.insert(index, stack[i])
        self._rebuild(clip_id, kid, note, stack, new, min(i, index))

    # -- sound -----------------------------------------------------------------------------

    def source_peak(self, source: str) -> float | None:
        """True peak (dBFS) of a source with sound, for the mix peak note; None without sound."""
        from .sound import source_peak
        if not self.has_audio(source):
            return None
        return source_peak(source)

    # Volume through set_clip_volume (Kdenlive's built-in volume effect, or a new one), an
    # envelope as the animated ``level`` of that effect, fades through set_audio_fade (Kdenlive's
    # own fadein and fadeout effects). A clip with a grouped sound part takes them on that part.

    def set_sound(self, clip_id: str, sound: dict) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        note = self._note(clip_id)
        old = sound_state(note)
        level_value, _ = sound_level(sound, self._fps_now())
        changes = (old.get("volume", 0.0), old.get("envelope")) != (sound.get("volume", 0.0), sound.get("envelope"))
        fades = [sound.get(k, 0) if sound.get(k, 0) != old.get(k, 0) else -1 for k in ("fade_in", "fade_out")]
        if changes or fades != [-1, -1]:
            target = self._sound_target(clip_id, kid)
            kid = self._kid_of(clip_id)
            if changes:
                # one volume effect, one undo step per change (fork a7fa090d86; before it a second call
                # appended a second effect that get_clip_volume never read: live row 31)
                self._emit("set_clip_volume", target, float(sound.get("volume", 0.0)), clip=clip_id)
                if "volume" not in self._fx(target):
                    self._fx(target).append("volume")
                if sound.get("envelope"):
                    self._emit("set_effect_param", target, "volume", "level",
                               str(shift_keyframes(level_value, self._cut_in(kid))), clip=clip_id)
            if fades != [-1, -1]:
                self._emit("set_audio_fade", target, fades[0], fades[1], clip=clip_id)
        for key in SOUND_FIELDS:
            note.pop(key, None)
            if key in sound:
                note[key] = sound[key]
        note["animate"] = motion_tracks(note.get("animate")) + ([copy.deepcopy(sound["envelope"])]
                                                                if sound.get("envelope") else []) + speed_tracks(note)
        self._set_note(clip_id, kid, note)

    # -- time remap (remap.py) ----------------------------------------------------------------
    # Kdenlive turns the clip into a chain with MLT's timeremap link (scriptEnableTimeRemap, one undo
    # step; the sound part follows) and takes the map with scriptSetTimeRemap (one undo step). The
    # clip sits at in point 0, so the map's key positions are clip frames. Turning it off gives the
    # clip the length of the source span it played (TimelineModel::requestClipTimeRemap): the
    # adapter resizes it back at once.

    def set_remap(self, clip_id: str, remap: dict) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        item = self._items.get(kid)
        if not item:
            raise BackendError(f"clip {clip_id!r} is not on the timeline (get_timeline_clip_info found nothing)")
        note = self._note(clip_id)
        was = remap_state(note)
        if (remap or was) and not all(callable(getattr(self.client, m, None))
                                      for m in ("enable_time_remap", "set_time_remap")):
            raise BackendError("this Kdenlive client has no enable_time_remap / set_time_remap, so a speed ramp "
                               "cannot be set (update kdenlive-api and the fork build)")
        if remap:
            if not was:
                self._emit("enable_time_remap", kid, True, clip=clip_id)
                self._verify(kid, clip_id, "enable_time_remap", position=item["pos"], duration=item["dur"])
            compiled = compile_remap(remap, item["dur"], self._fps_now())
            if self.partners.get(clip_id) is None and callable(getattr(self.client, "get_group_info", None)):
                self._barrier()  # the sound part of a clip inserted in this apply
            for k in [kid] + list(self.partners.get(clip_id) or []):
                self._emit("set_time_remap", k, compiled.time_map, 1 if remap.get("pitch") else 0, "nearest",
                           clip=clip_id)
        elif was:
            self._emit("enable_time_remap", kid, False, clip=clip_id)
            self._emit("resize_clip", kid, item["dur"], True, clip=clip_id)
            self._verify(kid, clip_id, "enable_time_remap", position=item["pos"], duration=item["dur"])
        note.pop("remap", None)
        note.pop("pitch", None)
        note["animate"] = [t for t in note.get("animate", []) if t.get("property") != "speed"]
        if remap.get("keys"):
            note["remap"] = copy.deepcopy(remap["keys"])
        if remap.get("speed"):
            note["animate"].append(copy.deepcopy(remap["speed"]))
        if remap.get("pitch"):
            note["pitch"] = True
        if remap:
            note["in"] = int(remap.get("in", 0))
        self._set_note(clip_id, kid, note)

    def _snapshot_effects(self, kid: int, note: dict) -> list[dict]:
        managed = copy.deepcopy(note.get("effects", []))
        if not callable(getattr(self.client, "get_clip_effect_ids", None)):
            return managed
        live = list(self._items.get(kid, {}).get("fx", []))
        own = [self._present(kid, e["mlt"]) for e in managed] + ([TRANSFORM_EFFECT] if note.get("animation") else [])
        sound = sound_state(note)  # effects that set_sound made on this clip
        own += (["volume"] if "volume" in sound or "envelope" in sound else []) + \
            (["fadein"] if sound.get("fade_in") else []) + (["fadeout"] if sound.get("fade_out") else [])
        extra = []
        for n, eid in enumerate(live):
            if eid in own:
                own.remove(eid)
                continue
            extra.append({"id": f"kdenlive:{kid}:{n}", "effect": eid, "params": {}, "animate": [], "enabled": True,
                          "raw": True, "managed": False,
                          "mlt": {"service": eid, "kdenlive": eid, "properties": {}}})
        return extra + managed

    def set_note(self, clip_id: str, note: dict | None) -> None:
        self._require_open()
        kid = self._kid_of(clip_id)
        own = self._note(clip_id)
        if note:
            own["from"] = copy.deepcopy(note)
        else:
            own.pop("from", None)
        self._set_note(clip_id, kid, own)

    def add_marker(self, frame: int, label: str, color: str) -> None:
        self._require_open()
        self._emit("add_guide", frame, label, MARKER_CATEGORY.get(color, 0))
        self._guides.add(int(frame))
        self._managed_markers.add(int(frame))

    def delete_marker(self, frame: int) -> None:
        self._require_open()
        if int(frame) not in self._managed_markers:
            raise BackendError(f"no managed marker at frame {frame}")
        self._emit("delete_guide", frame)
        self._guides.discard(int(frame))
        self._managed_markers.discard(int(frame))
