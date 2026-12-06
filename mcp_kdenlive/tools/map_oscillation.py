"""Map oscillation tools: pingpong, wiggle, and breathing effects on camera parameters."""

from __future__ import annotations

from mcp.server.fastmcp import Context

VALID_PARAMS = ("bearing", "pitch", "zoom", "center_lat", "center_lon")
VALID_LOOP_TYPES = ("cycle", "pingpong", "offset", "continue")


def register(mcp, helpers):

    @mcp.tool()
    def add_map_pingpong(
        ctx: Context,
        clip_id: int,
        param: str = "bearing",
        min_value: float = -12.0,
        max_value: float = 12.0,
        cycles: float = 2.0,
    ) -> str:
        """Add a smooth back-and-forth oscillation to a map camera parameter.

        The camera will sweep smoothly between min_value and max_value using a
        sine wave, like a slow pendulum. Great for gentle panning left/right
        (bearing) or nodding up/down (pitch).

        Args:
            clip_id: Timeline clip ID.
            param: Camera parameter to animate: "bearing", "pitch", "zoom",
                   "center_lat", or "center_lon".
            min_value: Lowest value the parameter reaches.
            max_value: Highest value the parameter reaches.
            cycles: How many full back-and-forth sweeps over the clip duration.
                    1.0 = one full sweep, 2.0 = two sweeps, etc.
        """
        try:
            if param not in VALID_PARAMS:
                return (
                    f"ERROR: Invalid param '{param}'. "
                    f"Must be one of: {', '.join(VALID_PARAMS)}"
                )
            resolve = helpers.get_resolve(ctx)
            center = (min_value + max_value) / 2
            amplitude = (max_value - min_value) / 2
            expression = (
                f"{center} + {amplitude} * Math.sin("
                f"2 * Math.PI * {cycles} * time / duration)"
            )
            ok = resolve._dbus.set_effect_expression(
                clip_id, "mapclip", param, expression, center
            )
            if not ok:
                return (
                    f"ERROR: Could not set pingpong on mapclip.{param} "
                    f"(clip {clip_id})"
                )
            return (
                f"Added pingpong on mapclip.{param} (clip {clip_id}): "
                f"sweeps {min_value} .. {max_value}, "
                f"{cycles} cycle(s) over clip duration"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_map_wiggle(
        ctx: Context,
        clip_id: int,
        param: str = "bearing",
        frequency: float = 2.0,
        amplitude: float = 8.0,
    ) -> str:
        """Add organic random motion to a map camera parameter.

        Creates a natural-looking, slightly random wobble — like handheld
        camera shake or wind buffeting the view. Uses Kdenlive's built-in
        wiggle function.

        Args:
            clip_id: Timeline clip ID.
            param: Camera parameter to animate: "bearing", "pitch", "zoom",
                   "center_lat", or "center_lon".
            frequency: How many wobbles per second (higher = more jittery).
            amplitude: Maximum deviation from the current value.
        """
        try:
            if param not in VALID_PARAMS:
                return (
                    f"ERROR: Invalid param '{param}'. "
                    f"Must be one of: {', '.join(VALID_PARAMS)}"
                )
            resolve = helpers.get_resolve(ctx)
            current_val = resolve._dbus.get_effect_param(
                clip_id, "mapclip", param
            )
            base = float(current_val) if current_val else 0.0
            expression = f"wiggle({frequency}, {amplitude})"
            ok = resolve._dbus.set_effect_expression(
                clip_id, "mapclip", param, expression, base
            )
            if not ok:
                return (
                    f"ERROR: Could not set wiggle on mapclip.{param} "
                    f"(clip {clip_id})"
                )
            return (
                f"Added wiggle on mapclip.{param} (clip {clip_id}): "
                f"freq={frequency}/s, amplitude={amplitude}, base={base}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_map_loopout(
        ctx: Context,
        clip_id: int,
        param: str = "bearing",
        loop_type: str = "pingpong",
    ) -> str:
        """Loop existing keyframes on a map parameter (like After Effects loopOut).

        You must have already set keyframes on the parameter before calling
        this. The keyframe animation will then repeat for the rest of the clip.

        Loop types:
        - "pingpong": plays forward then backward, seamless bounce
        - "cycle": repeats from the start each time
        - "offset": repeats but accumulates (each loop adds to the last value)
        - "continue": extrapolates the last keyframe velocity forever

        Args:
            clip_id: Timeline clip ID.
            param: Camera parameter with existing keyframes.
            loop_type: One of "cycle", "pingpong", "offset", "continue".
        """
        try:
            if param not in VALID_PARAMS:
                return (
                    f"ERROR: Invalid param '{param}'. "
                    f"Must be one of: {', '.join(VALID_PARAMS)}"
                )
            if loop_type not in VALID_LOOP_TYPES:
                return (
                    f"ERROR: Invalid loop_type '{loop_type}'. "
                    f"Must be one of: {', '.join(VALID_LOOP_TYPES)}"
                )
            resolve = helpers.get_resolve(ctx)
            current_val = resolve._dbus.get_effect_param(
                clip_id, "mapclip", param
            )
            base = float(current_val) if current_val else 0.0
            expression = f'loopOut("{loop_type}")'
            ok = resolve._dbus.set_effect_expression(
                clip_id, "mapclip", param, expression, base
            )
            if not ok:
                return (
                    f"ERROR: Could not set loopOut on mapclip.{param} "
                    f"(clip {clip_id})"
                )
            descriptions = {
                "pingpong": "keyframes play forward then backward (bounce)",
                "cycle": "keyframes repeat from the start each loop",
                "offset": "keyframes repeat, accumulating each loop",
                "continue": "last keyframe velocity continues indefinitely",
            }
            return (
                f"Added loopOut(\"{loop_type}\") on mapclip.{param} "
                f"(clip {clip_id}): {descriptions[loop_type]}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def clear_map_oscillation(
        ctx: Context,
        clip_id: int,
        param: str = "bearing",
    ) -> str:
        """Remove any oscillation or expression from a map camera parameter.

        The parameter returns to its static keyframe value.

        Args:
            clip_id: Timeline clip ID.
            param: Camera parameter to clear: "bearing", "pitch", "zoom",
                   "center_lat", or "center_lon".
        """
        try:
            if param not in VALID_PARAMS:
                return (
                    f"ERROR: Invalid param '{param}'. "
                    f"Must be one of: {', '.join(VALID_PARAMS)}"
                )
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.clear_effect_expression(
                clip_id, "mapclip", param
            )
            if not ok:
                return (
                    f"ERROR: Could not clear expression on mapclip.{param} "
                    f"(clip {clip_id})"
                )
            return (
                f"Cleared oscillation on mapclip.{param} (clip {clip_id}) "
                f"— parameter is now static"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_map_breathing(
        ctx: Context,
        clip_id: int,
        zoom_amplitude: float = 0.3,
        pitch_amplitude: float = 3.0,
        cycles: float = 1.0,
    ) -> str:
        """Add a subtle breathing effect to the map — gentle zoom pulse with pitch sway.

        Makes a static map feel alive, like the camera is slowly inhaling and
        exhaling. The zoom and pitch oscillate at slightly different phases so
        the motion feels organic rather than mechanical.

        Args:
            clip_id: Timeline clip ID.
            zoom_amplitude: How much the zoom level pulses (0.3 = subtle).
            pitch_amplitude: How much the pitch tilts in degrees (3.0 = gentle nod).
            cycles: Number of full breath cycles over the clip duration.
        """
        try:
            resolve = helpers.get_resolve(ctx)

            # Read current values as base
            zoom_val = resolve._dbus.get_effect_param(
                clip_id, "mapclip", "zoom"
            )
            zoom_base = float(zoom_val) if zoom_val else 10.0

            pitch_val = resolve._dbus.get_effect_param(
                clip_id, "mapclip", "pitch"
            )
            pitch_base = float(pitch_val) if pitch_val else 45.0

            # Zoom expression — sine wave centered on current zoom
            zoom_expr = (
                f"value + {zoom_amplitude} * Math.sin("
                f"2 * Math.PI * {cycles} * time / duration)"
            )
            # Pitch expression — sine wave with PI/4 phase offset for organic feel
            pitch_expr = (
                f"value + {pitch_amplitude} * Math.sin("
                f"2 * Math.PI * {cycles} * time / duration + Math.PI / 4)"
            )

            ok_zoom = resolve._dbus.set_effect_expression(
                clip_id, "mapclip", "zoom", zoom_expr, zoom_base
            )
            ok_pitch = resolve._dbus.set_effect_expression(
                clip_id, "mapclip", "pitch", pitch_expr, pitch_base
            )

            if not ok_zoom and not ok_pitch:
                return (
                    f"ERROR: Could not set breathing effect on clip {clip_id}"
                )

            parts = []
            if ok_zoom:
                parts.append(f"zoom +/-{zoom_amplitude} (base {zoom_base})")
            else:
                parts.append("zoom FAILED")
            if ok_pitch:
                parts.append(
                    f"pitch +/-{pitch_amplitude} deg (base {pitch_base})"
                )
            else:
                parts.append("pitch FAILED")

            return (
                f"Added breathing effect on clip {clip_id}: "
                f"{', '.join(parts)}, {cycles} cycle(s)"
            )
        except Exception as e:
            return f"ERROR: {e}"
