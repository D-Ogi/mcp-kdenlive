"""Project-level tools: info, save, load, render."""

from __future__ import annotations

from mcp.server.fastmcp import Context


def register(mcp, helpers):

    @mcp.tool()
    def get_project_info(ctx: Context) -> str:
        """Get current project settings: name, fps, resolution, path, track counts, duration."""
        try:
            proj = helpers.get_project(ctx)
            tl = proj.GetCurrentTimeline()
            fps = proj.GetFps()
            w, h = proj.GetResolution()
            name = proj.GetName()
            path = proj.GetProjectPath()

            video_tracks = tl.GetTrackCount("video") if tl else 0
            audio_tracks = tl.GetTrackCount("audio") if tl else 0
            duration = tl.GetTotalDuration() if tl else 0
            dur_tc = helpers.format_tc(duration, fps) if tl else "00:00:00:00"

            lines = [
                f"**Project:** {name}",
                f"**Path:** {path}",
                f"**FPS:** {fps}",
                f"**Resolution:** {w}x{h}",
                f"**Video tracks:** {video_tracks}",
                f"**Audio tracks:** {audio_tracks}",
                f"**Duration:** {dur_tc} ({duration} frames)",
            ]
            return "\n".join(lines)
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def new_project(ctx: Context, name: str = "") -> str:
        """Create a new empty Kdenlive project.

        Args:
            name: Project name (optional).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            result = resolve._dbus.new_project(name)
            return f"Created new project '{name}'" if result else "ERROR: Could not create project"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def open_project(ctx: Context, file_path: str) -> str:
        """Open a Kdenlive project file (with retry logic).

        Unlike load_project, this uses the lower-level D-Bus scriptOpenProject
        method which includes automatic retry for robustness.

        Args:
            file_path: Absolute path to .kdenlive file.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.open_project(file_path)
            if not ok:
                return f"ERROR: Could not open {file_path}"
            return f"Opened project: {file_path}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_project_profile(ctx: Context, width: int, height: int,
                            fps_num: int, fps_den: int = 1) -> str:
        """Change project resolution and frame rate.

        Args:
            width: Frame width in pixels (e.g. 1920).
            height: Frame height in pixels (e.g. 1080).
            fps_num: FPS numerator (e.g. 25 for 25fps, 30000 for 29.97fps).
            fps_den: FPS denominator (default 1; use 1001 for 29.97/59.94fps).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_project_profile(width, height, fps_num, fps_den)
            if not ok:
                return f"ERROR: Could not set profile {width}x{height} {fps_num}/{fps_den}fps"
            fps = fps_num / fps_den
            return f"Profile set to {width}x{height} @ {fps:.2f}fps"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def save_project(ctx: Context, file_path: str = "") -> str:
        """Save the current project. If file_path is given, does Save As.

        Args:
            file_path: Optional path for Save As. Empty string saves in place.
        """
        try:
            proj = helpers.get_project(ctx)
            if file_path:
                ok = proj.SaveAs(file_path)
                return f"Saved to {file_path}" if ok else "ERROR: SaveAs failed"
            else:
                ok = proj.Save()
                return f"Saved to {proj.GetProjectPath()}" if ok else "ERROR: Save failed"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def render(ctx: Context, output_path: str, preset: str = "", in_frame: int = -1, out_frame: int = -1,
               overwrite: bool = False, params: dict[str, str] | None = None, wait: bool = True,
               timeout: float = 900) -> str:
        """Render the timeline to a file through Kdenlive's own render queue, with no window, and (by default) wait until it ends.
        Use it to make the film after apply_edit; then run preflight with render_path=output_path. The project is not changed (no undo step).
        output_path is absolute and its folder must exist; an existing file needs overwrite=true. preset is a name from get_render_presets (empty: the first usable MP4 H.264 preset). in_frame is the first frame, out_frame the first frame NOT rendered (-1: project start / end). params override preset values, e.g. {"crf": "18"}. wait=false returns at once; get_render_jobs shows the progress.
        Example: render(output_path="F:/renders/film.mp4", overwrite=true)."""
        from ..checks.kdenlive_render import start_render
        try:
            client = helpers.get_resolve(ctx)._dbus
            return start_render(client, output_path, preset, None if in_frame < 0 else in_frame,
                                None if out_frame < 0 else out_frame, overwrite, params, wait, timeout).text()
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def get_render_presets(ctx: Context) -> str:
        """List Kdenlive's render presets: name, group, file extension, and why a preset cannot be used here.
        Use it to pick the preset for render."""
        from ..checks.kdenlive_render import presets, presets_text
        try:
            return presets_text(presets(helpers.get_resolve(ctx)._dbus))
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def get_render_jobs(ctx: Context) -> str:
        """List the jobs of Kdenlive's render queue: output path, state (waiting, running, finished, error, aborted), progress, seconds and the reason of a failure."""
        from ..checks.kdenlive_render import jobs_text
        try:
            return jobs_text(helpers.get_resolve(ctx)._dbus.get_render_jobs() or [])
        except Exception as e:  # noqa: BLE001
            return f"ERROR: {e}"

    @mcp.tool()
    def abort_render_job(ctx: Context, output_path: str) -> str:
        """Abort the running render job writing output_path, or take a waiting one out of the queue (no confirmation window)."""
        try:
            client = helpers.get_resolve(ctx)._dbus
            if callable(getattr(client, "abort_render", None)):
                client.abort_render(output_path)
                return f"Render aborted: {output_path}"
            if client.abort_render_job(output_path):
                return f"Render aborted: {output_path}"
            return f"ERROR: Could not abort the render job writing {output_path}"
        except Exception as e:  # noqa: BLE001 - RenderError: Kdenlive's reason
            return f"ERROR: {e}\nFix: read get_render_jobs; only a waiting or running job can be aborted."

    @mcp.tool()
    def set_playback_speed(ctx: Context, speed: float) -> str:
        """Set preview playback speed. Use to play at 2x, 0.5x, etc.

        Args:
            speed: Speed multiplier. 1.0 = normal, 2.0 = 2x forward,
                   -1.0 = 1x rewind, 0.5 = half speed. 0 = toggle play/pause.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_playback_speed(speed)
            if not ok:
                return f"ERROR: Could not set playback speed {speed}x"
            if speed == 0:
                return "Toggled play/pause"
            return f"Playback speed set to {speed}x"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def load_project(ctx: Context, file_path: str) -> str:
        """Load a Kdenlive project file.

        Args:
            file_path: Absolute path to .kdenlive file.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            pm = resolve.GetProjectManager()
            proj = pm.LoadProject(file_path)
            if proj is None:
                return f"ERROR: Could not load {file_path}"
            fps = proj.GetFps()
            w, h = proj.GetResolution()
            name = proj.GetName()
            return f"Loaded '{name}' ({fps}fps, {w}x{h})"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_project_duration(ctx: Context) -> str:
        """Get total timeline duration."""
        try:
            resolve = helpers.get_resolve(ctx)
            fps = helpers.get_fps(ctx)
            frames = int(resolve._dbus.get_project_duration())
            tc = helpers.format_tc(frames, fps)
            return f"Timeline duration: {tc} ({frames} frames)"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_project_color_space(ctx: Context) -> str:
        """Get project color space setting."""
        try:
            resolve = helpers.get_resolve(ctx)
            cs = resolve._dbus.get_project_color_space()
            return f"Color space: {cs}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_project_color_space(ctx: Context, color_space: str) -> str:
        """Set project color space.

        Args:
            color_space: Color space identifier (e.g. "709", "2020", "smpte240m").
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_project_color_space(color_space)
            if not ok:
                return f"ERROR: Could not set color space to {color_space}"
            return f"Color space set to {color_space}"
        except Exception as e:
            return f"ERROR: {e}"
