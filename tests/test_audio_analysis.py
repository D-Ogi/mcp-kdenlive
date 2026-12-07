"""Tests for mcp_kdenlive.audio_analysis on generated signals (wave module, no real music).

Needs ffmpeg and ffprobe on PATH; skipped without them. Test files go to AUDIO_TMP
(default: a folder in the test run's own temp folder, so two runs at once never share it).
"""

import math
import os
import shutil
import struct
import sys
import wave
from fractions import Fraction
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.audio_analysis import (ToolMissingError, beat_grid, beat_markers, check_levels,  # noqa: E402
                                         decode_mono, detect_onsets, estimate_tempo, hit_start_frame, loudness,
                                         peak_time, spec_context)
from mcp_kdenlive.audio_analysis import decode as decode_module  # noqa: E402
from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, format_problems  # noqa: E402
from mcp_kdenlive.edit.spec import round_half_up  # noqa: E402

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")),
                                reason="ffmpeg and ffprobe are needed on PATH")

TMP = Path(os.environ.get("AUDIO_TMP", r"F:\kdenlive-work\tmp\audio"))
FPS = 25


# -- signal generators ---------------------------------------------------------------------

def write_wav(name, channels, rate, frames):
    """frames: list of per-sample tuples (one float per channel, -1..1)."""
    TMP.mkdir(parents=True, exist_ok=True)
    path = TMP / name
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        data = bytearray()
        for frame in frames:
            for v in frame:
                data += struct.pack("<h", max(-32768, min(32767, int(round(v * 32767)))))
        w.writeframes(bytes(data))
    return path


def click_track(name, bpm, offset, seconds=32.0, rate=22050, accent=None, offbeat=None):
    """Clicks at round(offset*rate + n*period*rate); with accent, every second click is quieter.

    With offbeat, an extra click of that gain sits halfway between beats.
    """
    total = int(seconds * rate)
    buf = [0.0] * total
    period = 60.0 / bpm * rate
    click = [0.8 * math.sin(2 * math.pi * 2000 * i / rate) * math.exp(-i / (0.002 * rate)) for i in range(220)]
    n = 0
    while True:
        start = round(offset * rate + n * period)
        if start + len(click) >= total:
            break
        gain = accent if (accent is not None and n % 2 == 1) else 1.0
        for i, v in enumerate(click):
            buf[start + i] += gain * v
        mid = round(offset * rate + (n + 0.5) * period)
        if offbeat is not None and mid + len(click) < total:
            for i, v in enumerate(click):
                buf[mid + i] += offbeat * v
        n += 1
    return write_wav(name, 1, rate, [(v,) for v in buf])


def sine(name, dbfs, seconds=10.0, rate=48000, freq=1000.0, channels=2):
    amp = 10 ** (dbfs / 20)
    frames = []
    for i in range(int(seconds * rate)):
        v = amp * math.sin(2 * math.pi * freq * i / rate)
        frames.append((v,) * channels)
    return write_wav(name, channels, rate, frames)


def circular_diff(a, b, period):
    d = (a - b) % period
    return min(d, period - d)


# -- tempo -----------------------------------------------------------------------------------

@pytest.mark.parametrize("bpm, offset", [(90, 0.31), (120, 0.15), (128, 0.2)])
def test_tempo_and_offset_of_click_tracks(bpm, offset):
    path = click_track(f"click_{bpm}.wav", bpm, offset)
    est = estimate_tempo(path)
    assert abs(est.bpm - bpm) <= 1.0, est
    assert circular_diff(est.beat_offset, offset, 60 / bpm) <= 1 / FPS, est
    assert est.confidence > 0.5
    assert [c["relation"] for c in est.candidates] == ["half", "double"]
    assert est.candidates[0]["bpm"] == pytest.approx(est.bpm / 2, abs=0.01)
    assert 0 <= est.beat_offset < 60 / est.bpm


def test_128_bpm_grid_has_no_drift_over_64_beats():
    bpm, offset = 128, 0.2
    path = click_track("click_128_grid.wav", bpm, offset, seconds=34)
    est = estimate_tempo(path)
    grid = beat_grid(est.bpm, est.beat_offset, 34, FPS)[:64]
    truth = [round_half_up((Fraction(str(offset)) + n * Fraction(60, bpm)) * FPS) for n in range(64)]
    diffs = [g - t for g, t in zip(grid, truth)]
    assert len(grid) == 64 and max(map(abs, diffs)) <= 1, diffs
    assert sum(1 for d in diffs if d) <= 4, diffs  # only exact-half beats (192.5 ...) may flip
    drift = 64 * abs(60 / est.bpm - 60 / bpm) * FPS
    assert drift < 0.5, (est.bpm, drift)
    assert beat_grid(bpm, offset, 34, FPS)[:64] == truth  # same helper as the edit spec


def test_accented_click_track_keeps_base_tempo_and_reports_half():
    plain = estimate_tempo(click_track("click_140_plain.wav", 140, 0.1))
    # Every second click at -8 dB. Half support is 1 - on(T)/on(T/2), at most 0.5.
    accented = estimate_tempo(click_track("click_140_accent.wav", 140, 0.1, accent=0.4))
    assert abs(accented.bpm - 140) <= 1, accented
    half_plain = plain.candidates[0]
    half_accent = accented.candidates[0]
    assert half_accent["relation"] == "half" and half_accent["bpm"] == pytest.approx(70, abs=0.6)
    assert half_plain["score"] < 0.05
    assert half_accent["score"] > half_plain["score"] + 0.2, (half_plain, half_accent)
    deep = estimate_tempo(click_track("click_140_deep_accent.wav", 140, 0.1, accent=0.05))
    assert abs(deep.bpm - 140) <= 1 and deep.candidates[0]["score"] > half_accent["score"]


def test_offbeat_clicks_raise_double_support_and_keep_base_tempo():
    plain = estimate_tempo(click_track("click_120_plain.wav", 120, 0.1))
    # Off-beat clicks at -6 dB; double support is about their energy ratio to the beats.
    busy = estimate_tempo(click_track("click_120_offbeat.wav", 120, 0.1, offbeat=0.5))
    assert abs(busy.bpm - 120) <= 1, busy
    assert plain.candidates[1]["relation"] == "double" and plain.candidates[1]["score"] < 0.1
    assert busy.candidates[1]["score"] > plain.candidates[1]["score"] + 0.15, busy.candidates


def test_known_bpm_gives_only_the_offset():
    path = click_track("click_120_known.wav", 120, 0.37)
    est = estimate_tempo(path, bpm=120)
    assert est.bpm == 120 and est.candidates == []
    assert circular_diff(est.beat_offset, 0.37, 0.5) <= 1 / FPS


def test_onsets_of_click_track():
    path = click_track("click_100_onsets.wav", 100, 0.25, seconds=10)
    onsets = detect_onsets(path)
    expected = [0.25 + n * 0.6 for n in range(17) if 0.25 + n * 0.6 < 10 - 0.02]
    assert len(onsets) == len(expected)
    for o, t in zip(onsets, expected):
        assert abs(o.time - t) <= 1 / FPS and 0 < o.strength <= 1


def test_spec_context_feeds_apply_edit():
    path = click_track("click_120_ctx.wav", 120, 0.3)
    context = spec_context(path, FPS)
    assert set(context) == {"bpm", "beat_offset"} and context["beat_offset"].endswith("s")
    spec = {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "hit", "source": "C:/m/x.mp4", "track": "V1", "start": "beat:8", "duration": 10}]}
    result = apply_edit(MemoryBackend(fps=FPS), spec, FPS, context)
    assert result.ok, format_problems(result.problems)
    b = MemoryBackend(fps=FPS)
    apply_edit(b, spec, FPS, context)
    start = describe(b)["clips"][0]["start"]
    assert start == beat_grid(context["bpm"], context["beat_offset"], 32, FPS)[8]
    assert abs(start - (0.3 + 8 * 0.5) * FPS) <= 1


def test_beat_markers_every_bar():
    path = click_track("click_120_markers.wav", 120, 0.1, seconds=12)
    markers = beat_markers(path, FPS, every=4)
    est = estimate_tempo(path)
    grid = beat_grid(est.bpm, est.beat_offset, 12, FPS)
    assert markers[0] == {"at": grid[0], "label": "bar 1", "color": "Purple"}
    assert [m["at"] for m in markers] == grid[::4]
    assert len({m["label"] for m in markers}) == len(markers) == 6


# -- levels ----------------------------------------------------------------------------------

def test_ebu_reference_sine_reads_minus_23_lufs():
    ref = loudness(sine("sine_-23.wav", -23.0))
    assert ref.integrated == pytest.approx(-23.0, abs=0.2)
    assert ref.true_peak == pytest.approx(-23.0, abs=0.2)
    assert ref.lra == pytest.approx(0.0, abs=0.2)
    louder = loudness(sine("sine_-17.wav", -23.0 + 6))
    assert louder.integrated - ref.integrated == pytest.approx(6.0, abs=0.2)


def test_peak_time_and_hit_start_frame():
    rate, at = 48000, 31234
    frames = [(0.05 * math.sin(2 * math.pi * 300 * i / rate),) for i in range(rate * 2)]
    for i in range(40):
        frames[at + i] = (0.9 * math.exp(-i / 8) * (1 if i % 2 == 0 else -1),)
    path = write_wav("one_click.wav", 1, rate, frames)
    assert abs(peak_time(path) - at / rate) <= 0.001
    peak_frame = round_half_up(at / rate * FPS)
    start = hit_start_frame(path, 200, FPS)
    assert start + peak_frame == 200
    assert hit_start_frame(path, 200, FPS, lead_frames=-2) == start - 2
    assert hit_start_frame(path, 200, FPS, in_frame=5) == start + 5


def test_peak_time_uses_loudest_channel():
    rate = 44100
    frames = [(0.0, 0.0)] * rate
    frames[12345] = (0.2, -0.95)
    frames[2000] = (0.5, 0.5)
    path = write_wav("stereo_peak.wav", 2, rate, frames)
    assert abs(peak_time(path) - 12345 / rate) <= 0.001


def test_check_levels_quiet_file():
    path = sine("quiet.wav", -40.0, seconds=6)
    measured = loudness(path)
    [p] = check_levels(path, target_lufs=-14.0)
    assert p.code == "too_quiet"
    gain = round(-14.0 - measured.integrated, 1)
    assert f"by {gain:+.1f} dB" in p.fix and "limiter" not in p.fix


def test_check_levels_clipping_file():
    path = sine("clipping.wav", 0.0, seconds=6)
    measured = loudness(path)
    problems = check_levels(path)
    assert [p.code for p in problems] == ["too_loud", "true_peak_over"], format_problems(problems)
    assert f"by {round(-14.0 - measured.integrated, 1):+.1f} dB" in problems[0].fix
    gain = round(-14.0 - measured.integrated, 1)
    assert problems[1].fix.startswith(f"Apply only the {gain:+.1f} dB loudness change above")
    assert "under the limit" in problems[1].fix  # no second cut on top of the loudness change


def test_check_levels_peak_over_at_target_loudness():
    path = click_track("peaky_loud.wav", 120, 0.1, seconds=8)
    measured = loudness(path)
    problems = check_levels(path, target_lufs=measured.integrated, max_true_peak=-6.0)
    assert [p.code for p in problems] == ["true_peak_over"]
    assert f"by {round(-6.0 - measured.true_peak, 1):+.1f} dB" in problems[0].fix


def test_check_levels_quiet_but_peaky_file_needs_a_limiter():
    path = click_track("peaky.wav", 60, 0.1, seconds=8)
    [p] = check_levels(path, target_lufs=-14.0)
    assert p.code == "too_quiet" and "limiter at -1.0 dBTP" in p.fix
    assert p.fix.startswith("Change the gain of audio 'peaky.wav' by +")


def test_check_levels_in_range_is_quiet():
    path = sine("ok.wav", -12.0, seconds=6)
    measured = loudness(path)
    assert check_levels(path, target_lufs=measured.integrated, max_true_peak=0.0) == []


def test_decode_mono_rate_and_length():
    path = sine("decode.wav", -6.0, seconds=1, rate=48000, channels=2)
    samples, rate = decode_mono(path)
    assert rate == 11025 and abs(len(samples) - 11025) <= 64
    native, nrate = decode_mono(path, rate=None)
    assert nrate == 48000 and len(native) == 48000


def test_missing_ffmpeg_is_reported(monkeypatch):
    monkeypatch.setattr(decode_module.shutil, "which", lambda name: None)
    with pytest.raises(ToolMissingError, match="ffmpeg not found"):
        decode_mono("whatever.wav")
