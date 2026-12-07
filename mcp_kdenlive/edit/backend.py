"""Timeline backend interface and an in-memory implementation for tests.

Rules implemented here:

- ``TimelineBackend`` is the smallest set of operations the planner needs: ``snapshot``
  plus one method per operation kind, and ``begin(label)`` / ``commit()`` /
  ``rollback()`` so one apply is one undo step (plan item M11, principle 3).
- ``snapshot()`` returns the canonical form (see ``spec``). Clips and markers created by
  an apply carry ``managed: True``; those made by a person in the Kdenlive UI carry
  ``managed: False`` and the planner never touches them.
- A clip occupies ``[start, start + duration)`` on its track. ``MemoryBackend`` refuses
  any insert, move or trim that would overlap another clip on that track, and any
  change outside ``begin``/``commit``, the way a real timeline refuses them.
- ``set_animation`` stores a clip's ``animate`` source list and its compiled MLT strings
  (``rect`` for the transform, ``rotation``). A real backend writes the strings to the
  clip's transform effect and must keep the source list as clip metadata, or ``describe``
  cannot return it.
- ``set_note`` stores a clip's component note (``from``) as clip metadata; ``snapshot``
  returns it. A real backend must keep it the same way.
- ``streams`` and sound parts (see ``streams``): ``MemoryBackend(audio_sources=...)`` names
  the sources with sound. ``insert_clip`` of such a source with ``streams="both"`` on a
  video track also puts a sound part (``<id>.audio``, ``partner_of``) on the mirror audio
  track, and fails when that range is taken or a mirror track is missing while audio
  tracks exist. Move, trim, speed and delete carry the sound part along. ``has_audio``
  lets ``apply_edit`` report these cases before it changes anything.
- ``set_speed`` keeps the timeline duration. A real backend must do the same, or follow
  it with the ``trim_clip`` the planner already emits when the duration changes.
- ``set_remap`` stores a clip's time remap (``remap.remap_state``: keys or a speed lane, pitch,
  and the lane's source start as the clip's ``in``); an empty dict removes it. The planner puts a
  remapped clip on the timeline at in point 0 and sends ``set_remap`` after every resize.
"""

from __future__ import annotations

import copy
from typing import Any, Protocol, runtime_checkable

from .spec import DEFAULT_FRAME_SIZE, SPEC_VERSION, sort_canonical
from .remap import speed_tracks
from .sound import SOUND_FIELDS, motion_tracks, volume_tracks


class BackendError(RuntimeError):
    """An operation the timeline refused (overlap, unknown id, no open transaction)."""


@runtime_checkable
class TimelineBackend(Protocol):
    """Operations the edit planner runs against one sequence."""

    def snapshot(self) -> dict: ...

    def begin(self, label: str) -> None: ...

    def commit(self) -> None: ...

    def rollback(self) -> None: ...

    def add_track(self, track_id: str, kind: str, index: int) -> None: ...

    def insert_clip(self, clip_id: str, source: str, track: str, start: int, duration: int,
                    in_point: int, speed: float, streams: str = "both") -> None: ...

    def move_clip(self, clip_id: str, track: str, start: int) -> None: ...

    def trim_clip(self, clip_id: str, in_point: int, duration: int) -> None: ...

    def set_speed(self, clip_id: str, speed: float) -> None: ...

    def delete_clip(self, clip_id: str) -> None: ...

    def set_animation(self, clip_id: str, animate: list, rect: str | None, rotation: str | None) -> None: ...

    def set_note(self, clip_id: str, note: dict | None) -> None: ...

    def add_effect(self, clip_id: str, effect: dict, index: int) -> None: ...

    def remove_effect(self, clip_id: str, effect_id: str) -> None: ...

    def set_effect(self, clip_id: str, effect: dict) -> None: ...

    def move_effect(self, clip_id: str, effect_id: str, index: int) -> None: ...

    def set_sound(self, clip_id: str, sound: dict) -> None: ...

    def set_remap(self, clip_id: str, remap: dict) -> None: ...

    def add_mix(self, clip_id: str, previous_id: str, duration: int, type: str,
                options: dict | None = None) -> None: ...

    def set_mix(self, clip_id: str, duration: int, type: str, options: dict | None = None) -> None: ...

    def remove_mix(self, clip_id: str) -> None: ...

    def add_marker(self, frame: int, label: str, color: str) -> None: ...

    def delete_marker(self, frame: int) -> None: ...


class MemoryBackend:
    """Complete in-memory ``TimelineBackend``. Records every call for tests.

    ``calls`` lists ``(method, kwargs)`` for every operation, including ``begin``,
    ``commit`` and ``rollback``. ``transactions`` lists ``{"label", "state"}`` with state
    ``open``, ``committed`` or ``rolled_back``. The ``add_manual_*`` methods stand for
    work a person does in the UI: they create unmanaged items and are not recorded.
    """

    def __init__(self, fps: float = 25, frame_size: tuple[int, int] = DEFAULT_FRAME_SIZE, audio_sources=()):
        self.fps = fps
        self.audio_sources = set(audio_sources)
        self.frame_size = tuple(frame_size)
        self.tracks: list[dict] = []
        self.clips: dict[str, dict] = {}
        self.markers: dict[int, dict] = {}
        self.calls: list[tuple[str, dict]] = []
        self.transactions: list[dict] = []
        self._saved: tuple | None = None

    # -- reading -------------------------------------------------------------

    def source_length(self, source: str) -> int | None:
        """Frames of a video or sound file that exists (``sources.source_length``); None otherwise, so a
        spec of made-up paths is planned as before."""
        from ..sources import source_length
        return source_length(source, self.fps)

    def snapshot(self) -> dict:
        doc = {
            "version": SPEC_VERSION,
            "fps": self.fps,
            "frame_size": list(self.frame_size),
            "tracks": [dict(t) for t in self.tracks],
            "clips": [copy.deepcopy(c) for c in self.clips.values()],
            "markers": [dict(m) for m in self.markers.values()],
        }
        return sort_canonical(doc)

    def operation_calls(self) -> list[tuple[str, dict]]:
        """Calls other than begin, commit and rollback."""
        return [c for c in self.calls if c[0] not in ("begin", "commit", "rollback")]

    # -- transactions ----------------------------------------------------------

    def begin(self, label: str) -> None:
        self._record("begin", label=label)
        if self._open():
            raise BackendError("begin called while a transaction is open")
        self._saved = copy.deepcopy((self.tracks, self.clips, self.markers))
        self.transactions.append({"label": label, "state": "open"})

    def commit(self) -> None:
        self._record("commit")
        self._require_open()
        self.transactions[-1]["state"] = "committed"
        self._saved = None

    def rollback(self) -> None:
        self._record("rollback")
        self._require_open()
        self.tracks, self.clips, self.markers = self._saved
        self.transactions[-1]["state"] = "rolled_back"
        self._saved = None

    # -- operations ------------------------------------------------------------

    def add_track(self, track_id: str, kind: str, index: int) -> None:
        self._record("add_track", track_id=track_id, kind=kind, index=index)
        self._require_open()
        if any(t["id"] == track_id for t in self.tracks):
            raise BackendError(f"track {track_id!r} exists")
        self.tracks.insert(index, {"id": track_id, "kind": kind})

    def has_audio(self, source: str) -> bool:
        return source in self.audio_sources

    def insert_clip(self, clip_id: str, source: str, track: str, start: int, duration: int,
                    in_point: int, speed: float, streams: str = "both") -> None:
        extra = {"streams": streams} if streams != "both" else {}
        self._record("insert_clip", clip_id=clip_id, source=source, track=track, start=start,
                     duration=duration, in_point=in_point, speed=speed, **extra)
        self._require_open()
        from .streams import partner_of
        clip = {"id": clip_id, "source": source, "track": track, "start": start, "duration": duration,
                "in": in_point, "speed": float(speed), "managed": True, **extra}
        part = partner_of(clip, self.tracks, self.has_audio)
        if part == "missing_track":
            raise BackendError(f"no audio track matches video track {track!r} for the sound of {clip_id!r}")
        if part:
            self._check_free(part["track"], start, duration, ignore=None)
        self._put_clip(clip_id, source, track, start, duration, in_point, speed, managed=True)
        if extra:
            self.clips[clip_id]["streams"] = streams
        if part:
            self._put_clip(part["id"], source, part["track"], start, duration, in_point, speed, managed=True)
            self.clips[part["id"]]["partner_of"] = clip_id

    def _partner(self, clip_id: str) -> dict | None:
        return next((c for c in self.clips.values() if c.get("partner_of") == clip_id), None)

    def move_clip(self, clip_id: str, track: str, start: int) -> None:
        self._record("move_clip", clip_id=clip_id, track=track, start=start)
        self._require_open()
        clip = self._managed_clip(clip_id)
        part = self._partner(clip_id)
        self._check_free(track, start, clip["duration"], ignore=clip_id)
        if part:
            self._check_free(part["track"], start, clip["duration"], ignore=part["id"])
            part["start"] = start
        clip["track"], clip["start"] = track, start

    def trim_clip(self, clip_id: str, in_point: int, duration: int) -> None:
        self._record("trim_clip", clip_id=clip_id, in_point=in_point, duration=duration)
        self._require_open()
        clip = self._managed_clip(clip_id)
        if duration <= 0 or in_point < 0:
            raise BackendError(f"bad trim for {clip_id!r}: in={in_point}, duration={duration}")
        self._check_free(clip["track"], clip["start"], duration, ignore=clip_id)
        part = self._partner(clip_id)
        if part:
            self._check_free(part["track"], part["start"], duration, ignore=part["id"])
            part["in"], part["duration"] = in_point, duration
        clip["in"], clip["duration"] = in_point, duration

    def set_speed(self, clip_id: str, speed: float) -> None:
        self._record("set_speed", clip_id=clip_id, speed=speed)
        self._require_open()
        self._managed_clip(clip_id)["speed"] = float(speed)
        part = self._partner(clip_id)
        if part:
            part["speed"] = float(speed)

    def delete_clip(self, clip_id: str) -> None:
        self._record("delete_clip", clip_id=clip_id)
        self._require_open()
        self._managed_clip(clip_id)
        part = self._partner(clip_id)
        if part:
            del self.clips[part["id"]]
        del self.clips[clip_id]

    def set_animation(self, clip_id: str, animate: list, rect: str | None, rotation: str | None) -> None:
        self._record("set_animation", clip_id=clip_id, animate=animate, rect=rect, rotation=rotation)
        self._require_open()
        clip = self._managed_clip(clip_id)
        clip["animate"] = copy.deepcopy(animate) + volume_tracks(clip) + speed_tracks(clip)  # set_sound, set_remap
        clip["animation"] = {"rect": rect, "rotation": rotation} if animate else None

    def set_sound(self, clip_id: str, sound: dict) -> None:
        """Volume (dB), fades (frames) and the volume envelope track (``sound.sound_state``)."""
        self._record("set_sound", clip_id=clip_id, sound=sound)
        self._require_open()
        clip = self._managed_clip(clip_id)
        for key in SOUND_FIELDS:
            clip.pop(key, None)
            if key in sound:
                clip[key] = sound[key]
        clip["animate"] = motion_tracks(clip["animate"]) + ([copy.deepcopy(sound["envelope"])]
                                                            if sound.get("envelope") else []) + speed_tracks(clip)

    def set_remap(self, clip_id: str, remap: dict) -> None:
        """Time remap keys or a speed lane, and pitch (``remap.remap_state``); empty removes it."""
        self._record("set_remap", clip_id=clip_id, remap=remap)
        self._require_open()
        clip = self._managed_clip(clip_id)
        clip.pop("remap", None)
        clip.pop("pitch", None)
        clip["animate"] = [t for t in clip["animate"] if t.get("property") != "speed"]
        if remap.get("keys"):
            clip["remap"] = copy.deepcopy(remap["keys"])
        if remap.get("speed"):
            clip["animate"].append(copy.deepcopy(remap["speed"]))
        if remap.get("pitch"):
            clip["pitch"] = True
        clip["in"] = int(remap.get("in", 0)) if remap else clip["in"]

    def set_note(self, clip_id: str, note: dict | None) -> None:
        self._record("set_note", clip_id=clip_id, note=note)
        self._require_open()
        clip = self._managed_clip(clip_id)
        if note:
            clip["from"] = copy.deepcopy(note)
        else:
            clip.pop("from", None)

    def add_marker(self, frame: int, label: str, color: str) -> None:
        self._record("add_marker", frame=frame, label=label, color=color)
        self._require_open()
        if frame in self.markers:
            raise BackendError(f"a marker exists at frame {frame}")
        self.markers[frame] = {"at": frame, "label": label, "color": color, "managed": True}

    def delete_marker(self, frame: int) -> None:
        self._record("delete_marker", frame=frame)
        self._require_open()
        marker = self.markers.get(frame)
        if marker is None or not marker["managed"]:
            raise BackendError(f"no managed marker at frame {frame}")
        del self.markers[frame]

    # -- work done by hand in the UI (not part of the protocol) -----------------

    def add_manual_track(self, track_id: str, kind: str) -> None:
        self.tracks.append({"id": track_id, "kind": kind})

    def add_manual_clip(self, clip_id: str, source: str, track: str, start: int, duration: int,
                        in_point: int = 0, speed: float = 1.0) -> None:
        self._put_clip(clip_id, source, track, start, duration, in_point, speed, managed=False)

    def add_manual_marker(self, frame: int, label: str, color: str = "Purple") -> None:
        self.markers[frame] = {"at": frame, "label": label, "color": color, "managed": False}

    # -- internals -------------------------------------------------------------

    def _record(self, method: str, **kwargs: Any) -> None:
        self.calls.append((method, kwargs))

    def _open(self) -> bool:
        return bool(self.transactions) and self.transactions[-1]["state"] == "open"

    def _require_open(self) -> None:
        if not self._open():
            raise BackendError("no open transaction; call begin first")

    # effects: ``index`` counts the clip's managed effects; hand-made ones keep their place
    def _effects(self, clip_id: str) -> list[dict]:
        return self._managed_clip(clip_id).setdefault("effects", [])

    def _tidy(self, clip_id: str) -> None:
        if not self.clips[clip_id].get("effects"):
            self.clips[clip_id].pop("effects", None)

    def _place(self, stack: list[dict], effect: dict, index: int) -> None:
        managed = [i for i, e in enumerate(stack) if e.get("managed", True)]
        at = managed[index] if index < len(managed) else (managed[-1] + 1 if managed else len(stack))
        stack.insert(at, effect)

    def add_effect(self, clip_id: str, effect: dict, index: int) -> None:
        self._record("add_effect", clip_id=clip_id, effect=effect, index=index)
        self._require_open()
        stack = self._effects(clip_id)
        if any(e["id"] == effect["id"] for e in stack):
            raise BackendError(f"clip {clip_id!r} already has effect {effect['id']!r}")
        self._place(stack, copy.deepcopy(effect), index)

    def remove_effect(self, clip_id: str, effect_id: str) -> None:
        self._record("remove_effect", clip_id=clip_id, effect_id=effect_id)
        self._require_open()
        stack = self._effects(clip_id)
        if not any(e["id"] == effect_id and e.get("managed", True) for e in stack):
            raise BackendError(f"clip {clip_id!r} has no managed effect {effect_id!r}")
        stack[:] = [e for e in stack if e["id"] != effect_id]
        self._tidy(clip_id)

    def set_effect(self, clip_id: str, effect: dict) -> None:
        self._record("set_effect", clip_id=clip_id, effect=effect)
        self._require_open()
        stack = self._effects(clip_id)
        for i, e in enumerate(stack):
            if e["id"] == effect["id"] and e.get("managed", True):
                stack[i] = copy.deepcopy(effect)
                return
        raise BackendError(f"clip {clip_id!r} has no managed effect {effect['id']!r}")

    def move_effect(self, clip_id: str, effect_id: str, index: int) -> None:
        self._record("move_effect", clip_id=clip_id, effect_id=effect_id, index=index)
        self._require_open()
        stack = self._effects(clip_id)
        found = [e for e in stack if e["id"] == effect_id and e.get("managed", True)]
        if not found:
            raise BackendError(f"clip {clip_id!r} has no managed effect {effect_id!r}")
        stack.remove(found[0])
        self._place(stack, found[0], index)

    # mixes: stored on the later clip; the two clips keep meeting at the cut
    def add_mix(self, clip_id: str, previous_id: str, duration: int, type: str,
                options: dict | None = None) -> None:
        self._record("add_mix", clip_id=clip_id, previous_id=previous_id, duration=duration, type=type,
                     **({"options": options} if options else {}))
        self._require_open()
        b, a = self._managed_clip(clip_id), self.clips.get(previous_id)
        if a is None or a["track"] != b["track"] or a["start"] + a["duration"] != b["start"]:
            raise BackendError(f"{previous_id!r} does not end where {clip_id!r} starts on its track")
        if b.get("mix"):
            raise BackendError(f"clip {clip_id!r} already has a mix")
        b["mix"] = {"duration": int(duration), "type": type, **(options or {})}

    def set_mix(self, clip_id: str, duration: int, type: str, options: dict | None = None) -> None:
        self._record("set_mix", clip_id=clip_id, duration=duration, type=type,
                     **({"options": options} if options else {}))
        self._require_open()
        b = self._managed_clip(clip_id)
        if not b.get("mix"):
            raise BackendError(f"clip {clip_id!r} has no mix")
        b["mix"] = {"duration": int(duration), "type": type, **(options or {})}

    def remove_mix(self, clip_id: str) -> None:
        self._record("remove_mix", clip_id=clip_id)
        self._require_open()
        if self._managed_clip(clip_id).pop("mix", None) is None:
            raise BackendError(f"clip {clip_id!r} has no mix")

    def add_manual_effect(self, clip_id: str, effect_id: str, service: str) -> None:
        """An effect added by hand in the UI (unmanaged), at the end of the stack."""
        clip = self.clips[clip_id]
        clip.setdefault("effects", []).append({"id": effect_id, "effect": service, "params": {}, "animate": [],
                                               "enabled": True, "raw": True, "managed": False,
                                               "mlt": {"service": service, "kdenlive": service, "properties": {}}})

    def _managed_clip(self, clip_id: str) -> dict:
        clip = self.clips.get(clip_id)
        if clip is None:
            raise BackendError(f"no clip {clip_id!r}")
        if not clip["managed"]:
            raise BackendError(f"clip {clip_id!r} was made by hand and is not managed")
        return clip

    def _put_clip(self, clip_id: str, source: str, track: str, start: int, duration: int,
                  in_point: int, speed: float, managed: bool) -> None:
        if clip_id in self.clips:
            raise BackendError(f"clip {clip_id!r} exists")
        if not any(t["id"] == track for t in self.tracks):
            raise BackendError(f"no track {track!r}")
        if duration <= 0 or start < 0:
            raise BackendError(f"bad placement for {clip_id!r}: start={start}, duration={duration}")
        self._check_free(track, start, duration, ignore=None)
        self.clips[clip_id] = {"id": clip_id, "source": source, "track": track, "start": start,
                               "duration": duration, "in": in_point, "speed": float(speed),
                               "animate": [], "animation": None, "managed": managed}

    def _check_free(self, track: str, start: int, duration: int, ignore: str | None) -> None:
        if not any(t["id"] == track for t in self.tracks):
            raise BackendError(f"no track {track!r}")
        end = start + duration
        for other in self.clips.values():
            if other["id"] == ignore or other["track"] != track:
                continue
            if start < other["start"] + other["duration"] and other["start"] < end:
                raise BackendError(f"overlap on track {track!r}: [{start}, {end}) hits clip "
                                   f"{other['id']!r} [{other['start']}, {other['start'] + other['duration']})")
