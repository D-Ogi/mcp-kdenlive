"""What this machine and this Kdenlive can do, before an agent plans an edit.

``capabilities(backend=None)`` reports the MLT version and melt path, Kdenlive (when a backend with
a client is passed), which friendly effects exist (MLT filters, and Kdenlive effect ids when
connected), whether ``placebo.shader`` is there (shaders), the fonts found, the wipe luma files,
and the client methods missing for features, each with what the gap disables. It works without
Kdenlive running.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CLIENT_METHODS: dict[str, tuple[bool, str]] = {
    # name: (required, what a missing one disables)
    "get_all_tracks_info": (True, "reading the timeline (describe, apply)"),
    "get_clips_on_track": (True, "reading the timeline (describe, apply)"),
    "get_timeline_clip_info": (True, "reading the timeline (describe, apply)"),
    "get_all_clip_ids": (True, "checking that a clip id still exists"),
    "get_project_fps": (True, "reading the project frame rate"),
    "get_project_resolution_width": (True, "reading the frame size"),
    "get_project_resolution_height": (True, "reading the frame size"),
    "import_media": (True, "adding sources to the bin"),
    "insert_clip": (True, "placing clips"),
    "move_clip": (True, "moving clips"),
    "resize_clip": (True, "trimming clips"),
    "delete_timeline_clip": (True, "removing clips"),
    "add_track": (True, "adding tracks"),
    "undo": (True, "rollback after a failed apply and undo_last_apply"),
    "get_clip_note": (True, "clip identity through clip notes"),
    "set_clip_note": (True, "clip identity through clip notes"),
    "get_project_property": (True, "managed markers"),
    "set_project_property": (True, "managed markers"),
    "get_guides": (True, "markers"),
    "add_guide": (True, "markers"),
    "delete_guide": (True, "markers"),
    "add_clip_effect": (True, "effects and animate"),
    "remove_clip_effect": (True, "removing effects"),
    "set_effect_param": (True, "effect parameters and animate"),
    "get_effect_param": (True, "reading animate back"),
    "get_clip_effects": (True, "reading effects back"),
    "set_clip_speed": (True, "speed"),
    "set_clip_volume": (True, "volume and envelopes"),
    "set_audio_fade": (True, "sound fades"),
    "add_mix": (True, "mixes"),
    "remove_mix": (True, "removing mixes"),
    "set_mix_duration": (True, "changing a mix's length"),
    "get_project_path": (False, "the sidecar file (identity falls back to clip notes)"),
    "get_track_name": (False, "track names in describe"),
    "get_group_info": (False, "reading grouped sound parts"),
    "get_clip_effect_ids": (False, "telling two effects of the same kind apart (names are used instead)"),
    "get_mix_params": (False, "reading mixes back (describe shows no mix, so apply re-adds it)"),
    "batch": (False, "one round trip per describe level and per apply (scriptBatch, scripting 3); without it "
                     "every call is its own round trip (about 31 ms each)"),
    "get_version": (False, "the Kdenlive, MLT and scripting versions in capabilities, and choosing the batch "
                           "transport"),
    "create_color_clip": (False, "colour clips (color:#rrggbb, generator bases) as Kdenlive colour clips; without it "
                                 "they are PNG pictures of the colour in the work folder"),
    "add_mix_of_type": (False, "wipes (only dissolves are made)"),
    "set_mix_param": (False, "wipes, their softness and invert, and changing a mix's type"),
    "begin_undo_group": (False, "one undo step per apply (undo counts steps instead)"),
    "end_undo_group": (False, "one undo step per apply (undo counts steps instead)"),
    "undo_status": (False, "exact undo step counting (calls are counted instead)"),
    "get_undo_state": (False, "proof that undo_last_apply undoes its own step (without it, the step is not checked)"),
    "install_effect": (False, "library generators as Kdenlive effects gen.<name> with controls in the effect panel "
                              "(without it they are placebo.shader effects that read the .hook file)"),
    "enable_time_remap": (False, "speed ramps (remap keys and speed lanes; refused without it)"),
    "set_time_remap": (False, "speed ramps (remap keys and speed lanes; refused without it)"),
    "get_time_remap": (False, "reading a time map back"),
    "render": (False, "the render tool (Kdenlive's own queue, no window; scripting contract 5)"),
    "wait_for_render": (False, "render and preflight waiting for a Kdenlive render job"),
    "get_render_jobs": (False, "get_render_jobs and preflight waiting for a Kdenlive render job"),
    "get_available_effects": (False, "checking effect ids against Kdenlive"),
}
"""Every client method ``KdenliveBackend`` calls; a test keeps this table complete."""


@dataclass
class Capabilities:
    melt: str
    mlt_version: str | None
    kdenlive: str | None
    effects: dict[str, bool]
    """Friendly effect name: True when its MLT filter (and, when connected, its Kdenlive id) exists."""
    shaders: bool
    fonts: int
    font_families: list[str]
    lumas_dir: str | None
    lumas: dict[str, bool]
    missing_methods: dict[str, str] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    work_dir: str | None = None
    """The toolset's own folder for melt's files (``melt_paths.work_dir``); None when it cannot be made."""
    versions: dict = field(default_factory=dict)
    """``client.get_version()`` when connected: kdenlive, mlt, qt, scripting (the script API revision)."""

    def text(self) -> str:
        lines = [f"melt: {self.melt} (MLT {self.mlt_version or 'not found'})",
                 f"Kdenlive: {self.kdenlive or 'not connected'}"]
        have = [k for k, v in self.effects.items() if v]
        lack = [k for k, v in self.effects.items() if not v]
        lines.append(f"effects: {len(have)} of {len(self.effects)}" + (f"; missing: {', '.join(lack)}" if lack else ""))
        lines.append("shaders (placebo.shader): " + ("yes" if self.shaders else "NO, shader effects and generators "
                                                     "will not draw"))
        lines.append(f"fonts: {self.fonts} faces, {len(self.font_families)} families")
        wl = [k for k, v in self.lumas.items() if not v]
        lines.append(f"wipe lumas: {self.lumas_dir or 'folder not found'}; "
                     + (f"{len(self.lumas) - len(wl)} of {len(self.lumas)}" + (f", missing {', '.join(wl)}" if wl else "")))
        lines.append(f"work folder: {self.work_dir or 'NONE: set MCP_KDENLIVE_WORK_DIR to an ASCII folder'}")
        for name, what in self.missing_methods.items():
            lines.append(f"client has no {name}: {what}")
        lines += self.notes
        return "\n".join(lines)


_FILTERS: dict[str, set[str]] = {}


def melt_filters(melt: str | Path | None = None) -> set[str]:
    """MLT filter names (``melt -query filters``), cached per melt path."""
    from ..vector.render import _melt
    exe = str(_melt(melt))
    if exe not in _FILTERS:
        r = subprocess.run([exe, "-query", "filters"], capture_output=True, text=True, timeout=60)
        _FILTERS[exe] = {m.group(1) for m in re.finditer(r"^\s+- (\S+)\s*$", r.stdout + r.stderr, re.M)}
    return _FILTERS[exe]


def mlt_version(melt: str | Path | None = None) -> str | None:
    from ..vector.render import _melt
    try:
        r = subprocess.run([str(_melt(melt)), "-version"], capture_output=True, text=True, timeout=30)
    except OSError:
        return None
    m = re.search(r"melt(?:\.exe)?\s+(\d+\.\d+\.\d+)", r.stdout + r.stderr)
    return m.group(1) if m else None


def missing_client_methods(client: Any) -> dict[str, str]:
    """Methods of ``CLIENT_METHODS`` the client lacks: name -> what is disabled (required ones say so)."""
    out = {}
    for name, (required, what) in CLIENT_METHODS.items():
        if not callable(getattr(client, name, None)):
            out[name] = ("REQUIRED, " if required else "") + what
    return out


def capabilities(backend: Any = None, melt: str | Path | None = None) -> Capabilities:
    """See the module docstring. ``backend``: a ``KdenliveBackend`` (connected) or None."""
    from ..edit.effects import EFFECTS, SHADER
    from ..edit.kdenlive_backend import KdenliveBackend
    from ..edit.mixes import LUMA_WIPES
    from ..text import installed_faces
    from ..vector.render import _melt
    notes: list[str] = []
    exe = _melt(melt)
    version = mlt_version(exe) if exe.exists() else None
    filters = melt_filters(exe) if exe.exists() else set()
    if not exe.exists():
        notes.append(f"melt not found at {exe}: set MELT_BIN; previews, shaders and render checks need it")
    client = getattr(backend, "client", None)
    kdenlive, kd_effects, versions = None, None, {}
    if client is not None:
        kdenlive = "connected (the client has no version call)"
        if callable(getattr(client, "get_version", None)):
            try:
                versions = dict(client.get_version() or {})
            except Exception as exc:  # noqa: BLE001 - a dead connection: report it, keep the rest
                notes.append(f"get_version failed: {exc}")
            if versions.get("error"):
                notes.append(f"get_version: {versions['error']} (an older Kdenlive build: scripting 1)")
            if versions.get("kdenlive"):
                kdenlive = (f"{versions['kdenlive']} (MLT {versions.get('mlt', '?')}, Qt {versions.get('qt', '?')}, "
                            f"scripting {versions.get('scripting', '?')})")
            elif versions:
                kdenlive = f"connected (scripting {versions.get('scripting', '?')})"
        if callable(getattr(client, "get_available_effects", None)):
            try:
                kd_effects = {str(e.get("id")) for e in client.get_available_effects() or [] if isinstance(e, dict)}
            except Exception as exc:  # noqa: BLE001 - a dead connection: report it, keep the rest
                notes.append(f"get_available_effects failed: {exc}")
    effects = {}
    for name, s in EFFECTS.items():
        ok = s.service in filters
        if kd_effects:
            ok = ok and s.kdenlive in kd_effects
        effects[name] = ok
    faces = installed_faces()
    from ..edit.backend import BackendError
    try:
        lumas_dir = (backend if isinstance(backend, KdenliveBackend) else KdenliveBackend(None)).lumas_dir()
    except BackendError as exc:
        lumas_dir = None
        notes.append(f"wipes: {exc}")
    lumas = {w: (lumas_dir / f"{w}.pgm").is_file() if lumas_dir else False for w in LUMA_WIPES}
    return Capabilities(str(exe), version, kdenlive, effects, SHADER in filters, len(faces),
                        sorted({f.family for f in faces}), str(lumas_dir) if lumas_dir and lumas_dir.is_dir() else None,
                        lumas, missing_client_methods(client) if client is not None else {}, notes, _work(),
                        versions)


def _work() -> str | None:
    from ..melt_paths import work_dir
    try:
        return str(work_dir())
    except OSError:
        return None


__all__ = ["CLIENT_METHODS", "Capabilities", "capabilities", "melt_filters", "missing_client_methods", "mlt_version"]
