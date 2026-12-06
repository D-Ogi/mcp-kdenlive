"""Audio tools: volume, fades, mute, levels, dynamics processing (AE 26 compatible)."""

from __future__ import annotations

from mcp.server.fastmcp import Context


def register(mcp, helpers):

    @mcp.tool()
    def set_clip_volume(ctx: Context, clip_id: int, dB: float = 0.0) -> str:
        """Set audio volume (gain) on a timeline clip.

        Args:
            clip_id: Timeline clip ID.
            dB: Volume in decibels. 0.0 = unity (no change), -6.0 = half, +6.0 = double.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_clip_volume(clip_id, dB)
            if not ok:
                return f"ERROR: Could not set volume {dB} dB on clip {clip_id}"
            return f"Set volume {dB} dB on clip {clip_id}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_clip_volume(ctx: Context, clip_id: int) -> str:
        """Get the current audio volume of a timeline clip in dB.

        Args:
            clip_id: Timeline clip ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            vol = resolve._dbus.get_clip_volume(clip_id)
            return f"Clip {clip_id} volume: {vol} dB"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_audio_fade(ctx: Context, clip_id: int,
                       fade_in: int = -1, fade_out: int = -1) -> str:
        """Set audio fade in/out on a timeline clip.

        Args:
            clip_id: Timeline clip ID.
            fade_in: Fade-in duration in frames (-1 to skip, 0 to remove).
            fade_out: Fade-out duration in frames (-1 to skip, 0 to remove).
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_audio_fade(clip_id, fade_in, fade_out)
            if not ok:
                return f"ERROR: Could not set audio fade on clip {clip_id}"
            parts = []
            if fade_in >= 0:
                parts.append(f"fade-in={fade_in}f")
            if fade_out >= 0:
                parts.append(f"fade-out={fade_out}f")
            return f"Set audio {', '.join(parts)} on clip {clip_id}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def split_audio(ctx: Context, clip_id: int) -> str:
        """Separate audio from a video clip onto its own audio track.

        The original clip becomes video-only and a new audio-only clip
        is created on an available audio track at the same position.

        Args:
            clip_id: Timeline clip ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.split_audio(clip_id)
            if not ok:
                return f"ERROR: Could not split audio from clip {clip_id}"
            return f"Split audio from clip {clip_id}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_track_mute(ctx: Context, track_id: int, mute: bool) -> str:
        """Mute or unmute a timeline track.

        Args:
            track_id: Track ID.
            mute: True to mute, False to unmute.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_track_mute(track_id, mute)
            if not ok:
                return f"ERROR: Could not {'mute' if mute else 'unmute'} track {track_id}"
            return f"Track {track_id} {'muted' if mute else 'unmuted'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_track_mute(ctx: Context, track_id: int) -> str:
        """Check if a track is muted.

        Args:
            track_id: Track ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            muted = resolve._dbus.get_track_mute(track_id)
            return f"Track {track_id} is {'muted' if muted else 'not muted'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_track_locked(ctx: Context, track_id: int, locked: bool) -> str:
        """Lock or unlock a timeline track. Locked tracks prevent editing.

        Args:
            track_id: Track ID.
            locked: True to lock, False to unlock.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_track_locked(track_id, locked)
            if not ok:
                return f"ERROR: Could not {'lock' if locked else 'unlock'} track {track_id}"
            return f"Track {track_id} {'locked' if locked else 'unlocked'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_track_locked(ctx: Context, track_id: int) -> str:
        """Check if a track is locked.

        Args:
            track_id: Track ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            locked = resolve._dbus.get_track_locked(track_id)
            return f"Track {track_id} is {'locked' if locked else 'unlocked'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_track_hidden(ctx: Context, track_id: int, hidden: bool) -> str:
        """Hide or show a timeline track.

        Args:
            track_id: Track ID.
            hidden: True to hide, False to show.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_track_hidden(track_id, hidden)
            if not ok:
                return f"ERROR: Could not {'hide' if hidden else 'show'} track {track_id}"
            return f"Track {track_id} {'hidden' if hidden else 'visible'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_track_hidden(ctx: Context, track_id: int) -> str:
        """Check if a track is hidden.

        Args:
            track_id: Track ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            hidden = resolve._dbus.get_track_hidden(track_id)
            return f"Track {track_id} is {'hidden' if hidden else 'visible'}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_audio_levels(ctx: Context, bin_clip_id: str, stream: int = 0,
                         downsample: int = 5, mode: str = "peak") -> str:
        """Get audio peak levels from a media pool clip as a list of normalized values (0.0-1.0).

        Useful for beat detection, sync, or verifying audio presence.

        Args:
            bin_clip_id: Media pool clip ID.
            stream: Audio stream index (default 0 = first stream).
            downsample: Frames per sample (1 = per-frame, 5 = every 5 frames). Higher = less data.
            mode: "peak" (default) or "rms". RMS gives smoother energy envelope, better for procedural effects.
        """
        try:
            mode_int = 1 if mode == "rms" else 0
            resolve = helpers.get_resolve(ctx)
            levels = resolve._dbus.get_audio_levels(bin_clip_id, stream, downsample, mode_int)
            if not levels:
                return f"No audio levels for clip {bin_clip_id} stream {stream} (audio cache may not be ready)"
            # Summarize
            peak = max(levels)
            avg = sum(levels) / len(levels)
            mode_label = mode.upper()
            return (
                f"Audio levels [{mode_label}] for clip {bin_clip_id} (stream {stream}, downsample {downsample}):\n"
                f"  Samples: {len(levels)}\n"
                f"  Peak: {peak:.3f}\n"
                f"  Average: {avg:.3f}\n"
                f"  Values: [{', '.join(f'{v:.3f}' for v in levels[:50])}"
                f"{'...' if len(levels) > 50 else ''}]"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def set_clip_pan(ctx: Context, clip_id: int, pan: float) -> str:
        """Set audio pan (stereo balance).

        Args:
            clip_id: Timeline clip ID.
            pan: Pan value from -100 (full left) to +100 (full right). 0 = center.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            ok = resolve._dbus.set_clip_pan(clip_id, pan)
            if not ok:
                return f"ERROR: Could not set pan for clip {clip_id}"
            side = "center" if pan == 0 else f"{'left' if pan < 0 else 'right'} ({abs(pan):.0f}%)"
            return f"Clip {clip_id} pan set to {side}"
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def get_clip_pan(ctx: Context, clip_id: int) -> str:
        """Get audio pan (stereo balance) of a clip.

        Args:
            clip_id: Timeline clip ID.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            pan = resolve._dbus.get_clip_pan(clip_id)
            side = "center" if pan == 0 else f"{'left' if pan < 0 else 'right'} ({abs(pan):.0f}%)"
            return f"Clip {clip_id} pan: {side} ({pan:+.0f})"
        except Exception as e:
            return f"ERROR: {e}"

    # =========================================================================
    # AE 26 Audio Effects: Gate, Compressor, Distortion
    # =========================================================================

    @mcp.tool()
    def add_audio_gate(
        ctx: Context,
        clip_id: int,
        threshold_dB: float = -18.0,
        ratio: float = 2.0,
        attack_ms: float = 20.0,
        release_ms: float = 250.0,
        range_dB: float = -24.0,
        makeup_dB: float = 0.0,
        detection: str = "rms"
    ) -> str:
        """Add audio gate effect to a clip (After Effects 26 compatible).

        A gate reduces volume when signal falls below threshold - useful for
        removing background noise between phrases.

        Args:
            clip_id: Timeline clip ID.
            threshold_dB: Level below which gate closes (-60 to 0 dB, default -18).
            ratio: Gate ratio (1-9000, default 2). Higher = harder gate.
            attack_ms: Attack time in milliseconds (0.01-9000, default 20).
            release_ms: Release time in milliseconds (0.01-9000, default 250).
            range_dB: Max gain reduction when gate closed (-96 to 0 dB, default -24).
            makeup_dB: Output gain compensation (0-36 dB, default 0).
            detection: Detection mode - "peak" or "rms" (default "rms").
        """
        try:
            resolve = helpers.get_resolve(ctx)

            # Convert dB to linear for MLT (threshold 0-1 scale)
            # -18 dB ≈ 0.125 linear
            import math
            threshold_lin = 10 ** (threshold_dB / 20.0)
            threshold_lin = max(0.001, min(1.0, threshold_lin))

            # Range: convert dB to linear ratio (0-1)
            range_lin = 10 ** (range_dB / 20.0)
            range_lin = max(0.0, min(1.0, range_lin))

            # Makeup: convert dB to linear multiplier (1-64)
            makeup_lin = 10 ** (makeup_dB / 20.0)
            makeup_lin = max(1.0, min(64.0, makeup_lin))

            # Add the filter
            effect_id = resolve._dbus.add_effect(clip_id, "avfilter.agate")
            if effect_id < 0:
                return f"ERROR: Could not add audio gate to clip {clip_id}"

            # Set parameters
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.threshold", str(threshold_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.ratio", str(ratio))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.attack", str(attack_ms))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.release", str(release_ms))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.range", str(range_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.makeup", str(makeup_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.agate", "av.detection", detection)

            return (
                f"Added audio gate to clip {clip_id}:\n"
                f"  Threshold: {threshold_dB:.1f} dB\n"
                f"  Ratio: {ratio:.1f}:1\n"
                f"  Attack: {attack_ms:.1f} ms\n"
                f"  Release: {release_ms:.1f} ms\n"
                f"  Range: {range_dB:.1f} dB\n"
                f"  Makeup: {makeup_dB:.1f} dB\n"
                f"  Detection: {detection}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_audio_compressor(
        ctx: Context,
        clip_id: int,
        threshold_dB: float = -18.0,
        ratio: float = 4.0,
        attack_ms: float = 20.0,
        release_ms: float = 250.0,
        knee_dB: float = 2.83,
        makeup_dB: float = 0.0,
        mix: float = 100.0,
        detection: str = "rms"
    ) -> str:
        """Add audio compressor effect to a clip (After Effects 26 compatible).

        A compressor reduces dynamic range by attenuating signals above threshold.
        Use for evening out volume levels or adding punch.

        Args:
            clip_id: Timeline clip ID.
            threshold_dB: Level above which compression starts (-60 to 0 dB, default -18).
            ratio: Compression ratio (1-20, default 4). 4:1 means 4dB input = 1dB output above threshold.
            attack_ms: Attack time in milliseconds (0.01-2000, default 20).
            release_ms: Release time in milliseconds (0.01-9000, default 250).
            knee_dB: Soft knee width in dB (0-8, default 2.83). Higher = gentler transition.
            makeup_dB: Output gain compensation (0-36 dB, default 0).
            mix: Dry/wet mix percentage (0-100, default 100). Lower = parallel compression.
            detection: Detection mode - "peak" or "rms" (default "rms").
        """
        try:
            resolve = helpers.get_resolve(ctx)

            import math
            threshold_lin = 10 ** (threshold_dB / 20.0)
            threshold_lin = max(0.001, min(1.0, threshold_lin))

            makeup_lin = 10 ** (makeup_dB / 20.0)
            makeup_lin = max(1.0, min(64.0, makeup_lin))

            # Knee: MLT uses 1-8 scale
            knee_val = max(1.0, min(8.0, knee_dB))

            # Mix: 0-1 scale
            mix_lin = mix / 100.0

            effect_id = resolve._dbus.add_effect(clip_id, "avfilter.acompressor")
            if effect_id < 0:
                return f"ERROR: Could not add audio compressor to clip {clip_id}"

            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.threshold", str(threshold_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.ratio", str(ratio))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.attack", str(attack_ms))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.release", str(release_ms))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.knee", str(knee_val))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.makeup", str(makeup_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.mix", str(mix_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acompressor", "av.detection", detection)

            return (
                f"Added audio compressor to clip {clip_id}:\n"
                f"  Threshold: {threshold_dB:.1f} dB\n"
                f"  Ratio: {ratio:.1f}:1\n"
                f"  Attack: {attack_ms:.1f} ms\n"
                f"  Release: {release_ms:.1f} ms\n"
                f"  Knee: {knee_dB:.2f} dB\n"
                f"  Makeup: {makeup_dB:.1f} dB\n"
                f"  Mix: {mix:.0f}%\n"
                f"  Detection: {detection}"
            )
        except Exception as e:
            return f"ERROR: {e}"

    @mcp.tool()
    def add_audio_distortion(
        ctx: Context,
        clip_id: int,
        bits: float = 8.0,
        samples: float = 1.0,
        mix: float = 50.0,
        level_in_dB: float = 0.0,
        level_out_dB: float = 0.0,
        mode: str = "lin",
        antialiasing: float = 0.5
    ) -> str:
        """Add audio distortion (bitcrusher) effect to a clip (After Effects 26 compatible).

        Creates lo-fi digital distortion by reducing bit depth and sample rate.

        Args:
            clip_id: Timeline clip ID.
            bits: Bit depth reduction (1-64, default 8). Lower = more distortion.
            samples: Sample rate reduction factor (1-250, default 1). Higher = more aliasing.
            mix: Dry/wet mix percentage (0-100, default 50).
            level_in_dB: Input gain (-36 to 36 dB, default 0).
            level_out_dB: Output gain (-36 to 36 dB, default 0).
            mode: Quantization mode - "lin" (linear) or "log" (logarithmic).
            antialiasing: Anti-aliasing amount (0-1, default 0.5).
        """
        try:
            resolve = helpers.get_resolve(ctx)

            import math
            level_in_lin = 10 ** (level_in_dB / 20.0)
            level_in_lin = max(0.015625, min(64.0, level_in_lin))

            level_out_lin = 10 ** (level_out_dB / 20.0)
            level_out_lin = max(0.015625, min(64.0, level_out_lin))

            mix_lin = mix / 100.0

            effect_id = resolve._dbus.add_effect(clip_id, "avfilter.acrusher")
            if effect_id < 0:
                return f"ERROR: Could not add audio distortion to clip {clip_id}"

            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.bits", str(bits))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.samples", str(samples))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.mix", str(mix_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.level_in", str(level_in_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.level_out", str(level_out_lin))
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.mode", mode)
            resolve._dbus.set_effect_param(clip_id, "avfilter.acrusher", "av.aa", str(antialiasing))

            return (
                f"Added audio distortion to clip {clip_id}:\n"
                f"  Bit depth: {bits:.0f} bits\n"
                f"  Sample reduction: {samples:.1f}x\n"
                f"  Mix: {mix:.0f}%\n"
                f"  Input gain: {level_in_dB:.1f} dB\n"
                f"  Output gain: {level_out_dB:.1f} dB\n"
                f"  Mode: {mode}\n"
                f"  Anti-aliasing: {antialiasing:.2f}"
            )
        except Exception as e:
            return f"ERROR: {e}"
