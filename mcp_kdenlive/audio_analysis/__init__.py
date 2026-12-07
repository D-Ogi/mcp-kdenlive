"""Audio analysis for an agent that cannot hear (plan items M9 analysis part and Q6).

Rhythm and levels of a sound file as numbers, in the units of the edit spec, so cuts can
sit on beats and the mix can be checked before the final render.

  decode  - ffmpeg/ffprobe from PATH, mono float samples through a pipe
  rhythm  - onsets, tempo with half/double candidates, beat grid, edit spec context, markers
  levels  - EBU R128 loudness and true peak, peak timing, level checks with Fix lines
  meter   - octave rule from the low band, beats per bar, downbeat, local tempo map (numpy)

Standard library plus the ffmpeg and ffprobe programs; ``meter`` also needs numpy and is
imported only when ``analyse_meter`` or ``tempo_map`` is first used. Input files are only read.
"""

from .decode import ToolMissingError, decode_mono, probe
from .levels import Loudness, check_levels, hit_start_frame, loudness, peak_time
from .rhythm import (Onset, TempoEstimate, beat_grid, beat_markers, detect_onsets, estimate_tempo,
                     onset_envelope, spec_context)



def analyse_meter(*args, **kwargs):
    """See ``meter.analyse_meter`` (imported on first use, because it needs numpy)."""
    from .meter import analyse_meter as run
    return run(*args, **kwargs)


def tempo_map(*args, **kwargs):
    """See ``meter.tempo_map`` (imported on first use, because it needs numpy)."""
    from .meter import tempo_map as run
    return run(*args, **kwargs)


__all__ = [
    "analyse_meter", "tempo_map", "Loudness", "Onset", "TempoEstimate", "ToolMissingError", "beat_grid", "beat_markers", "check_levels",
    "decode_mono", "detect_onsets", "estimate_tempo", "hit_start_frame", "loudness", "onset_envelope",
    "peak_time", "probe", "spec_context",
]
