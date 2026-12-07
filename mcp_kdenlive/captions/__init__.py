"""Captions as data (plan item M5): group word timings, write SRT/ASS, check, place on the timeline.

Standard library, plus ``mcp_kdenlive.text`` (Pillow) for the width check and title boxes.
"""

from .core import (Caption, caption_spec, captions_to_ass, captions_to_srt, check_captions, frame_range,
                   group_words, lines_to_captions, load_captions, parse_srt, parse_vtt, seconds, spread_words,
                   word_highlights, wrap_words)

__all__ = ["Caption", "caption_spec", "captions_to_ass", "captions_to_srt", "check_captions", "frame_range",
           "group_words", "lines_to_captions", "load_captions", "parse_srt", "parse_vtt", "seconds", "spread_words",
           "word_highlights", "wrap_words"]
