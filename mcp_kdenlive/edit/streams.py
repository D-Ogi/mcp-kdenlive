"""Picture and sound of one source: the ``streams`` field and the grouped sound part.

Rules implemented here (the same in ``MemoryBackend``, ``KdenliveBackend`` and the fake
client in the tests):

- ``streams`` is ``both`` (default), ``video`` (picture only) or ``audio`` (sound only).
  ``video`` belongs on a video track and ``audio`` on an audio track (``validate``).
- A clip with ``streams: both`` on a video track whose source has sound also gets a grouped
  sound part on the mirror audio track, as Kdenlive does (``requestClipInsertion``). The
  mirror of the k-th video track (bottom first) is the k-th audio track counted from the
  last listed one, because the audio track listed last is the one next to the video tracks.
- With no mirror track: if the sequence has no audio track, only the picture goes in; if it
  has audio tracks, the insert fails (``no_partner_track``).
- The sound part has the clip's start, duration, in point and speed, id ``<clip>.audio``
  and ``partner_of: <clip>``. It is in ``describe`` output; ``normalize`` and ``validate``
  drop it, because it is derived from its clip.
- ``partner_problems`` reports, before anything is applied, a sound part whose range is
  taken (``partner_overlap``), naming both clips.
"""

from __future__ import annotations

from typing import Callable

from .spec import Problem

PARTNER_SUFFIX = ".audio"


def mirror_track(tracks: list[dict], video_track: str) -> str | None:
    """Audio track that receives the sound of a clip on ``video_track``, or None."""
    videos = [t["id"] for t in tracks if t["kind"] == "video"]
    audios = [t["id"] for t in tracks if t["kind"] == "audio"]
    if video_track not in videos:
        return None
    k = videos.index(video_track)
    return audios[-1 - k] if k < len(audios) else None


def partner_of(clip: dict, tracks: list[dict], has_audio: Callable[[str], bool]) -> dict | str | None:
    """The sound part of ``clip`` (canonical dict), ``"missing_track"`` when it cannot be
    placed, or None when the clip has no sound part."""
    kinds = {t["id"]: t["kind"] for t in tracks}
    if (not clip.get("managed", True) or clip.get("streams", "both") != "both" or "partner_of" in clip
            or kinds.get(clip["track"]) != "video" or not has_audio(clip["source"])):
        return None
    track = mirror_track(tracks, clip["track"])
    if track is None:
        return "missing_track" if any(k == "audio" for k in kinds.values()) else None
    return {"id": clip["id"] + PARTNER_SUFFIX, "source": clip["source"], "track": track, "start": clip["start"],
            "duration": clip["duration"], "in": clip["in"], "speed": clip["speed"], "animate": [],
            "animation": None, "managed": True, "partner_of": clip["id"]}


def partner_problems(wanted: dict, has_audio: Callable[[str], bool], current: dict | None = None) -> list[Problem]:
    """Sound parts of ``wanted`` (canonical) that cannot be placed. ``current`` adds hand-made clips."""
    problems: list[Problem] = []
    others = [c for c in wanted["clips"] if "partner_of" not in c]
    if current is not None:
        others += [c for c in current["clips"] if not c["managed"]]
    parts = []
    for c in wanted["clips"]:
        part = partner_of(c, wanted["tracks"], has_audio)
        if part == "missing_track":
            problems.append(Problem(
                "no_partner_track", f"clip '{c['id']}'",
                f"the source of '{c['id']}' has sound, and video track '{c['track']}' has no matching audio track",
                f"Set \"streams\": \"video\" on '{c['id']}', or add one more audio track to the spec."))
        elif part:
            parts.append(part)
    for i, p in enumerate(parts):
        end = p["start"] + p["duration"]
        hit = next((o for o in others + parts[:i] if o["track"] == p["track"]
                    and p["start"] < o["start"] + o["duration"] and o["start"] < end), None)
        if hit is None:
            continue
        name = hit.get("partner_of", hit["id"])
        what = f"the sound of '{name}'" if "partner_of" in hit else f"'{name}'"
        problems.append(Problem(
            "partner_overlap", f"clip '{p['partner_of']}'",
            f"the sound of '{p['partner_of']}' goes to audio track '{p['track']}' at frames {p['start']}-{end - 1}, "
            f"where {what} is",
            f"Set \"streams\": \"video\" on '{p['partner_of']}' to leave its sound out, or move {what} to another "
            f"audio track."))
    return problems
