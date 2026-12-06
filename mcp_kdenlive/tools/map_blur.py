"""Map motion blur tools: add directional blur to simulate camera movement."""

from __future__ import annotations

import math

from mcp.server.fastmcp import Context


def register(mcp, helpers):

    @mcp.tool()
    def add_map_motion_blur(ctx: Context, clip_id: int,
                            radius: int = 5,
                            angle: float = 0.0) -> str:
        """Add directional motion blur to a map clip for cinematic camera pans.

        Chains an avfilter.dblur effect after the mapclip effect.
        Adjust radius (blur strength) and angle (blur direction) to match
        the camera movement. Higher radius = more blur.

        Tips:
        - Horizontal pan (east/west): angle=0 or angle=180
        - Vertical pan (north/south): angle=90 or angle=270
        - For fast camera flights, use radius 8-15
        - For subtle motion blur, use radius 3-5

        Args:
            clip_id: Timeline clip ID with a mapclip effect.
            radius: Blur radius in pixels (0-50, default 5). Higher = more blur.
            angle: Blur direction in degrees (0-360, default 0 = horizontal).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            radius = max(0, min(50, radius))
            angle = angle % 360
            ok = resolve._dbus.add_clip_effect(clip_id, "avfilter.dblur", {
                "av.radius": str(radius),
                "av.angle": str(angle),
            })
            if not ok:
                return f"ERROR: Could not add motion blur to clip {clip_id}"
            return (f"Added motion blur to clip {clip_id}: "
                    f"radius={radius}, angle={angle:.0f}deg")
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def auto_map_motion_blur(ctx: Context, clip_id: int,
                             strength: float = 1.0) -> str:
        """Automatically add motion blur based on map camera movement.

        Reads the mapclip effect keyframes for center_lat, center_lon, and zoom,
        computes camera velocity between keyframes, and creates keyframed
        directional blur with radius proportional to velocity.

        The blur angle follows the camera pan direction, and the radius
        increases during fast movements and drops to zero when the camera
        is still.

        Args:
            clip_id: Timeline clip ID with a mapclip effect.
            strength: Blur strength multiplier (default 1.0). Use 0.5 for
                subtle blur, 2.0 for dramatic effect.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            fps = helpers.get_fps(ctx)

            # Read lat/lon keyframes from the mapclip effect
            lat_kfs = resolve._dbus.get_effect_keyframes_by_param(
                clip_id, "mapclip", "center_lat")
            lon_kfs = resolve._dbus.get_effect_keyframes_by_param(
                clip_id, "mapclip", "center_lon")

            if not lat_kfs or not lon_kfs:
                return ("ERROR: No camera keyframes found on mapclip effect. "
                        "Add lat/lon keyframes first, or use add_map_motion_blur "
                        "for manual blur.")

            # Build frame→value maps
            lat_map = {}
            for kf in lat_kfs:
                f = int(kf.get("frame", 0))
                v = float(kf.get("value", 0))
                lat_map[f] = v

            lon_map = {}
            for kf in lon_kfs:
                f = int(kf.get("frame", 0))
                v = float(kf.get("value", 0))
                lon_map[f] = v

            # Merge frame positions
            all_frames = sorted(set(lat_map.keys()) | set(lon_map.keys()))

            if len(all_frames) < 2:
                return ("ERROR: Need at least 2 camera keyframes to compute "
                        "motion blur. Add more keyframes.")

            # Add the directional blur effect first
            ok = resolve._dbus.add_clip_effect(clip_id, "avfilter.dblur", {
                "av.radius": "0",
                "av.angle": "0",
            })
            if not ok:
                return f"ERROR: Could not add directional blur to clip {clip_id}"

            # Compute velocity between consecutive keyframes and create blur keyframes
            blur_keyframes = []
            for i in range(len(all_frames)):
                frame = all_frames[i]
                lat = lat_map.get(frame, lat_map.get(
                    min(lat_map.keys(), key=lambda k: abs(k - frame)), 0))
                lon = lon_map.get(frame, lon_map.get(
                    min(lon_map.keys(), key=lambda k: abs(k - frame)), 0))

                if i == 0:
                    # First keyframe: compute velocity to next
                    next_frame = all_frames[1]
                    next_lat = lat_map.get(next_frame, lat)
                    next_lon = lon_map.get(next_frame, lon)
                    dt = max(1, next_frame - frame)
                elif i == len(all_frames) - 1:
                    # Last keyframe: compute velocity from previous
                    prev_frame = all_frames[i - 1]
                    prev_lat = lat_map.get(prev_frame, lat)
                    prev_lon = lon_map.get(prev_frame, lon)
                    dt = max(1, frame - prev_frame)
                    next_lat = lat
                    next_lon = lon
                    lat = prev_lat
                    lon = prev_lon
                else:
                    # Middle keyframe: average velocity
                    prev_frame = all_frames[i - 1]
                    next_frame = all_frames[i + 1]
                    prev_lat = lat_map.get(prev_frame, lat)
                    prev_lon = lon_map.get(prev_frame, lon)
                    next_lat = lat_map.get(next_frame, lat)
                    next_lon = lon_map.get(next_frame, lon)
                    dt = max(1, next_frame - prev_frame)

                dlat = next_lat - lat if i == 0 else (next_lat - prev_lat)
                dlon = next_lon - lon if i == 0 else (next_lon - prev_lon)

                # Velocity in degrees per frame
                vel = math.sqrt(dlat ** 2 + dlon ** 2) / dt

                # Map velocity to blur radius (empirical scaling)
                # 0.1 deg/frame ≈ fast pan → radius ~10
                radius = min(30, vel * 100 * strength)
                radius = round(radius, 1)

                # Blur angle from movement direction
                angle = math.degrees(math.atan2(-dlat, dlon)) % 360

                blur_keyframes.append({
                    "frame": all_frames[i],
                    "radius": radius,
                    "angle": round(angle, 1),
                })

            # Apply blur keyframes
            for bkf in blur_keyframes:
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "avfilter.dblur", "av.radius",
                    bkf["frame"], str(bkf["radius"]), -1)
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "avfilter.dblur", "av.angle",
                    bkf["frame"], str(bkf["angle"]), -1)

            parts = []
            for bkf in blur_keyframes:
                parts.append(
                    f"  frame {bkf['frame']}: radius={bkf['radius']}, "
                    f"angle={bkf['angle']}deg")
            detail = "\n".join(parts)
            return (f"Added auto motion blur to clip {clip_id} "
                    f"({len(blur_keyframes)} keyframes, strength={strength}):\n"
                    f"{detail}")

        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def remove_map_motion_blur(ctx: Context, clip_id: int) -> str:
        """Remove motion blur effect from a map clip.

        Args:
            clip_id: Timeline clip ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.remove_clip_effect(clip_id, "avfilter.dblur")
            if not ok:
                return f"ERROR: No directional blur found on clip {clip_id}"
            return f"Removed motion blur from clip {clip_id}"
        except Exception as e:
            return f"ERROR: {e}"
