"""Onsets, tempo and beat grid of a sound file, in the units of the edit spec.

Rules implemented here:

- Onset envelope: mono samples at 11025 Hz cut into frames of ``hop`` samples (128 by
  default, 11.6 ms). Each frame's energy is divided by the mean frame energy and
  compressed with ``log1p(10 * e)``; the envelope is the positive rise from the previous
  frame. A rise in frame ``i`` is dated at the frame centre, ``(i + 0.5) * hop / rate``.
- Tempo, step 1: autocorrelation of the mean-removed envelope. Each bpm from the range
  (0.1 bpm steps) scores the mean autocorrelation at 1..4 beat periods (``on``), weighted
  by a log-normal tempo prior centred on 120 bpm with a spread of one octave. A pure
  comb ties T with T/2 (every lag of T/2 is a lag of T), so the prior breaks octave ties.
  An off-beat penalty was tried and dropped: it reads 120 bpm with off-beat clicks as
  80 bpm.
- Tempo, step 2: bpm and phase are refined together by laying a beat comb over the whole
  (lightly smoothed) envelope and taking the strongest mean. This removes the coarse lag
  resolution, so the grid does not drift over long files.
- ``beat_offset`` is the time of beat 0, the first beat at or after 0 s (below one
  period). ``confidence`` is ``on`` of the result (autocorrelation normalised to lag 0),
  clamped to 0..1. It is near 0.7-0.9 for click tracks and much lower for dense music,
  so compare it between files of one kind, not against a fixed bar.
- ``candidates`` always lists half and double tempo with a support score, so a caller can
  judge the usual confusion. Both scores are 0..1 ratios, not comb scores, because a
  comb at T/2 or 2T lands on real beats and scores high for any periodic signal.
  Half: ``1 - on(T) / on(T/2)`` (0 = all beats alike, rises when every second beat is
  weaker). Double: autocorrelation at the off-beat points divided by ``on(T)``
  (0 = nothing between the beats, 1 = off-beats as strong as beats). Both are computed on
  an uncompressed envelope (rise of ``e / mean``), because the log compression used for
  the tempo itself flattens accents.
- Beat grid: frame of beat ``n`` is ``mcp_kdenlive.edit.positions.beat_frame``, the same
  per-index half-up formula the edit spec uses, with ``beat_offset`` passed as the same
  ``"<seconds>s"`` text that ``spec_context`` returns, so both round identically. With a
  ``tempo_map`` (from ``audio_analysis.meter``), its grid and step corrections are used by
  both ``beat_grid`` and the context, so they still agree frame for frame.
- Markers with a tempo map start on the first downbeat, every ``beats_per_bar`` beats
  unless ``every`` is given. A marker in a window that is not reliable is left out
  (``unreliable="skip"``) or labelled ``"<label> <k> (grid not reliable)"`` (``"flag"``);
  ``k`` counts every bar, so labels stay the same when a window changes.
"""

from __future__ import annotations

import math
import statistics
from array import array
from dataclasses import dataclass, field
from operator import mul
from pathlib import Path
from typing import Sequence

from ..edit.positions import beat_frame
from .decode import decode_mono, probe

DEFAULT_RATE = 11025
DEFAULT_HOP = 128
COMB_PERIODS = 4


@dataclass(frozen=True)
class Onset:
    """One onset: time in seconds and strength 0..1 (1 = strongest in the file)."""

    time: float
    strength: float


@dataclass
class TempoEstimate:
    """Result of ``estimate_tempo``."""

    bpm: float
    confidence: float
    beat_offset: float
    candidates: list[dict] = field(default_factory=list)
    duration: float = 0.0

    @property
    def period(self) -> float:
        return 60.0 / self.bpm


# -- envelope and onsets -----------------------------------------------------------------

def frame_energy(samples: Sequence[float], hop: int = DEFAULT_HOP) -> list[float]:
    """Mean square of each block of ``hop`` samples."""
    energy = []
    for i in range(len(samples) // hop):
        seg = samples[i * hop:(i + 1) * hop]
        energy.append(sum(map(mul, seg, seg)) / hop)
    return energy


def _rise(values: list[float]) -> list[float]:
    return [0.0] + [max(0.0, values[i] - values[i - 1]) for i in range(1, len(values))] if values else []


def onset_envelope(samples: Sequence[float], rate: int, hop: int = DEFAULT_HOP, compress: bool = True) -> list[float]:
    """Positive rise of frame energy, one value per ``hop`` samples.

    ``compress=True`` (default, used for tempo and onsets) rises in ``log1p(10 * e / mean)``,
    so quiet and loud events count alike. ``compress=False`` rises in ``e / mean``, which
    keeps loudness differences and is used for the half/double support scores.
    """
    energy = frame_energy(samples, hop)
    if not energy:
        return []
    mean = sum(energy) / len(energy) or 1e-12
    if compress:
        return _rise([math.log1p(10.0 * e / mean) for e in energy])
    return _rise([e / mean for e in energy])


def frame_time(index: float, rate: int, hop: int = DEFAULT_HOP) -> float:
    """Time in seconds of envelope frame ``index`` (frame centre)."""
    return (index + 0.5) * hop / rate


def pick_onsets(env: list[float], rate: int, hop: int = DEFAULT_HOP, min_gap: float = 0.05,
                sensitivity: float = 1.5) -> list[Onset]:
    """Local maxima above ``mean + sensitivity * stdev``, at least ``min_gap`` seconds apart."""
    if len(env) < 3:
        return []
    threshold = statistics.fmean(env) + sensitivity * statistics.pstdev(env)
    top = max(env) or 1.0
    gap = max(1, round(min_gap * rate / hop))
    onsets: list[tuple[int, float]] = []
    for i in range(1, len(env) - 1):
        v = env[i]
        if v <= threshold or v < env[i - 1] or v < env[i + 1]:
            continue
        if onsets and i - onsets[-1][0] < gap:
            if v > onsets[-1][1]:
                onsets[-1] = (i, v)
            continue
        onsets.append((i, v))
    return [Onset(round(frame_time(i, rate, hop), 4), round(v / top, 4)) for i, v in onsets]


def detect_onsets(path: str | Path, rate: int = DEFAULT_RATE, hop: int = DEFAULT_HOP,
                  min_gap: float = 0.05, sensitivity: float = 1.5) -> list[Onset]:
    """Onsets of a sound file with time in seconds and strength 0..1."""
    samples, rate = decode_mono(path, rate)
    return pick_onsets(onset_envelope(samples, rate, hop), rate, hop, min_gap, sensitivity)


# -- tempo -------------------------------------------------------------------------------

def _autocorr(env: list[float], max_lag: int) -> list[float]:
    mean = statistics.fmean(env)
    d = array("d", (v - mean for v in env))
    n = len(d)
    ac = []
    for lag in range(min(max_lag, n - 1) + 1):
        ac.append(sum(map(mul, d[: n - lag], d[lag:])) / (n - lag))
    zero = ac[0] or 1.0
    return [v / zero for v in ac]


def _interp(values: Sequence[float], x: float) -> float:
    if x < 0 or x > len(values) - 1:
        return 0.0
    i = int(x)
    if i == len(values) - 1:
        return values[i]
    f = x - i
    return values[i] * (1 - f) + values[i + 1] * f


def _comb_parts(ac: list[float], period: float) -> tuple[float, float]:
    """Mean autocorrelation at 1..4 beat periods and at the half-period points between them."""
    on = sum(_interp(ac, k * period) for k in range(1, COMB_PERIODS + 1)) / COMB_PERIODS
    off = sum(_interp(ac, (k - 0.5) * period) for k in range(1, COMB_PERIODS + 1)) / COMB_PERIODS
    return on, off


def _prior(bpm: float) -> float:
    """Log-normal tempo prior: 1 at 120 bpm, exp(-1/2) one octave away."""
    return math.exp(-0.5 * math.log2(bpm / 120.0) ** 2)


def _smooth(env: list[float]) -> list[float]:
    out = env[:]
    for i in range(1, len(env) - 1):
        out[i] = 0.25 * env[i - 1] + 0.5 * env[i] + 0.25 * env[i + 1]
    return out


def _phase_score(env: list[float], period: float, phase: float) -> float:
    total, count, x, last = 0.0, 0, phase, len(env) - 1
    while x <= last:
        total += _interp(env, x)
        count += 1
        x += period
    return total / count if count else 0.0


def _best_phase(env: list[float], period: float, start: float, stop: float, step: float) -> tuple[float, float]:
    best = (-1.0, 0.0)
    ph = start
    while ph < stop:
        s = _phase_score(env, period, ph % period)
        if s > best[0]:
            best = (s, ph % period)
        ph += step
    return best


def estimate_tempo_from_envelope(env: list[float], rate: int, hop: int = DEFAULT_HOP,
                                 bpm_range: tuple[float, float] = (60, 180),
                                 bpm: float | None = None, accent_env: list[float] | None = None) -> TempoEstimate:
    """Tempo from an onset envelope. See the module docstring for the method.

    ``accent_env`` (an uncompressed envelope) is used for the half/double support scores.
    """
    fr = rate / hop  # envelope frames per second
    lo, hi = bpm_range
    max_lag = math.ceil(COMB_PERIODS * fr * 60 / (min(lo, bpm or lo) / 2)) + 2
    ac = _autocorr(env, max_lag)
    smooth = _smooth(env)

    def period_of(b: float) -> float:
        return fr * 60 / b

    if bpm is None:
        steps = int(round((hi - lo) / 0.1))
        coarse = max((lo + i * 0.1 for i in range(steps + 1)),
                     key=lambda b: _comb_parts(ac, period_of(b))[0] * _prior(b))
        best = (-1.0, coarse, 0.0)
        b = coarse - 1.5
        while b <= coarse + 1.5:  # joint bpm and phase on the whole envelope
            p = period_of(b)
            score, ph = _best_phase(smooth, p, 0.0, p, 0.5)
            if score > best[0]:
                best = (score, b, ph)
            b += 0.05
        _, b0, ph0 = best
        b = b0 - 0.06
        while b <= b0 + 0.06:
            p = period_of(b)
            score, ph = _best_phase(smooth, p, ph0 - 1.0, ph0 + 1.0, 0.1)
            if score > best[0]:
                best = (score, b, ph)
            b += 0.005
        _, found, phase = best
    else:
        found = float(bpm)
        p = period_of(found)
        _, ph0 = _best_phase(smooth, p, 0.0, p, 0.5)
        _, phase = _best_phase(smooth, p, ph0 - 0.5, ph0 + 0.5, 0.05)

    period_s = 60.0 / found
    offset = frame_time(phase, rate, hop) % period_s
    on, _ = _comb_parts(ac, period_of(found))
    candidates = []
    if bpm is None:
        acc = _autocorr(accent_env, max_lag) if accent_env else ac
        on, off = _comb_parts(acc, period_of(found))
        half = found / 2
        on_half = _comb_parts(acc, period_of(half))[0]
        half_score = min(1.0, max(0.0, 1 - on / on_half)) if on_half > 0 else 0.0
        double_score = min(1.0, max(0.0, off / on)) if on > 0 else 0.0
        for relation, cb, score in (("half", half, half_score), ("double", found * 2, double_score)):
            candidates.append({"bpm": round(cb, 3), "relation": relation, "score": round(score, 3),
                               "in_range": lo <= cb <= hi})
    confidence = _comb_parts(ac, period_of(found))[0]
    return TempoEstimate(round(found, 3), round(min(1.0, max(0.0, confidence)), 3), round(offset, 4), candidates,
                         round(len(env) * hop / rate, 3))


def estimate_tempo(path: str | Path, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None,
                   rate: int = DEFAULT_RATE, hop: int = DEFAULT_HOP) -> TempoEstimate:
    """Tempo, confidence, beat 0 offset and half/double candidates of a sound file.

    Pass a known ``bpm`` to find only the offset (``candidates`` is then empty).
    """
    samples, rate = decode_mono(path, rate)
    accent = onset_envelope(samples, rate, hop, compress=False) if bpm is None else None
    est = estimate_tempo_from_envelope(onset_envelope(samples, rate, hop), rate, hop, bpm_range, bpm, accent)
    est.duration = round(len(samples) / rate, 3)
    return est


# -- grid, context, markers -----------------------------------------------------------------

def offset_time(beat_offset: float | str) -> str:
    """``beat_offset`` as the edit spec time text used by both the grid and the context."""
    if isinstance(beat_offset, str):
        return beat_offset
    return f"{float(beat_offset):.4f}s"


def beat_grid(bpm: float, beat_offset: float | str, duration: float, fps: float, tempo_map=None) -> list[int]:
    """Timeline frames of every beat that starts before ``duration`` seconds.

    Each frame comes from its index through ``mcp_kdenlive.edit.positions.beat_frame``.
    ``tempo_map`` (a ``meter.TempoMap`` or a ``[[from_s, offset_s], ...]`` list) adds its
    local step corrections.
    """
    offset = offset_time(beat_offset)
    first = float(offset[:-1]) if offset.endswith("s") else 0.0
    count = max(0, math.ceil((duration - first) * bpm / 60))
    corrections = tempo_map.corrections() if hasattr(tempo_map, "corrections") else tempo_map
    return [beat_frame(n, fps, bpm, offset, corrections) for n in range(count)]


def spec_context(path: str | Path, fps: float, bpm: float | None = None, tempo_map=None) -> dict:
    """Context for ``mcp_kdenlive.edit.apply_edit`` so ``beat:<n>`` resolves on this file.

    With ``tempo_map`` (from ``audio_analysis.tempo_map``) the context is its grid, bar data
    and ``beat_corrections``; ``path`` and ``bpm`` are then not read.
    """
    if tempo_map is not None:
        return tempo_map.context()
    est = estimate_tempo(path, bpm=bpm)
    return {"bpm": est.bpm, "beat_offset": offset_time(est.beat_offset)}


def beat_markers(path: str | Path, fps: float, every: int | None = 4, label: str = "bar", color: str = "Purple",
                 bpm: float | None = None, tempo_map=None, unreliable: str = "skip") -> list[dict]:
    """Edit spec markers, one per ``every`` beats: ``{"at", "label": "<label> <k>", "color"}``.

    Labels are numbered from 1 so each is unique and works as a ``marker:<label>`` anchor.
    With ``tempo_map``, markers start on the first downbeat, ``every=None`` means one per bar,
    and windows that are not reliable are skipped or flagged (``unreliable``).
    """
    if unreliable not in ("skip", "flag"):
        raise ValueError("unreliable must be 'skip' or 'flag'")
    duration = probe(path)["duration"]
    if tempo_map is None:
        est = estimate_tempo(path, bpm=bpm)
        frames = beat_grid(est.bpm, est.beat_offset, duration or est.duration, fps)
        return [{"at": f, "label": f"{label} {k + 1}", "color": color}
                for k, f in enumerate(frames[::max(1, every or 4)])]
    m = tempo_map.meter
    frames = beat_grid(m.bpm, m.beat_offset, duration or m.duration, fps, tempo_map)
    first = round((m.downbeat_offset - m.beat_offset) / m.period) % max(1, m.beats_per_bar)
    out = []
    for k, f in enumerate(frames[first::max(1, every or m.beats_per_bar)]):
        text = f"{label} {k + 1}"
        if not tempo_map.reliable_at(f / fps):
            if unreliable == "skip":
                continue
            text += " (grid not reliable)"
        out.append({"at": f, "label": text, "color": color})
    return out
