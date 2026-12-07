"""Shader effects from code an agent already knows (plan item M6).

  shadertoy - Shadertoy ``mainImage`` code -> libplacebo hook for MLT's ``placebo.shader``
              filter plus a Kdenlive effect descriptor (``gen.<name>``), static checks,
              melt arguments and a compile check with melt
  library   - generator clips: a shader draws the picture (backgrounds, grain, vignette, light)

Two-input GLSL transitions are out of scope until MLT has a matching transition; see
TRANSITIONS.md in this package. Standard library only.
"""

from .library import LIBRARY, Generator, base_picture, generator_clip, library_effect
from .shadertoy import (ALPHA_MODES, ShaderEffect, check_source, color_properties, compile_check, convert_shadertoy,
                        frame_animation, melt_args, param_properties, time_animation, Properties, MeltArgs)

__all__ = ["LIBRARY", "Generator", "base_picture", "generator_clip", "library_effect", "ALPHA_MODES", "ShaderEffect", "check_source", "color_properties", "compile_check", "convert_shadertoy",
           "frame_animation", "melt_args", "param_properties", "time_animation", "Properties", "MeltArgs"]
