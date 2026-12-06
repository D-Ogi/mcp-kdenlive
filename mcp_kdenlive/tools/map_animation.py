"""Map animation tools: animated camera flights between countries/features."""

from __future__ import annotations

from mcp.server.fastmcp import Context

from mcp_kdenlive.tools.geo_utils import (
    get_feature_bbox,
    get_feature_center,
    bbox_to_zoom,
    compute_flight_arc,
    list_available_countries,
)


def register(mcp, helpers):

    @mcp.tool()
    def animate_map_to_feature(
        ctx: Context,
        clip_id: int,
        feature_iso: str,
        duration_seconds: float = 3.0,
        arc_strength: float = 1.0,
    ) -> str:
        """Animate camera flight from current map position to a country/feature.

        Creates smooth keyframes on the mapclip effect to fly the camera from
        the current center/zoom to the target country, with a cinematic
        zoom-out-then-zoom-in arc.

        Args:
            clip_id: Timeline clip ID with a mapclip effect.
            feature_iso: ISO 3166-1 alpha-2 country code (e.g. 'PL', 'CU', 'IS').
            duration_seconds: Flight duration in seconds (default 3.0).
            arc_strength: How much to zoom out at midpoint (0 = straight, 2 = dramatic).
        """
        try:
            resolve = helpers.get_resolve(ctx)

            # 1. Read current camera state from mapclip effect
            params = {}
            for p in ("center_lat", "center_lon", "zoom", "bearing", "pitch"):
                val = resolve._dbus.get_effect_param(clip_id, "mapclip", p)
                if not val:
                    return (f"ERROR: Could not read '{p}' from mapclip effect "
                            f"on clip {clip_id}. Is there a mapclip effect?")
                try:
                    params[p] = float(val)
                except (ValueError, TypeError):
                    return f"ERROR: Non-numeric value for '{p}': {val!r}"
            cur_lat = params["center_lat"]
            cur_lon = params["center_lon"]
            cur_zoom = params["zoom"]
            cur_bearing = params["bearing"]
            cur_pitch = params["pitch"]

            # 2. Get target camera state for the feature
            center = get_feature_center(feature_iso)
            if center is None:
                return f"ERROR: Country '{feature_iso}' not found in Natural Earth data"
            tgt_lon, tgt_lat = center

            bbox = get_feature_bbox(feature_iso)
            if bbox is None:
                return f"ERROR: Could not get bbox for '{feature_iso}'"
            tgt_zoom = bbox_to_zoom(bbox, 1920, 1080)
            tgt_bearing = 0.0
            tgt_pitch = cur_pitch  # keep current perspective

            # 3. Get playhead position and fps
            position = int(resolve._dbus.get_position())
            fps = helpers.get_fps(ctx)
            if fps <= 0:
                return "ERROR: Project FPS is zero or unavailable"

            # 4. Compute frame range
            start_frame = position
            end_frame = position + int(duration_seconds * fps)
            mid_frame = (start_frame + end_frame) // 2

            # 5. Compute flight arc
            arc = compute_flight_arc(
                cur_lat, cur_lon, cur_zoom,
                tgt_lat, tgt_lon, tgt_zoom,
                arc_strength=arc_strength,
            )

            # 6. Create keyframes at 3 positions (start, midpoint, end)
            # Keyframe type 3 = smooth
            kf_type = 3
            frames = [start_frame, mid_frame, end_frame]

            for i, frame in enumerate(frames):
                kf = arc[i]
                # center_lat
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "mapclip", "center_lat", frame, str(kf["lat"]), kf_type)
                # center_lon
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "mapclip", "center_lon", frame, str(kf["lon"]), kf_type)
                # zoom
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "mapclip", "zoom", frame, str(kf["zoom"]), kf_type)

            # bearing: animate from current to 0 at end
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "bearing", start_frame, str(cur_bearing), kf_type)
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "bearing", mid_frame,
                str((cur_bearing + tgt_bearing) / 2.0), kf_type)
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "bearing", end_frame, str(tgt_bearing), kf_type)

            # pitch: keep current at all 3 keyframes
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "pitch", start_frame, str(cur_pitch), kf_type)
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "pitch", mid_frame, str(cur_pitch), kf_type)
            resolve._dbus.add_effect_keyframe_by_param(
                clip_id, "mapclip", "pitch", end_frame, str(tgt_pitch), kf_type)

            return (
                f"Animated camera flight to {feature_iso} on clip {clip_id}: "
                f"frames {start_frame}-{end_frame} ({duration_seconds}s), "
                f"({cur_lat:.2f},{cur_lon:.2f}) z{cur_zoom:.1f} -> "
                f"({tgt_lat:.2f},{tgt_lon:.2f}) z{tgt_zoom:.1f}, "
                f"arc_strength={arc_strength}, mid_zoom={arc[1]['zoom']:.1f}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def animate_map_sequence(
        ctx: Context,
        clip_id: int,
        feature_isos: list[str],
        duration_per_feature: float = 3.0,
        arc_strength: float = 1.0,
    ) -> str:
        """Chain multiple camera flights: e.g. Cuba -> Iceland -> Madagascar.

        Creates smooth keyframes for consecutive camera flights between
        multiple countries. Each segment gets a zoom-out-then-zoom-in arc.

        Args:
            clip_id: Timeline clip ID with a mapclip effect.
            feature_isos: List of ISO 3166-1 alpha-2 country codes (e.g. ['CU', 'IS', 'MG']).
            duration_per_feature: Duration per flight segment in seconds (default 3.0).
            arc_strength: How much to zoom out at midpoint (0 = straight, 2 = dramatic).
        """
        try:
            resolve = helpers.get_resolve(ctx)

            if not feature_isos or len(feature_isos) < 1:
                return "ERROR: feature_isos must contain at least one ISO code"

            # Get playhead position and fps
            position = int(resolve._dbus.get_position())
            fps = helpers.get_fps(ctx)
            if fps <= 0:
                return "ERROR: Project FPS is zero or unavailable"
            frames_per_segment = int(duration_per_feature * fps)

            # Read current camera state (start of first segment)
            params = {}
            for p in ("center_lat", "center_lon", "zoom", "bearing", "pitch"):
                val = resolve._dbus.get_effect_param(clip_id, "mapclip", p)
                if not val:
                    return (f"ERROR: Could not read '{p}' from mapclip effect "
                            f"on clip {clip_id}. Is there a mapclip effect?")
                try:
                    params[p] = float(val)
                except (ValueError, TypeError):
                    return f"ERROR: Non-numeric value for '{p}': {val!r}"
            cur_lat = params["center_lat"]
            cur_lon = params["center_lon"]
            cur_zoom = params["zoom"]
            cur_bearing = params["bearing"]
            cur_pitch = params["pitch"]

            kf_type = 3  # smooth
            segments_summary = []
            segment_start_frame = position

            for seg_idx, iso in enumerate(feature_isos):
                # Get target for this segment
                center = get_feature_center(iso)
                if center is None:
                    return f"ERROR: Country '{iso}' not found in Natural Earth data"
                tgt_lon, tgt_lat = center

                bbox = get_feature_bbox(iso)
                if bbox is None:
                    return f"ERROR: Could not get bbox for '{iso}'"
                tgt_zoom = bbox_to_zoom(bbox, 1920, 1080)

                # Compute arc for this segment
                arc = compute_flight_arc(
                    cur_lat, cur_lon, cur_zoom,
                    tgt_lat, tgt_lon, tgt_zoom,
                    arc_strength=arc_strength,
                )

                seg_end_frame = segment_start_frame + frames_per_segment
                seg_mid_frame = (segment_start_frame + seg_end_frame) // 2

                # Determine which keyframes to write for this segment.
                # For the first segment, write all 3 (start, mid, end).
                # For subsequent segments, skip the start keyframe (it overlaps
                # with the previous segment's end keyframe), write only mid + end.
                if seg_idx == 0:
                    kf_frames = [
                        (segment_start_frame, arc[0]),
                        (seg_mid_frame, arc[1]),
                        (seg_end_frame, arc[2]),
                    ]
                else:
                    kf_frames = [
                        (seg_mid_frame, arc[1]),
                        (seg_end_frame, arc[2]),
                    ]

                for frame, kf in kf_frames:
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "center_lat", frame, str(kf["lat"]), kf_type)
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "center_lon", frame, str(kf["lon"]), kf_type)
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "zoom", frame, str(kf["zoom"]), kf_type)

                # Bearing: animate toward 0 over the first segment, keep 0 for rest
                if seg_idx == 0:
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "bearing", segment_start_frame,
                        str(cur_bearing), kf_type)
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "bearing", seg_mid_frame,
                        str(cur_bearing / 2.0), kf_type)
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "bearing", seg_end_frame, "0.0", kf_type)
                else:
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "bearing", seg_mid_frame, "0.0", kf_type)
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "bearing", seg_end_frame, "0.0", kf_type)

                # Pitch: keep constant at all keyframes
                if seg_idx == 0:
                    resolve._dbus.add_effect_keyframe_by_param(
                        clip_id, "mapclip", "pitch", segment_start_frame,
                        str(cur_pitch), kf_type)
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "mapclip", "pitch", seg_mid_frame,
                    str(cur_pitch), kf_type)
                resolve._dbus.add_effect_keyframe_by_param(
                    clip_id, "mapclip", "pitch", seg_end_frame,
                    str(cur_pitch), kf_type)

                segments_summary.append(
                    f"  [{seg_idx+1}] -> {iso}: frames {segment_start_frame}-{seg_end_frame}, "
                    f"({cur_lat:.2f},{cur_lon:.2f}) z{cur_zoom:.1f} -> "
                    f"({tgt_lat:.2f},{tgt_lon:.2f}) z{tgt_zoom:.1f}"
                )

                # Advance: end of this segment becomes start of next
                cur_lat = tgt_lat
                cur_lon = tgt_lon
                cur_zoom = tgt_zoom
                segment_start_frame = seg_end_frame

            total_frames = segment_start_frame - position
            total_seconds = total_frames / fps
            route = " -> ".join(feature_isos)
            summary = "\n".join(segments_summary)
            return (
                f"Animated map sequence on clip {clip_id}: {route}\n"
                f"{len(feature_isos)} segment(s), {total_frames} frames ({total_seconds:.1f}s total)\n"
                f"{summary}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def list_map_features(ctx: Context, resolution: str = "110m") -> str:
        """List all available country features for map animation.

        Returns a markdown table of countries with ISO codes and bounding boxes,
        for use with animate_map_to_feature and animate_map_sequence.

        Args:
            resolution: Natural Earth resolution: '110m' (coarse) or '50m' (detailed).
        """
        try:
            countries = list_available_countries(resolution)
            if not countries:
                return "No countries found. Check Natural Earth data path."

            total = len(countries)
            show_limit = 50

            lines = [
                f"{total} countries available (resolution={resolution}):\n",
                "| ISO | Country | bbox (lon_min, lat_min, lon_max, lat_max) |",
                "|-----|---------|---------------------------------------------|",
            ]

            for c in countries[:show_limit]:
                iso = c["iso"]
                name = c["name"]
                bbox = c["bbox"]
                bbox_str = f"({bbox[0]:.1f}, {bbox[1]:.1f}, {bbox[2]:.1f}, {bbox[3]:.1f})"
                lines.append(f"| {iso} | {name} | {bbox_str} |")

            if total > show_limit:
                lines.append(f"\n... and {total - show_limit} more. Total: {total} countries.")

            return "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"
