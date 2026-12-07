"""Blender renderer, phase 1: builds the command line only. It never starts Blender."""

from __future__ import annotations

from pathlib import Path

from .base import ExternalMediaGenerator, RenderRequest, RenderResult


class BlenderRenderer(ExternalMediaGenerator):
    name = "blender"

    def __init__(self, blender_exe: str = "blender"):
        self.blender_exe = blender_exe

    def build_command(self, req: RenderRequest) -> list[str]:
        """PNG with alpha (RGBA) for frames [start, end-1]; output pattern #### -> frame number."""
        req.validate()
        out_pattern = str(Path(req.out_dir) / "frame_####")
        return [
            self.blender_exe, "-b", str(req.scene),
            "--python-expr",
            f"import bpy; s=bpy.context.scene; s.render.resolution_x={req.width}; s.render.resolution_y={req.height}; "
            f"s.render.fps=round({req.fps}); s.render.film_transparent=True; "
            "s.render.image_settings.file_format='PNG'; s.render.image_settings.color_mode='RGBA'",
            "-o", out_pattern, "-s", str(req.start), "-e", str(req.end - 1), "-a",
        ]

    def render(self, req: RenderRequest) -> RenderResult:
        raise NotImplementedError("phase 1: the Blender renderer only builds the command (build_command)")
