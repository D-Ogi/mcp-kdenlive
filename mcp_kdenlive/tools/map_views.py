"""Map View preset tools: save, apply, list, delete camera position presets."""

from __future__ import annotations

import json
import os
from datetime import datetime

from mcp.server.fastmcp import Context

# Map camera parameters stored in each preset
_MAP_PARAMS = ("center_lat", "center_lon", "zoom", "bearing", "pitch")

_VIEWS_FILENAME = "map_views.json"


def _get_views_path(resolve) -> str:
    """Return the path to the map_views.json file in the project directory."""
    try:
        proj_path = resolve._dbus.get_project_path()
        if proj_path:
            return os.path.join(os.path.dirname(proj_path), _VIEWS_FILENAME)
    except Exception:
        pass
    # Fallback to current working directory
    return os.path.join(os.getcwd(), _VIEWS_FILENAME)


def _load_views(path: str) -> dict:
    """Load views from JSON file, returning empty structure if missing."""
    if not os.path.isfile(path):
        return {"views": {}}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or "views" not in data:
            return {"views": {}}
        return data
    except (json.JSONDecodeError, OSError):
        return {"views": {}}


def _save_views(path: str, data: dict) -> None:
    """Write views dict to JSON file."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def register(mcp, helpers):

    @mcp.tool()
    def save_map_view(ctx: Context, name: str, clip_id: int,
                      description: str = "") -> str:
        """Save current map camera state as a named preset.

        Reads center_lat, center_lon, zoom, bearing, pitch from the mapclip
        effect on the given clip and stores them in a JSON file alongside the
        project file.

        Args:
            name: Preset name (e.g. "Warsaw Overview").
            clip_id: Timeline clip ID with the mapclip effect.
            description: Optional human-readable description.
        """
        try:
            resolve = helpers.get_resolve(ctx)

            # Read current map parameters from the clip
            view = {}
            for param in _MAP_PARAMS:
                val = resolve._dbus.get_effect_param(clip_id, "mapclip", param)
                if val is None or val == "":
                    return f"ERROR: Could not read '{param}' from mapclip effect on clip {clip_id}. Is there a mapclip effect on this clip?"
                try:
                    view[param] = float(val)
                except (ValueError, TypeError):
                    return f"ERROR: Non-numeric value for '{param}': {val!r}"

            view["description"] = description
            view["created"] = datetime.now().isoformat(timespec="seconds")

            # Load existing file, update, save
            views_path = _get_views_path(resolve)
            data = _load_views(views_path)
            data["views"][name] = view
            _save_views(views_path, data)

            return (f"Saved map view '{name}': lat={view['center_lat']}, "
                    f"lon={view['center_lon']}, zoom={view['zoom']}, "
                    f"bearing={view['bearing']}, pitch={view['pitch']} "
                    f"→ {views_path}")
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def apply_map_view(ctx: Context, clip_id: int, name: str,
                       animate_seconds: float = 0.0) -> str:
        """Apply a saved map view preset to a clip's mapclip effect.

        With animate_seconds=0 the values are set instantly. With a positive
        value, keyframes are created at the current playhead (current values)
        and at playhead + duration (preset values) for smooth interpolation.

        Args:
            clip_id: Timeline clip ID with the mapclip effect.
            name: Name of the saved map view preset.
            animate_seconds: Transition duration in seconds (0 = instant).
        """
        try:
            resolve = helpers.get_resolve(ctx)

            # Load preset
            views_path = _get_views_path(resolve)
            data = _load_views(views_path)
            if name not in data["views"]:
                available = ", ".join(data["views"].keys()) if data["views"] else "(none)"
                return f"ERROR: Map view '{name}' not found. Available: {available}"
            preset = data["views"][name]

            if animate_seconds <= 0:
                # Instant: set params directly
                for param in _MAP_PARAMS:
                    val = str(preset[param])
                    ok = resolve._dbus.set_effect_param(
                        clip_id, "mapclip", param, val)
                    if not ok:
                        return f"ERROR: Could not set '{param}' on clip {clip_id}"
                return (f"Applied map view '{name}' to clip {clip_id}: "
                        f"lat={preset['center_lat']}, lon={preset['center_lon']}, "
                        f"zoom={preset['zoom']}")
            else:
                # Animated: create keyframes from current → target
                fps = helpers.get_fps(ctx)
                position = int(resolve._dbus.get_position())
                start_frame = position
                end_frame = position + int(animate_seconds * fps)

                for param in _MAP_PARAMS:
                    # Read current value for start keyframe
                    current_val = resolve._dbus.get_effect_param(
                        clip_id, "mapclip", param)
                    if current_val is None or current_val == "":
                        return f"ERROR: Could not read current '{param}' from clip {clip_id}"
                    current_str = str(current_val)
                    target_str = str(preset[param])

                    # Add start keyframe (current value)
                    ok = resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", param,
                        start_frame, current_str, -1)
                    if not ok:
                        return f"ERROR: Could not add start keyframe for '{param}' at frame {start_frame}"

                    # Add end keyframe (preset value)
                    ok = resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", param,
                        end_frame, target_str, -1)
                    if not ok:
                        return f"ERROR: Could not add end keyframe for '{param}' at frame {end_frame}"

                return (f"Animated map view '{name}' on clip {clip_id}: "
                        f"frames {start_frame}→{end_frame} "
                        f"({animate_seconds}s at {fps}fps)")
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def list_map_views(ctx: Context) -> str:
        """List all saved map view presets.

        Returns a markdown table of all presets with their coordinates.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            views_path = _get_views_path(resolve)
            data = _load_views(views_path)

            if not data["views"]:
                return "No map views saved. Use save_map_view to create one."

            header = "| name | lat | lon | zoom | bearing | pitch | description |"
            sep = "|------|-----|-----|------|---------|-------|-------------|"
            lines = [header, sep]
            for vname, v in sorted(data["views"].items()):
                lines.append(
                    f"| {vname} "
                    f"| {v.get('center_lat', '')} "
                    f"| {v.get('center_lon', '')} "
                    f"| {v.get('zoom', '')} "
                    f"| {v.get('bearing', '')} "
                    f"| {v.get('pitch', '')} "
                    f"| {v.get('description', '')} |"
                )

            return f"{len(data['views'])} map view(s):\n\n" + "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def delete_map_view(ctx: Context, name: str) -> str:
        """Delete a named map view preset.

        Args:
            name: Name of the map view preset to delete.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            views_path = _get_views_path(resolve)
            data = _load_views(views_path)

            if name not in data["views"]:
                available = ", ".join(data["views"].keys()) if data["views"] else "(none)"
                return f"ERROR: Map view '{name}' not found. Available: {available}"

            del data["views"][name]
            _save_views(views_path, data)
            return f"Deleted map view '{name}'. {len(data['views'])} view(s) remaining."
        except Exception as e:
            return f"ERROR: {e}"
