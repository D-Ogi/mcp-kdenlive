"""Bar-level meter and a local tempo map, so an editor can trust the beat grid (task 8 part B).

Needs numpy (a stated requirement of this module only; ``rhythm`` and ``levels`` stay
standard library). Rules implemented here:

- Pulse: the fast pulse comes from ``rhythm.estimate_tempo_from_envelope`` (same envelope:
  frames of 128 samples at 11025 Hz, rise of ``log1p(10 * e / mean)``). If double the
  estimate is still inside ``bpm_range``, the doubled value is the pulse used for counting,
  so the octave rule below sees the fastest level the range allows.
- Octave rule: the low band (below 150 Hz, cut in the FFT domain) gets the same rise
  envelope. Its autocorrelation (mean removed, normalised to lag 0) is read at 2, 4 and 8
  pulses as a repeat strength: the best value within +-3 % of the lag minus the mean of
  the values half a pulse before and after it. The bar-level cycle is the longest of these
  lags whose strength is at least half the strongest, because a pattern that repeats every
  2 pulses also repeats every 8, and the longest clear repeat is taken as the bar. (So a
  kick on every pulse also reads as a bar of 8 pulses; pass ``bpm`` when that is wrong.)
  Without bass evidence (low band below 2 % of the signal energy, or no repeat strength
  of at least 0.03) the estimator's own tempo is kept with 4 beats per bar, and
  ``low_band_evidence`` is false; the first downbeat is then beat 0 of the grid.
  The tempo is
  the one that puts 4 beats in that cycle: ``bpm = 4 * 60 / cycle``. When that is outside
  ``bpm_range``, the tempo is halved or doubled into the range and ``beats_per_bar``
  becomes 2 or 8. ``candidates`` lists half, chosen and double tempo with the low-band and
  full-band evidence for each.
- Octave check: the octave rule may replace the estimator's tempo only with bar evidence:
  the rule's cycle is 4 beats without a range fold, the bar decided below at that tempo is
  4 beats, and its ``bar_confidence`` is at least ``OCTAVE_MIN_CONFIDENCE`` (0.5). Otherwise
  the estimator's tempo is kept, ``note`` says the octave is not verified, and the half and
  double tempos are in ``candidates``. A known ``bpm`` is never changed.
- Bar (``beats_per_bar``), decided after the tempo with all bands (full band and low band):
  for n in 2, 4 and 8 beats the bar contrast is the repeat strength at n beats minus the
  repeat strength at n/2 beats, summed over both bands: a bar is where the music repeats
  more strongly than at half the bar. The largest contrast wins; 4 wins when its contrast
  is within ``BAR_MARGIN`` (15 % of the best, at least 0.01) of the best, because a
  2-bar phrase also repeats and 4 is the common bar. With no positive contrast, 4 is
  assumed and ``bar_confidence`` is 0. ``bar_scores`` lists the contrasts.
- Downbeat: each band is folded at the bar period on the beat positions of the constant
  grid. The beat that differs most from the median of the others (relative to the band's
  mean) in the band where that difference is largest is the marked beat, and it is taken as
  beat 1. The first bar start is that beat's position modulo the bar, so it lies in the first
  bar of the file (``downbeat_offset``). When no beat differs by 3 % or more, the first beat
  of the grid is the downbeat, 4 beats per bar are assumed, and ``bar_confidence`` is 0.
  ``beat_offset`` is the downbeat modulo one beat.
- ``bar_confidence``: the same bar and downbeat rules run on 15 s windows every 7.5 s; the
  value is the share of windows that agree with the whole file (same bar length, downbeat
  within half a beat). Below 0.5, ``note`` says the bar is not certain.
- Tempo map: windows of ``window`` seconds every ``hop`` seconds (15 s and 7.5 s). In each
  window the smoothed full-band envelope is folded at the pulse period for phases in 2 ms
  steps; the strongest phase minus the constant grid's phase, wrapped to half a pulse
  either way, is the window's ``offset`` in seconds. ``clarity`` is
  ``(max - mean) / max`` of that phase curve, 0..1 (0 for silence). A window is reliable
  when ``clarity >= min_clarity`` (0.35) and ``|offset| <= max_offset`` (0.05 s).
- Corrections: every window with enough clarity (whatever its offset) gives a step: its
  offset applies from the midpoint to the window before it until the midpoint to the next
  one. Steps, not a ramp, because a shift in music is usually an edit, not a drift. The
  steps go to the edit spec as ``context["beat_corrections"] = [[from_s, offset_s], ...]``
  and ``edit.positions.beat_frame`` adds them to beat times.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .decode import decode_mono
from .rhythm import DEFAULT_HOP, DEFAULT_RATE, estimate_tempo_from_envelope, offset_time

LOW_BAND_HZ = 150.0
CYCLE_PULSES = (2, 4, 8)
REPEAT_SHARE = 0.5
MIN_LOW_SHARE, MIN_REPEAT = 0.02, 0.03
BAR_BEATS, BAR_MARGIN, MIN_MARK, MIN_BAR_CONFIDENCE = (2, 4, 8), 0.15, 0.03, 0.5
OCTAVE_MIN_CONFIDENCE = 0.5


def _np():
    try:
        import numpy
    except ImportError as exc:  # pragma: no cover - depends on the installation
        raise ImportError("audio_analysis.meter needs numpy; install it with 'pip install numpy'") from exc
    return numpy


@dataclass
class Meter:
    """Result of ``analyse_meter``. Times in seconds."""

    bpm: float
    beats_per_bar: int
    bar_period: float
    beat_offset: float
    downbeat_offset: float
    pulse_bpm: float
    confidence: float
    candidates: list[dict] = field(default_factory=list)
    low_band_repeat: dict = field(default_factory=dict)  # repeat strength at 1, 2, 4, 8, 16 pulses
    low_band_evidence: bool = True
    duration: float = 0.0
    bar_confidence: float = 0.0     # share of 15 s windows that agree with the bar and downbeat, 0..1
    bar_scores: dict = field(default_factory=dict)  # bar contrast at 2, 4, 8 beats, all bands
    note: str = ""

    @property
    def period(self) -> float:
        return 60.0 / self.bpm


@dataclass
class TempoWindow:
    """One window of ``tempo_map``: offset of the pulse from the constant grid, and clarity."""

    start: float
    end: float
    offset: float
    clarity: float
    reliable: bool
    note: str = ""

    @property
    def centre(self) -> float:
        return (self.start + self.end) / 2


@dataclass
class TempoMap:
    """Constant grid (``meter``) plus local corrections per window."""

    meter: Meter
    windows: list[TempoWindow]
    min_clarity: float
    max_offset: float

    def corrections(self) -> list[list[float]]:
        """``[[from_s, offset_s], ...]``: step corrections from the windows with enough clarity."""
        used = [w for w in self.windows if w.clarity >= self.min_clarity]
        out = []
        for i, w in enumerate(used):
            start = 0.0 if i == 0 else (used[i - 1].centre + w.centre) / 2
            out.append([round(start, 3), round(w.offset, 4)])
        return out

    def reliable_at(self, t: float) -> bool:
        """True if the window whose centre is nearest to ``t`` is reliable."""
        if not self.windows:
            return False
        return min(self.windows, key=lambda w: abs(w.centre - t)).reliable

    def context(self) -> dict:
        """Edit spec context: constant grid, bar data and the corrections."""
        m = self.meter
        return {"bpm": m.bpm, "beat_offset": offset_time(m.beat_offset), "beats_per_bar": m.beats_per_bar,
                "downbeat_offset": offset_time(m.downbeat_offset), "beat_corrections": self.corrections()}


# -- signals ----------------------------------------------------------------------------------

def _rise_env(np, sig, hop: int):
    n = len(sig) // hop
    if n == 0:
        return np.zeros(0), np.zeros(0)
    e = (sig[: n * hop].reshape(n, hop) ** 2).mean(1)
    mean = e.mean() or 1e-12
    comp = np.concatenate([[0.0], np.maximum(0.0, np.diff(np.log1p(10.0 * e / mean)))])
    raw = np.concatenate([[0.0], np.maximum(0.0, np.diff(e / mean))])
    return comp, raw


def _signals(path: str | Path, rate: int, hop: int):
    np = _np()
    samples, rate = decode_mono(path, rate)
    x = np.asarray(samples, dtype=np.float64)
    full, raw = _rise_env(np, x, hop)
    spec = np.fft.rfft(x)
    spec[np.fft.rfftfreq(len(x), 1.0 / rate) > LOW_BAND_HZ] = 0
    low_sig = np.fft.irfft(spec, len(x))
    low, _ = _rise_env(np, low_sig, hop)
    share = float((low_sig ** 2).sum() / ((x ** 2).sum() or 1e-12))
    return np, full, raw, low, rate, len(x) / rate, share


def _ac_at(np, env, lag_frames: float) -> float:
    """Best normalised autocorrelation within +-3 % of ``lag_frames``."""
    d = env - env.mean()
    var = d.var()
    if var <= 0:
        return 0.0
    best = -1.0
    # half-frame steps at most: a sharp peak falls between wider steps at long lags
    count = max(13, int(np.ceil(lag_frames * 0.06 / 0.5)) + 1)
    for lag in np.linspace(lag_frames * 0.97, lag_frames * 1.03, count):
        i = int(lag)
        if i + 2 >= len(d):
            continue
        f = lag - i
        a = np.dot(d[: -i - 1], (1 - f) * d[i:-1] + f * d[i + 1:]) / (len(d) - i - 1) / var
        best = max(best, float(a))
    return best


def _ac_exact(np, env, lag_frames: float) -> float:
    d = env - env.mean()
    var = d.var()
    i = int(lag_frames)
    if var <= 0 or i + 2 >= len(d):
        return 0.0
    f = lag_frames - i
    return float(np.dot(d[: -i - 1], (1 - f) * d[i:-1] + f * d[i + 1:]) / (len(d) - i - 1) / var)


def _repeat_strength(np, env, lag_frames: float, pulse_frames: float) -> float:
    off = 0.5 * (_ac_exact(np, env, lag_frames - pulse_frames / 2) + _ac_exact(np, env, lag_frames + pulse_frames / 2))
    return _ac_at(np, env, lag_frames) - off


def _smooth(np, env):
    return np.convolve(env, [0.25, 0.5, 0.25], "same") if len(env) > 2 else env


def _fold(np, env, fr: float, period_s: float, phases_s, t0: float = 0.0, t1: float | None = None):
    """Mean of ``env`` at ``phase + k * period`` inside ``[t0, t1)`` for each phase (seconds)."""
    t1 = len(env) / fr if t1 is None else t1
    idx = np.arange(len(env))
    out = []
    for ph in phases_s:
        first = t0 + ((ph - t0) % period_s)
        ts = np.arange(first, t1, period_s)
        out.append(float(np.interp(ts * fr - 0.5, idx, env).mean()) if len(ts) else 0.0)
    return np.asarray(out)


# -- bar --------------------------------------------------------------------------------------

def _bar_length(np, envs, fr: float, beat_s: float, a: int = 0, b: int | None = None) -> tuple[int, dict]:
    scores = {}
    for n in BAR_BEATS:
        total = 0.0
        for env in envs:
            seg = env[a:b]
            total += (_repeat_strength(np, seg, n * beat_s * fr, beat_s * fr)
                      - _repeat_strength(np, seg, n / 2 * beat_s * fr, beat_s * fr))
        scores[n] = round(total, 4)
    best = max(scores, key=scores.get)
    if scores[best] <= 0 or scores[4] >= scores[best] - max(0.01, BAR_MARGIN * abs(scores[best])):
        best = 4  # no contrast at all, or 4 is about as good: the common bar
    return best, scores


def _downbeat(np, envs, fr: float, beat_s: float, first_beat: float, n: int, t0: float = 0.0,
              t1: float | None = None) -> float | None:
    """Phase (seconds, below one bar) of the marked beat, or None when no beat stands out."""
    bar_s = n * beat_s
    positions = [first_beat + j * beat_s for j in range(n)]
    best, mark = MIN_MARK, None
    for env in envs:
        v = _fold(np, _smooth(np, env), fr, bar_s, positions, t0, t1)
        mean = float(v.mean())
        if mean <= 1e-9:
            continue
        for j in range(n):
            others = np.delete(v, j)
            d = abs(float(v[j]) - float(np.median(others))) / mean
            if d > best:
                best, mark = d, j
    return None if mark is None else positions[mark] % bar_s


def _soft(np, env):
    """Envelope smoothed over about 5 frames, so a hit's height does not depend on where it
    falls inside a frame (that aliasing makes some long lags look weaker than others)."""
    k = np.array([1.0, 2.0, 3.0, 2.0, 1.0]) / 9.0
    return np.convolve(env, k, "same") if len(env) > 4 else env


def _bar(np, full, low, fr: float, beat_s: float, first_beat: float, duration: float):
    envs = (_soft(np, full), _soft(np, low))
    n, scores = _bar_length(np, envs, fr, beat_s)
    phase = _downbeat(np, envs, fr, beat_s, first_beat, n) if scores[n] > 0 else None
    if phase is None:  # no contrast, or no beat marked at that length: the bar is not evidenced
        why = ("no bar contrast at 2, 4 or 8 beats" if scores[n] <= 0 else
               f"no beat is marked in a bar of {n} beats")
        return 4, first_beat % (4 * beat_s), 0.0, scores, (
            f"bar not certain: {why}; 4 beats per bar and the first beat of the grid are assumed; "
            "pass the bar if you know it")
    downbeat = phase
    bar_s = n * beat_s
    agree = total = 0
    start = 0.0
    while start == 0.0 or start + 7.5 <= duration:
        end = min(duration, start + 15.0)
        if end - start >= 2 * bar_s:
            total += 1
            wn, _ = _bar_length(np, envs, fr, beat_s, int(start * fr), int(end * fr))
            wp = _downbeat(np, envs, fr, beat_s, first_beat, n, start, end)
            diff = bar_s if wp is None else abs(((wp - downbeat) + bar_s / 2) % bar_s - bar_s / 2)
            agree += wn == n and diff < beat_s / 2
        start += 7.5
    confidence = agree / total if total else 0.0
    note = ""
    if confidence < MIN_BAR_CONFIDENCE:
        note = (f"bar not certain: {agree} of {total} window(s) of 15 s agree on {n} beats per bar with this "
                "downbeat; pass the bar if you know it")
    return n, downbeat % bar_s, round(confidence, 3), scores, note


# -- meter ------------------------------------------------------------------------------------

def _meter(np, full, raw, low, rate, hop, duration, bpm_range, bpm, low_share) -> Meter:
    fr = rate / hop
    lo, hi = bpm_range
    est = estimate_tempo_from_envelope(full.tolist(), rate, hop, bpm_range, bpm, raw.tolist() if bpm is None else None)
    pulse = est.bpm * 2 if (bpm is None and est.bpm * 2 <= hi) else est.bpm
    p_s = 60.0 / pulse
    low_ac = {m: round(_repeat_strength(np, low, m * p_s * fr, p_s * fr), 4) for m in (1, 2, 4, 8, 16)}
    best = max(low_ac[m] for m in CYCLE_PULSES)
    cycle = max(m for m in CYCLE_PULSES if low_ac[m] >= REPEAT_SHARE * best) if best > 0 else 4
    evidence = low_share >= MIN_LOW_SHARE and best >= MIN_REPEAT
    if bpm is not None:
        chosen, per_cycle = float(bpm), cycle if evidence else 4
    elif not evidence:
        chosen, per_cycle = est.bpm, 4
        cycle = 4 * pulse / chosen
    else:
        chosen, per_cycle = pulse * 4 / cycle, 4
        while chosen < lo and per_cycle > 1:
            chosen, per_cycle = chosen * 2, per_cycle * 2
        while chosen > hi and per_cycle > 1:
            chosen, per_cycle = chosen / 2, per_cycle // 2
    def bar_at(tempo: float):
        beat = 60.0 / tempo
        first = est.beat_offset % beat
        if evidence:
            grid_phase = est.beat_offset % p_s
            steps = max(1, round(beat / p_s))
            folded = _fold(np, _smooth(np, low), fr, beat, [grid_phase + j * p_s for j in range(steps)])
            first = (grid_phase + int(folded.argmax()) * p_s) % beat
        return _bar(np, full, low, fr, beat, first, duration)

    bar = bar_at(chosen)
    octave_note = ""
    if bpm is None and abs(chosen / est.bpm - 1) > 0.01:
        # The octave rule may move away from the estimator only with real bar evidence: a bar
        # of 4 beats that is also the low-band cycle, with bar_confidence >= OCTAVE_MIN_CONFIDENCE.
        if not (per_cycle == 4 and bar[0] == 4 and bar[2] >= OCTAVE_MIN_CONFIDENCE):
            other = chosen
            chosen = est.bpm
            bar = bar_at(chosen)
            octave_note = (f"octave not verified: no bar evidence for {other:.3f} bpm (the octave rule's choice), "
                           f"so the estimator's {chosen:.3f} bpm is kept; {other:.3f} is listed in candidates")
    candidates = []
    for rel, b in (("half", chosen / 2), ("chosen", chosen), ("double", chosen * 2)):
        beat_s = 60.0 / b
        candidates.append({
            "bpm": round(b, 3), "relation": rel, "in_range": lo <= b <= hi,
            "beats_per_low_band_cycle": round(cycle * p_s / beat_s, 2),
            "low_band_repeat_at_4_beats": round(_repeat_strength(np, low, 4 * beat_s * fr, p_s * fr), 4),
            "full_band_ac_at_1_beat": round(_ac_at(np, full, beat_s * fr), 4),
        })
    beat_s = 60.0 / chosen
    n, downbeat, bar_conf, bar_scores, note = bar
    note = "; ".join(x for x in (octave_note, note) if x)
    bar_s = n * beat_s
    return Meter(round(chosen, 3), int(n), round(bar_s, 4), round(downbeat % beat_s, 4), round(downbeat, 4),
                 round(pulse, 3), est.confidence, candidates, low_ac, evidence, round(duration, 3),
                 bar_conf, bar_scores, note)


def analyse_meter(path: str | Path, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None,
                  rate: int = DEFAULT_RATE, hop: int = DEFAULT_HOP) -> Meter:
    """Tempo with the octave rule, beats per bar, bar period and first downbeat of a sound file.

    Pass a known ``bpm`` to keep that tempo and find only the bar and the downbeat.
    """
    np, full, raw, low, rate, duration, share = _signals(path, rate, hop)
    return _meter(np, full, raw, low, rate, hop, duration, bpm_range, bpm, share)


# -- tempo map --------------------------------------------------------------------------------

def tempo_map(path: str | Path, window: float = 15.0, hop_s: float = 7.5, min_clarity: float = 0.35,
              max_offset: float = 0.05, bpm_range: tuple[float, float] = (60, 180), bpm: float | None = None,
              rate: int = DEFAULT_RATE, hop: int = DEFAULT_HOP) -> TempoMap:
    """Constant grid plus, per window, the pulse's offset from it and a clarity score 0..1.

    Windows with ``clarity < min_clarity`` or ``|offset| > max_offset`` are marked not reliable.
    """
    np, full, raw, low, rate, duration, share = _signals(path, rate, hop)
    meter = _meter(np, full, raw, low, rate, hop, duration, bpm_range, bpm, share)
    fr = rate / hop
    p_s = 60.0 / meter.pulse_bpm
    grid_phase = meter.beat_offset % p_s
    env = _smooth(np, full)
    phases = np.arange(0.0, p_s, 0.002)
    windows = []
    start = 0.0
    while start == 0.0 or start + window / 2 <= duration:
        end = min(duration, start + window)
        curve = _fold(np, env, fr, p_s, phases, start, end)
        top = float(curve.max()) if len(curve) else 0.0
        clarity = 0.0 if top <= 1e-9 else max(0.0, min(1.0, (top - float(curve.mean())) / top))
        offset = ((float(phases[int(curve.argmax())]) - grid_phase + p_s / 2) % p_s) - p_s / 2 if top > 1e-9 else 0.0
        notes = []
        if clarity < min_clarity:
            notes.append(f"grid not reliable here: pulse unclear (clarity {clarity:.2f} < {min_clarity})")
        if abs(offset) > max_offset and clarity >= min_clarity:
            notes.append(f"grid not reliable here: pulse is {offset * 1000:+.0f} ms off the constant grid")
        windows.append(TempoWindow(round(start, 3), round(end, 3), round(offset, 4), round(clarity, 3),
                                   not notes, "; ".join(notes)))
        start += hop_s
    return TempoMap(meter, windows, min_clarity, max_offset)
