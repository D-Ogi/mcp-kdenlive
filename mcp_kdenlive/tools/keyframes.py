"""Effect keyframe tools: get, add, remove, update keyframes on clip effects.

Supports two addressing modes:
  1. By effect index (effect_index=0 for first effect).
  2. By effect ID + parameter name (e.g. effect_id="volume", param_name="level").
"""

from __future__ import annotations

from mcp.server.fastmcp import Context


# MLT keyframe types in mlt_keyframe_type order: the position is the number sent over D-Bus. The names are
# the ones the fork's keyframe reads return (fork scripting contract 6). Kdenlive's "Smooth" is "smooth"
# (MLT smooth_natural); its "Smooth (deprecated)" is "smooth_loose".
KEYFRAME_TYPES = (
    "discrete", "linear", "smooth_loose", "smooth", "smooth_tight",
    "sinusoidal_in", "sinusoidal_out", "sinusoidal_in_out",
    "quadratic_in", "quadratic_out", "quadratic_in_out",
    "cubic_in", "cubic_out", "cubic_in_out",
    "quartic_in", "quartic_out", "quartic_in_out",
    "quintic_in", "quintic_out", "quintic_in_out",
    "exponential_in", "exponential_out", "exponential_in_out",
    "circular_in", "circular_out", "circular_in_out",
    "back_in", "back_out", "back_in_out",
    "elastic_in", "elastic_out", "elastic_in_out",
    "bounce_in", "bounce_out", "bounce_in_out",
)
_TYPE_MAP = {name: number for number, name in enumerate(KEYFRAME_TYPES)}
_TYPE_MAP.update({"smooth_natural": 3, "sine_in": 5, "sine_out": 6, "sine_in_out": 7})


def keyframe_type_number(name: str) -> int:
    """The MLT number of a keyframe type name; ValueError with the valid names for an unknown one."""
    key = name.strip().lower().replace("-", "_").replace(" ", "_")
    if key not in _TYPE_MAP:
        raise ValueError(f"unknown keyframe type {name!r}; use one of: {', '.join(KEYFRAME_TYPES)}")
    return _TYPE_MAP[key]


def register(mcp, helpers):

    @mcp.tool()
    def get_effect_keyframes(ctx: Context, clip_id: int,
                             effect_index: int = 0) -> str:
        """Get all keyframes for an effect on a timeline clip.

        Args:
            clip_id: Timeline clip ID.
            effect_index: 0-based index of the effect in the stack (default 0 = first effect).

        Returns a markdown table: frame | type | value
        """
        try:
            resolve = helpers.get_resolve(ctx)
            fps = helpers.get_fps(ctx)
            kfs = resolve._dbus.get_effect_keyframes(clip_id, effect_index)
            if not kfs:
                return f"No keyframes on clip {clip_id} effect #{effect_index} (effect may not exist or has no keyframes)."
            header = "| frame | timecode | type | value |"
            sep = "|-------|----------|------|-------|"
            lines = [header, sep]
            for kf in kfs:
                frame = kf.get("frame", "")
                kf_type = kf.get("type", "")
                value = kf.get("value", "")
                tc = helpers.format_tc(int(frame), fps) if frame != "" else ""
                lines.append(f"| {frame} | {tc} | {kf_type} | {value} |")
            return "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_effect_keyframe(ctx: Context, clip_id: int,
                            frame: int, value: float = 0.0,
                            effect_index: int = 0,
                            keyframe_type: str = "linear") -> str:
        """Add a keyframe to an effect on a timeline clip.

        Args:
            clip_id: Timeline clip ID.
            frame: Frame position (relative to clip start in the source).
            value: Normalized value 0.0–1.0 (maps to the effect's primary parameter range).
            effect_index: 0-based index of the effect in the stack (default 0).
            keyframe_type: Interpolation: "linear", "discrete", "smooth", "smooth_tight",
                "smooth_loose", or <ease>_in / <ease>_out / <ease>_in_out with <ease> one of
                sinusoidal, quadratic, cubic, quartic, quintic, exponential, circular,
                back, elastic, bounce (e.g. "cubic_in_out"). The keyframe reads return these names.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            kf_type_int = keyframe_type_number(keyframe_type)
            ok = resolve._dbus.add_effect_keyframe(
                clip_id, effect_index, frame, value, kf_type_int)
            if not ok:
                return f"ERROR: Could not add keyframe at frame {frame} on clip {clip_id} effect #{effect_index}"
            return f"Added {keyframe_type} keyframe at frame {frame} (value={value:.3f}) on clip {clip_id} effect #{effect_index}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def remove_effect_keyframe(ctx: Context, clip_id: int,
                               frame: int,
                               effect_index: int = 0) -> str:
        """Remove a keyframe from an effect on a timeline clip.

        Args:
            clip_id: Timeline clip ID.
            frame: Frame position of the keyframe to remove.
            effect_index: 0-based index of the effect in the stack (default 0).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.remove_effect_keyframe(clip_id, effect_index, frame)
            if not ok:
                return f"ERROR: Could not remove keyframe at frame {frame} on clip {clip_id} effect #{effect_index}"
            return f"Removed keyframe at frame {frame} from clip {clip_id} effect #{effect_index}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def update_effect_keyframe(ctx: Context, clip_id: int,
                               old_frame: int, new_frame: int,
                               value: float = -1.0,
                               effect_index: int = 0) -> str:
        """Move a keyframe and/or update its value.

        Args:
            clip_id: Timeline clip ID.
            old_frame: Current frame position of the keyframe.
            new_frame: New frame position (same as old_frame to only update value).
            value: New normalized value 0.0–1.0 (-1 to keep existing value).
            effect_index: 0-based index of the effect in the stack (default 0).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.update_effect_keyframe(
                clip_id, effect_index, old_frame, new_frame, value)
            if not ok:
                return f"ERROR: Could not update keyframe at frame {old_frame} on clip {clip_id} effect #{effect_index}"
            parts = []
            if old_frame != new_frame:
                parts.append(f"moved {old_frame}→{new_frame}")
            if value >= 0:
                parts.append(f"value={value:.3f}")
            detail = ", ".join(parts) if parts else "no changes"
            return f"Updated keyframe on clip {clip_id} effect #{effect_index}: {detail}"
        except Exception as e:
            return f"ERROR: {e}"

    # ── Parameter-name-based keyframe tools ──────────────────────────

    @mcp.tool()
    def get_effect_keyframes_by_param(ctx: Context, clip_id: int,
                                      effect_id: str, param_name: str = "") -> str:
        """Get keyframes for a specific parameter of a named effect.

        Use this when you know the effect ID (e.g. "volume", "qtblend",
        "brightness") and want keyframes for a specific parameter.

        Args:
            clip_id: Timeline clip ID.
            effect_id: Effect asset ID (e.g. "brightness", "qtblend").
            param_name: Parameter name (e.g. "opacity", "level"). Empty = primary parameter.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            fps = helpers.get_fps(ctx)
            kfs = resolve._dbus.get_effect_keyframes_by_param(
                clip_id, effect_id, param_name)
            if not kfs:
                return f"No keyframes for {effect_id}.{param_name or '(primary)'} on clip {clip_id}"
            header = "| frame | timecode | type | value |"
            sep = "|-------|----------|------|-------|"
            lines = [header, sep]
            for kf in kfs:
                frame = kf.get("frame", "")
                kf_type = kf.get("type", "")
                value = kf.get("value", "")
                tc = helpers.format_tc(int(frame), fps) if frame != "" else ""
                lines.append(f"| {frame} | {tc} | {kf_type} | {value} |")
            return "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_effect_keyframe_by_param(ctx: Context, clip_id: int,
                                      effect_id: str, param_name: str,
                                      frame: int, value: str = "",
                                      keyframe_type: str = "linear") -> str:
        """Add a keyframe to a specific parameter of a named effect.

        Args:
            clip_id: Timeline clip ID.
            effect_id: Effect asset ID (e.g. "brightness").
            param_name: Parameter name (e.g. "opacity").
            frame: Frame position.
            value: Parameter value as string (format depends on effect).
            keyframe_type: Interpolation, as in add_effect_keyframe ("linear", "cubic_in_out", ...).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            kf_type_int = keyframe_type_number(keyframe_type)
            ok = resolve._dbus.add_effect_keyframe_by_param(
                clip_id, effect_id, param_name, frame, value, kf_type_int)
            if not ok:
                return f"ERROR: Could not add keyframe at frame {frame} for {effect_id}.{param_name}"
            return f"Added {keyframe_type} keyframe at frame {frame} for {effect_id}.{param_name}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def remove_effect_keyframe_by_param(ctx: Context, clip_id: int,
                                         effect_id: str, param_name: str,
                                         frame: int) -> str:
        """Remove a keyframe from a specific parameter of a named effect.

        Args:
            clip_id: Timeline clip ID.
            effect_id: Effect asset ID.
            param_name: Parameter name.
            frame: Frame position of the keyframe to remove.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.remove_effect_keyframe_by_param(
                clip_id, effect_id, param_name, frame)
            if not ok:
                return f"ERROR: Could not remove keyframe at frame {frame} from {effect_id}.{param_name}"
            return f"Removed keyframe at frame {frame} from {effect_id}.{param_name}"
        except Exception as e:
            return f"ERROR: {e}"

    # ── Clip Transform Keyframe tools ────────────────────────────────

    @mcp.tool()
    def get_clip_transform_keyframes(ctx: Context, clip_id: int) -> str:
        """Get transform keyframes (position, size, opacity) from a clip.

        Args:
            clip_id: Timeline clip ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            kfs = resolve._dbus.get_clip_transform_keyframes(clip_id)
            if not kfs:
                return f"No transform keyframes on clip {clip_id}"
            lines = ["| frame | value |", "|-------|-------|"]
            for kf in kfs:
                lines.append(f"| {kf.get('frame', '?')} | {kf.get('value', '?')} |")
            return f"{len(kfs)} keyframe(s):\n\n" + "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_clip_transform(ctx: Context, clip_id: int, frame: int,
                           x: int, y: int, width: int, height: int,
                           opacity: float = 1.0) -> str:
        """Set a transform keyframe on a clip (position + size + opacity via qtblend).

        Args:
            clip_id: Timeline clip ID.
            frame: Frame position for keyframe.
            x: X position in pixels.
            y: Y position in pixels.
            width: Width in pixels.
            height: Height in pixels.
            opacity: Opacity 0.0-1.0 (default 1.0).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_clip_transform(clip_id, frame, x, y, width, height, opacity)
            if not ok:
                return f"ERROR: Could not set transform on clip {clip_id}"
            return f"Transform keyframe set on clip {clip_id} at frame {frame}: ({x},{y}) {width}x{height} opacity={opacity:.0%}"
        except Exception as e:
            return f"ERROR: {e}"
