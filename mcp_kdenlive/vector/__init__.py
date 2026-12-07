"""Vector clips written as code (plan item L8): scenes compiled to Lottie for MLT's glaxnimate producer.

  geometry  - SVG path data to bezier subpaths, colours, boxes
  lottie    - scene format, ``check_vector``, ``to_lottie``, ``write``
  svg       - ``from_svg`` for static SVG shapes
  builders  - ``line_draw``, ``bar_chart``, ``progress_ring``, ``underline``, ``box_reveal``, ``arrow``
  render    - ``render_check`` through melt, ``vector_clip`` for the edit spec
"""

from .builders import arrow, bar_chart, box_reveal, line_draw, progress_ring, underline
from .lottie import (PROPERTIES, TYPES, VectorError, VectorFile, check_vector, content_box, fit_bezier, to_lottie,
                     write)
from .render import RenderCheck, is_vector_source, render_check, vector_clip
from .svg import from_svg

__all__ = ["PROPERTIES", "RenderCheck", "TYPES", "VectorError", "VectorFile", "arrow", "bar_chart", "box_reveal",
           "check_vector", "content_box", "fit_bezier", "from_svg", "is_vector_source", "line_draw",
           "progress_ring", "render_check", "to_lottie", "underline", "vector_clip", "write"]
