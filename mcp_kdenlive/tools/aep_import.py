"""AEP import: convert After Effects .aep presets to Kdenlive effect groups."""

from __future__ import annotations

from mcp.server.fastmcp import Context


def register(mcp, helpers):

    @mcp.tool()
    def import_aep_preset(ctx: Context, aep_file_path: str,
                          preset_name: str = "") -> str:
        """Import an After Effects .aep preset as a Kdenlive effect group.

        Parses the binary AEP file, maps supported AE effects to their
        MLT/frei0r equivalents, and saves the result as a custom
        effect-group XML in Kdenlive's effects directory.

        Supported AE effects:
        - ADBE Optics Compensation → frei0r.defish0r
        - ADBE Gaussian Blur 2 → avfilter.boxblur
        - ADBE Glo2 (Glow) → frei0r.softglow
        - ADBE Noise HLS2 → avfilter.noise
        - ADBE Lumetri (partial) → avfilter.eq + avfilter.colorbalance
        - ADBE Luma Key → lumakey

        Args:
            aep_file_path: Absolute path to the .aep file.
            preset_name: Human-readable name for the preset. If empty, derived from filename.

        Returns:
            Path to saved effect-group XML, or error message.
        """
        try:
            resolve = helpers.get_resolve(ctx)
            result = resolve._dbus.import_aep_preset(aep_file_path, preset_name)
            if result.startswith("ERROR:"):
                return result
            return f"Imported AEP preset → {result}"
        except Exception as e:
            return f"ERROR: {e}"
