"""Tests for mcp_kdenlive.audio_analysis.meter on generated drum patterns.

Needs ffmpeg/ffprobe on PATH and numpy; skipped without them. Files go to AUDIO_TMP
(default: a folder in the test run's own temp folder, so two runs at once never share it).
"""

import os
import shutil
import sys
import wave
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

np = pytest.importorskip("numpy")

from mcp_kdenlive.audio_analysis import analyse_meter, beat_grid, beat_markers, spec_context, tempo_map  # noqa: E402
from mcp_kdenlive.edit import beat_frame, normalize  # noqa: E402

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are needed on PATH")

TMP = Path(os.environ.get("AUDIO_TMP", r"F:\kdenlive-work\tmp\audio"))
RATE = 22050
FPS = 25
PULSE_BPM = 150.0
P = 60.0 / PULSE_BPM  # 0.4 s


def write(name: str, x) -> Path:
    TMP.mkdir(parents=True, exist_ok=True)
    path = TMP / name
    data = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(data)
    return path


def _hat(rng):
    n = int(0.03 * RATE)
    return 0.35 * rng.standard_normal(n) * np.exp(-np.arange(n) / (0.006 * RATE))


def _kick():
    n = int(0.15 * RATE)
    t = np.arange(n) / RATE
    return 0.9 * np.sin(2 * np.pi * 55 * t) * np.exp(-t / 0.05)


def drums(seconds: float, shift=lambda t: 0.0, start: float = 0.0, seed: int = 1):
    """Hats on every pulse, kick on every second pulse, from ``start``; ``shift(t)`` moves hits."""
    rng = np.random.default_rng(seed)
    x = np.zeros(int(seconds * RATE))
    hat, kick = _hat(rng), _kick()
    k = 0
    while True:
        t = start + 0.1 + k * P
        t += shift(t)
        i = int(round(t * RATE))
        if i + len(kick) >= len(x):
            break
        x[i:i + len(hat)] += hat
        if k % 2 == 0:
            x[i:i + len(kick)] += kick
        k += 1
    return x


@pytest.fixture(scope="module")
def plain():
    return write("meter_plain.wav", drums(40))


def test_kick_every_second_pulse_gives_the_slower_tempo_with_four_beats_per_bar(plain):
    m = analyse_meter(plain)
    assert abs(m.pulse_bpm - PULSE_BPM) < 0.3
    assert abs(m.bpm - PULSE_BPM / 2) < 0.2 and m.beats_per_bar == 4
    assert abs(m.bar_period - 4 * 2 * P) < 0.01
    # downbeat on a kick: kicks sit at 0.1 + 2kP
    assert abs(((m.downbeat_offset - 0.1) / (2 * P)) - round((m.downbeat_offset - 0.1) / (2 * P))) < 0.04
    rels = {c["relation"]: c for c in m.candidates}
    assert rels["chosen"]["beats_per_low_band_cycle"] == 4.0 and rels["double"]["beats_per_low_band_cycle"] == 8.0
    assert set(m.low_band_repeat) == {1, 2, 4, 8, 16}


def test_shifted_middle_third_is_off_grid_by_half_a_pulse():
    shifted = write("meter_shifted.wav", drums(45, shift=lambda t: P / 2 if 15 <= t < 30 else 0.0))
    tm = tempo_map(shifted)
    by_start = {w.start: w for w in tm.windows}
    assert abs(by_start[0.0].offset) < 0.015 and by_start[0.0].reliable
    assert abs(by_start[30.0].offset) < 0.015 and by_start[30.0].reliable
    mid = by_start[15.0]
    assert abs(abs(mid.offset) - P / 2) < 0.015, mid
    assert mid.clarity >= tm.min_clarity and not mid.reliable and "off the constant grid" in mid.note
    # the correction moves beats in the middle third by half a pulse, in the grid and in the edit spec alike
    ctx = spec_context(shifted, FPS, tempo_map=tm)
    m = tm.meter
    n = next(n for n in range(200) if 20 <= m.beat_offset + n * m.period < 25)
    plain_frame = beat_frame(n, FPS, m.bpm, ctx["beat_offset"])
    corrected = beat_frame(n, FPS, m.bpm, ctx["beat_offset"], ctx["beat_corrections"])
    assert abs(abs(corrected - plain_frame) - P / 2 * FPS) <= 1
    assert beat_grid(m.bpm, m.beat_offset, 45, FPS, tm)[n] == corrected
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "a", "source": "a.mp4", "track": "V1", "start": f"beat:{n}", "duration": 10}]}
    assert normalize(spec, FPS, ctx)["clips"][0]["start"] == corrected


def test_silent_intro_is_unreliable_and_gets_no_markers():
    x = drums(45, start=15.0)
    path = write("meter_intro.wav", x)
    tm = tempo_map(path)
    first = tm.windows[0]
    assert first.start == 0.0 and not first.reliable and first.clarity < tm.min_clarity
    assert "pulse unclear" in first.note
    assert all(w.reliable for w in tm.windows if w.start >= 15.0)
    markers = beat_markers(path, FPS, tempo_map=tm)
    assert markers and all(mk["at"] / FPS > 7.5 for mk in markers)
    flagged = beat_markers(path, FPS, tempo_map=tm, unreliable="flag")
    assert any(mk["label"].endswith("(grid not reliable)") for mk in flagged)
    assert len({mk["label"] for mk in flagged}) == len(flagged)


def test_beat_frame_corrections_are_steps():
    corr = [[0.0, 0.0], [10.0, 0.2]]
    assert beat_frame(0, 25, 60, "0s", corr) == 0
    assert beat_frame(9, 25, 60, "0s", corr) == 225
    assert beat_frame(10, 25, 60, "0s", corr) == 255
    assert beat_frame(10, 25, 60, "0s") == 250


def test_no_bass_keeps_the_estimated_tempo():
    rng = np.random.default_rng(3)
    x = np.zeros(int(20 * RATE))
    hat = _hat(rng)
    for k in range(int(19.5 / 0.5)):
        i = int(round((0.2 + k * 0.5) * RATE))
        x[i:i + len(hat)] += hat
    m = analyse_meter(write("meter_hats.wav", x))
    assert not m.low_band_evidence and abs(m.bpm - 120) < 0.5 and m.beats_per_bar == 4
    assert abs(m.downbeat_offset - m.beat_offset) < 1e-9


def _snare(rng):
    n = int(0.12 * RATE)
    t = np.arange(n) / RATE
    return (0.6 * rng.standard_normal(n) + 0.4 * np.sin(2 * np.pi * 190 * t)) * np.exp(-t / 0.03)


def test_kick_every_beat_and_snare_every_fourth_gives_four_beats_and_a_first_bar_downbeat():
    rng = np.random.default_rng(3)
    beat = 60.0 / 100.0
    x = np.zeros(int(40 * RATE))
    kick, snare = _kick(), _snare(rng)
    k = 0
    while True:
        i = int(round((0.37 + k * beat) * RATE))
        if i + len(kick) >= len(x):
            break
        x[i:i + len(kick)] += kick
        if k % 4 == 2:  # the marked beat: snare on the third beat, at 0.37 + 1.2 s
            x[i:i + len(snare)] += snare
        k += 1
    m = analyse_meter(write("meter_snare4.wav", x))
    assert abs(m.bpm - 100) < 0.3 and m.beats_per_bar == 4 and abs(m.bar_period - 2.4) < 0.01
    assert m.bar_scores[4] == max(m.bar_scores.values()) and m.bar_confidence >= 0.5 and m.note == ""
    assert m.downbeat_offset < m.bar_period  # first bar start in the file
    assert abs(m.downbeat_offset - 1.57) < 0.03  # the marked (snare) beat counts as beat 1


def _pattern(seconds: float, beat: float, start: float, kick_every: int, snare_every: int | None, hats: bool,
             seed: int = 5):
    rng = np.random.default_rng(seed)
    x = np.zeros(int(seconds * RATE))
    kick, snare, hat = _kick(), _snare(rng), _hat(rng)
    k = 0
    while True:
        i = int(round((start + k * beat) * RATE))
        if i + len(kick) >= len(x):
            break
        if k % kick_every == 0:
            x[i:i + len(kick)] += kick
        if snare_every and k % snare_every == snare_every - 1:
            x[i:i + len(snare)] += snare
        if hats:
            j = int(round((start + (k + 0.5) * beat) * RATE))
            if j + len(hat) < len(x):
                x[j:j + len(hat)] += hat
        k += 1
    return x


def test_no_bar_evidence_keeps_the_estimated_tempo():
    # kick on every beat at 140 bpm, hats between, a snare-like hit every fourth beat
    m = analyse_meter(write("meter_140.wav", _pattern(40, 60 / 140, 0.2, 1, 4, True)))
    assert abs(m.bpm - 140) < 0.3, (m.bpm, m.note)
    assert any(abs(c["bpm"] - 70) < 0.3 for c in m.candidates)


def test_bass_once_per_eight_pulses_still_halves():
    # song.wav style: a hit on every pulse (150 per minute), bass once per 8 pulses
    pulse = 60 / 150
    x = _pattern(40, pulse, 0.1, 8, None, False)
    rng = np.random.default_rng(9)
    hat = _hat(rng)
    for k in range(int(39 / pulse)):
        i = int(round((0.1 + k * pulse) * RATE))
        x[i:i + len(hat)] += hat
    m = analyse_meter(write("meter_bass8.wav", x))
    assert abs(m.bpm - 75) < 0.3 and m.beats_per_bar == 4, (m.bpm, m.beats_per_bar, m.bar_confidence, m.note)
    assert m.bar_confidence >= 0.5 and "octave not verified" not in m.note
