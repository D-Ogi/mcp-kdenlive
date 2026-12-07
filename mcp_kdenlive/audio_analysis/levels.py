"""Loudness, true peak and peak timing of a sound file (plan item Q6).

Rules implemented here:

- ``loudness`` runs ffmpeg's ``ebur128`` filter with ``peak=true`` and reads only the
  summary block after ``Summary:``: integrated loudness (LUFS, ITU-R BS.1770 / EBU R128),
  loudness range (LU) and true peak (dBTP, from the ``Peak:`` line inside the
  ``True peak:`` block). Silence reads as ``-inf``. ffmpeg prints these to 0.1.
- ``peak_time`` decodes every channel at the file's own sample rate (no resampling, which
  could move a short peak) and returns the time of the largest absolute sample.
- ``hit_start_frame`` = ``event_frame + lead_frames - (peak_frame - in_frame)``, where
  ``peak_frame`` is the peak time in project frames (half-up). The result can be negative:
  then the clip needs a later ``in`` point instead.
- ``check_levels`` compares integrated loudness with ``target_lufs +- tolerance`` and the
  true peak with ``max_true_peak``. Each problem's fix states the gain change in dB. When
  raising a quiet file would push its true peak over the limit, the fix says so. When
  the loudness cut of a loud file already brings the true peak under the limit, the
  true-peak fix says so instead of asking for a second cut.
"""

from __future__ import annotations

import re
import sys
from array import array
from dataclasses import dataclass
from pathlib import Path

from ..edit.spec import Problem, round_half_up
from .decode import probe, run_ffmpeg

_NUM = r"(-?\d+(?:\.\d+)?|-inf|inf|nan)"


@dataclass(frozen=True)
class Loudness:
    """EBU R128 measurement: integrated LUFS, loudness range LU, true peak dBTP."""

    integrated: float
    lra: float
    true_peak: float


def _summary_value(summary: str, block: str, key: str, unit: str) -> float:
    part = summary.split(block, 1)[1] if block in summary else summary
    m = re.search(rf"{key}:\s+{_NUM}\s+{unit}", part)
    if not m:
        raise RuntimeError(f"ebur128 summary has no {key} value in the {block.strip()} block")
    return float(m.group(1))


def loudness(path: str | Path) -> Loudness:
    """Integrated loudness, loudness range and true peak of a sound file."""
    proc = run_ffmpeg(["-nostats", "-i", str(path), "-map", "a:0", "-af", "ebur128=peak=true", "-f", "null", "-"])
    text = proc.stderr.decode("utf-8", errors="replace")
    if "Summary:" not in text:
        raise RuntimeError("ffmpeg ebur128 printed no summary")
    summary = text.split("Summary:", 1)[1]
    return Loudness(
        integrated=_summary_value(summary, "Integrated loudness:", "I", "LUFS"),
        lra=_summary_value(summary, "Loudness range:", "LRA", "LU"),
        true_peak=_summary_value(summary, "True peak:", "Peak", "dBFS"),
    )


def peak_time(path: str | Path) -> float:
    """Time in seconds of the largest absolute sample over all channels, at the native rate."""
    info = probe(path)
    proc = run_ffmpeg(["-v", "error", "-i", str(path), "-map", "a:0", "-f", "f32le", "-acodec", "pcm_f32le", "-"])
    samples = array("f")
    samples.frombytes(proc.stdout[: len(proc.stdout) // 4 * 4])
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        raise RuntimeError(f"{path} decoded to no samples")
    top = max(samples)
    bottom = min(samples)
    index = samples.index(top) if top >= -bottom else samples.index(bottom)
    return (index // info["channels"]) / info["sample_rate"]


def hit_start_frame(path: str | Path, event_frame: int, fps: float, lead_frames: int = 0,
                    in_frame: int = 0) -> int:
    """Timeline frame where the clip must start so its peak lands on ``event_frame + lead_frames``.

    ``in_frame`` is the clip's ``in`` point in project frames, if it is trimmed.
    """
    peak_frame = round_half_up(peak_time(path) * fps)
    return event_frame + lead_frames - (peak_frame - in_frame)


def check_levels(path: str | Path, target_lufs: float = -14.0, tolerance: float = 1.0,
                 max_true_peak: float = -1.0) -> list[Problem]:
    """Level problems of a sound file, each with a fix line that states the gain in dB."""
    name = Path(path).name
    where = f"audio '{name}'"
    lvl = loudness(path)
    problems: list[Problem] = []
    if lvl.integrated == float("-inf"):
        return [Problem("silent", where, "the file is silent (integrated loudness -inf LUFS)",
                        f"Replace the source of {where} with a file that has sound.")]
    gain = round(target_lufs - lvl.integrated, 1)
    if abs(gain) > tolerance:
        code, word = ("too_quiet", "below") if gain > 0 else ("too_loud", "above")
        fix = f"Change the gain of {where} by {gain:+.1f} dB (volume effect) to reach {target_lufs:.1f} LUFS"
        new_peak = round(lvl.true_peak + gain, 1)
        if gain > 0 and new_peak > max_true_peak:
            fix += (f"; that raises the true peak to {new_peak:.1f} dBTP, so also add a limiter "
                    f"at {max_true_peak:.1f} dBTP")
        problems.append(Problem(code, where,
                                f"integrated loudness {lvl.integrated:.1f} LUFS is {abs(gain):.1f} dB {word} "
                                f"the target {target_lufs:.1f} LUFS (tolerance {tolerance:.1f} dB)", fix + "."))
    if lvl.true_peak > max_true_peak:
        cut = round(max_true_peak - lvl.true_peak, 1)
        message = f"true peak {lvl.true_peak:.1f} dBTP is above the limit {max_true_peak:.1f} dBTP"
        if gain < -tolerance and lvl.true_peak + gain <= max_true_peak:
            fix = (f"Apply only the {gain:+.1f} dB loudness change above; it brings the true peak of {where} to "
                   f"{lvl.true_peak + gain:.1f} dBTP, under the limit.")
        else:
            if gain < -tolerance:
                cut = round(max_true_peak - (lvl.true_peak + gain), 1)
                fix = (f"After the {gain:+.1f} dB loudness change above, add a limiter at {max_true_peak:.1f} dBTP "
                       f"on {where} (or a further {cut:+.1f} dB).")
            else:
                fix = (f"Change the gain of {where} by {cut:+.1f} dB, or add a limiter at "
                       f"{max_true_peak:.1f} dBTP.")
        problems.append(Problem("true_peak_over", where, message, fix))
    return problems
