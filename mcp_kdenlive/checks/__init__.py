"""Checks an agent runs instead of watching the film (plan items Q5, Q8).

  technical - a rendered file measured with ffprobe/ffmpeg: size, rate, counted frames,
              alpha, audio, black/frozen/silent stretches, and black against the spec's gaps
  motion    - assertions on the spec's motion (appearsBy, before, staysInFrame, stillAfter,
              onBeat, holdsFor, noOverlap, endsBy) and per-frame ``sample_clip``
  sheets    - contact sheets (PNG) to look at a render: frames, cuts, a motion stretch, beats,
              two renders compared
  preflight - every check at once, sorted into errors and warnings, "ready" or "not ready: N errors"
  capabilities - what this machine and this Kdenlive can do (MLT, effects, shaders, fonts, lumas,
              missing client methods)

Every failure is a ``Problem`` (from ``mcp_kdenlive.edit``) with a one-sentence fix.
"""

from .capabilities import Capabilities, capabilities
from .motion import KINDS, Sample, check_motion, sample_clip
from .phone import PhoneSheet, phone_sheet
from .preflight import PreflightResult, preflight, preflight_text
from .review import Review, key_frames, review, review_text
from .sheets import Sheet, SheetError, beat_sheet, compare_sheet, contact_sheet, cut_sheet, motion_strip
from .technical import EXPECT_KEYS, check_against_spec, check_render, detect, find_gaps, probe

__all__ = ["PhoneSheet", "phone_sheet", "Capabilities", "EXPECT_KEYS", "KINDS", "PreflightResult", "Sample", "capabilities", "preflight",
           "preflight_text", "Review", "key_frames", "review", "review_text", "Sheet", "SheetError", "beat_sheet", "check_against_spec",
           "check_motion", "check_render", "compare_sheet", "contact_sheet", "cut_sheet", "detect", "find_gaps",
           "motion_strip", "probe", "sample_clip"]
