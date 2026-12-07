"""Title text measured before it reaches Kdenlive (plan item M13), and kinetic text.

  fit     - find installed fonts, measure, fit a size, wrap, and check a title against
            title-safe and the font's glyphs (Pillow and fontTools)
  kinetic - split a line into words, letters or lines at their drawn places, write one title
            per piece, stagger entrance and exit recipes; hold times and their check
"""

from .fit import (FitResult, FontFace, FontNotFoundError, Measurement, Wrapped, check_text, content_box, find_font,
                  fit_size, installed_faces, measure, missing_glyphs, wrap)
from .kinetic import (KineticText, Layout, Piece, check_holds, hold_time, kinetic_text, pieces_title, split_layout,
                      title_clip, title_text)

__all__ = ["FitResult", "FontFace", "FontNotFoundError", "KineticText", "Layout", "Measurement", "Piece", "Wrapped",
           "check_holds", "check_text", "content_box", "find_font", "fit_size", "hold_time", "installed_faces",
           "kinetic_text", "measure", "missing_glyphs", "pieces_title", "split_layout", "title_clip", "title_text",
           "wrap"]
