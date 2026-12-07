"""Declarative edit spec for one Kdenlive sequence (plan items M1, M2, M3).

An agent describes the wanted timeline once; the planner computes the difference to the
current timeline and applies it as one undo step. No running Kdenlive is needed here:
``MemoryBackend`` stands in for the timeline in tests.

  spec      - field names, time values, ``Problem``, canonical form (``normalize``)
  positions - relative positions (``after:``, ``with:``, ``marker:``, ``beat:``) and stagger
  validate  - checks with a one-sentence ``Fix:`` per problem
  backend   - ``TimelineBackend`` interface and ``MemoryBackend``
  plan      - diff planner, ``apply_edit``, ``describe``
  animate   - GSAP-style motion compiled to MLT keyframe strings (M4)
  components - reusable pieces with declared variables, mounted in ``clips`` (M8)

Standard library only.
"""

from .animate import (EASE_MAP, AnimateError, CompiledTrack, CompiledTransform, compile_track,
                      compile_transform, ease_value, parse_ease)
from .backend import BackendError, MemoryBackend, TimelineBackend
from .components import check_component, expand, fold, list_components
from .plan import ApplyResult, Operation, apply_edit, check_against_current, describe, plan
from .positions import (PositionError, beat_frame, beat_steps, beats_of, frame_of, length_frames, position_frames,
                        resolve_positions)
from .spec import Problem, SpecError, normalize, parse_time
from .validate import format_problems, validate

__all__ = [
    "EASE_MAP", "AnimateError", "CompiledTrack", "CompiledTransform", "compile_track", "compile_transform",
    "ease_value", "parse_ease",
    "ApplyResult", "BackendError", "MemoryBackend", "Operation", "Problem", "SpecError", "TimelineBackend",
    "PositionError", "apply_edit", "beat_frame", "beat_steps", "beats_of", "frame_of", "length_frames",
    "position_frames", "check_against_current", "check_component", "describe", "expand", "fold",
    "format_problems", "list_components", "normalize",
    "parse_time", "plan", "resolve_positions", "validate",
]
