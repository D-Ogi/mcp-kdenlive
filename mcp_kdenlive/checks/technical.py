"""Technical checks on a rendered file, measured with ffprobe and ffmpeg (plan item Q5).

Rules implemented here:

- ``probe`` counts frames by decoding (``ffprobe -count_frames``), never from duration.
  ``fps`` is the stream's ``r_frame_rate`` as a ``Fraction``. ``alpha`` is true for a pixel
  format with an alpha plane (yuva*, rgba, bgra, argb, abgr, gbrap*, ya*) or a VP8/VP9
  stream tagged ``alpha_mode=1``.
- ``detect`` runs one ffmpeg pass with ``blackdetect``, ``freezedetect`` and
  ``silencedetect`` and returns stretches as inclusive frame ranges ``(first, last)``
  (silence also in seconds). Seconds become frames with ``round(t * fps)``; an end time is
  exclusive. A stretch still open at the end of the file ends at the last frame.
- Thresholds: black is a frame whose pixels are at least 98 % below 10 % luma
  (``pix_th=0.10``, ``pic_th=0.98``), frozen is a frame within -60 dB noise of the frame
  before it, silent is audio below -50 dBFS. A frozen stretch lists the repeated frames
  only (not the frame they repeat); the shortest reported is two repeated frames, one frame
  for black and 0.1 s for silence. Frames in a black run are reported only as black, never
  also as frozen. ffmpeg's ``freezedetect`` runs with ``d`` = 1.5 frames,
  because with ``d`` = one frame it reports every frame of a moving picture as frozen.
- ``check_render`` and ``check_against_spec`` return ``Problem`` values that name the
  measured and the expected value, each with a one-sentence fix.
- ``find_gaps`` is pure: from the normalised spec it gives the empty frame ranges per
  track and the ranges where no video track has a clip, over ``0 .. end - 1`` where
  ``end`` is the last frame any clip covers plus one.
- ``check_against_spec`` expects black exactly on those no-video ranges. Frames where every
  covering video clip has opacity below 0.1 (from ``checks.motion``) may also be black. A
  measured black run anywhere else names the clips on those frames. One frame of slack is
  allowed at each edge of a range.
"""

from __future__ import annotations

import json
import re
import subprocess
from fractions import Fraction
from pathlib import Path
from typing import Any

from ..audio_analysis.decode import tool
from ..edit.spec import Problem, SpecError, normalize

EXPECT_KEYS = ("width", "height", "fps", "frames", "alpha", "audio", "max_black_run", "max_frozen_run",
               "max_silence")
_ALPHA_RE = re.compile(r"^(yuva|gbrap|ya\d)|rgba|bgra|argb|abgr")
BLACK_PIX_TH, BLACK_PIC_TH, FREEZE_NOISE_DB, SILENCE_DB, SILENCE_MIN_S = 0.10, 0.98, -60, -50, 0.1


def _ffprobe(args: list[str], timeout: float = 600) -> dict:
    proc = subprocess.run([tool("ffprobe"), "-v", "error", *args, "-of", "json"], capture_output=True,
                          timeout=timeout, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        raise RuntimeError("ffprobe failed: " + proc.stderr.decode("utf-8", "replace").strip())
    return json.loads(proc.stdout or b"{}")


def probe(path: str | Path) -> dict:
    """Measured facts of a media file (see module docstring). Raise on an unreadable file."""
    path = str(path)
    info = _ffprobe(["-show_streams", "-show_format", path])
    video = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    out: dict[str, Any] = {
        "duration": float(info.get("format", {}).get("duration") or 0.0),
        "audio": [{"index": s["index"], "codec": s.get("codec_name"), "sample_rate": int(s.get("sample_rate", 0)),
                   "channels": int(s.get("channels", 0))} for s in audio],
        "video": video is not None,
    }
    if video is None:
        out.update(width=None, height=None, fps=None, frames=0, pix_fmt=None, alpha=False)
        return out
    counted = _ffprobe(["-count_frames", "-select_streams", f"{video['index']}", "-show_entries",
                        "stream=nb_read_frames", path])
    frames = int(counted.get("streams", [{}])[0].get("nb_read_frames") or 0)
    pix_fmt = video.get("pix_fmt") or ""
    tags = {k.lower(): str(v) for k, v in (video.get("tags") or {}).items()}
    out.update(width=int(video["width"]), height=int(video["height"]),
               fps=Fraction(video.get("r_frame_rate") or "0/1"), frames=frames, pix_fmt=pix_fmt,
               alpha=bool(_ALPHA_RE.search(pix_fmt)) or tags.get("alpha_mode") == "1",
               codec=video.get("codec_name"))
    return out


def _freeze_ranges(starts: list[float], ends: list[float], fps: Fraction, last_frame: int) -> list[tuple[int, int]]:
    """Repeated frames from freezedetect times. ``freeze_start`` is the frame being repeated, so
    the first repeat is one frame later; touching stretches (split by codec noise) are joined."""
    spans: list[list[float]] = []
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else float(last_frame + 1) / float(fps)
        if spans and s <= spans[-1][1] + 0.5 / float(fps):
            spans[-1][1] = max(spans[-1][1], e)
        else:
            spans.append([s, e])
    out = []
    for s, e in spans:
        first, end = round(s * fps) + 1, min(round(e * fps), last_frame + 1)
        if end > first:
            out.append((first, end - 1))
    return out


def _minus(runs: list[tuple[int, int]], cut: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """``runs`` without the frames of ``cut`` (black frames are reported as black only, not as frozen).
    The frame just before a black run is also dropped, because freezedetect dates a run from the
    frame that is repeated. Pieces shorter than two frames are dropped."""
    out = []
    for a, b in runs:
        pieces = [(a, b)]
        for ca, cb in cut:
            nxt = []
            for pa, pb in pieces:
                if pb < ca - 1 or pa > cb:
                    nxt.append((pa, pb))
                    continue
                if pa < ca - 1:
                    nxt.append((pa, ca - 2))
                if pb > cb:
                    nxt.append((cb + 1, pb))
            pieces = nxt
        out += [p for p in pieces if p[1] - p[0] >= 1]
    return out


def detect(path: str | Path, info: dict | None = None) -> dict:
    """Black, frozen and silent stretches: ``{"black": [(first, last)], "frozen": [...],
    "silence": [(first, last)], "silence_s": [(start_s, end_s)]}``."""
    info = info or probe(path)
    fps = info["fps"] or Fraction(25)
    last = max(0, info["frames"] - 1)
    args = ["-hide_banner", "-nostdin", "-v", "info", "-i", str(path)]
    chains = []
    if info["video"]:
        frame = float(1 / fps)
        args += ["-map", "0:v:0"]
        chains.append(("-vf", f"blackdetect=d={frame / 2:.6f}:pix_th={BLACK_PIX_TH}:pic_th={BLACK_PIC_TH},"
                              f"freezedetect=n={FREEZE_NOISE_DB}dB:d={1.5 * frame:.6f}"))
    if info["audio"]:
        args += ["-map", "0:a:0"]
        chains.append(("-af", f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_MIN_S}"))
    for flag, chain in chains:
        args += [flag, chain]
    args += ["-f", "null", "-"]
    proc = subprocess.run([tool("ffmpeg"), *args], capture_output=True, timeout=1800, stdin=subprocess.DEVNULL)
    if proc.returncode != 0:
        tail = proc.stderr.decode("utf-8", "replace").strip().splitlines()[-3:]
        raise RuntimeError("ffmpeg failed: " + " | ".join(tail))
    log = proc.stderr.decode("utf-8", "replace")

    def times(pattern: str) -> list[float]:
        return [float(m) for m in re.findall(pattern, log)]

    black = [(round(s * fps), round(e * fps) - 1)
             for s, e in re.findall(r"black_start:\s*([\d.]+)\s+black_end:\s*([\d.]+)", log)
             for s, e in [(float(s), float(e))] if round(e * fps) > round(s * fps)]
    black = [(a, min(b, last)) for a, b in black]
    frozen = _minus(_freeze_ranges(times(r"freeze_start:\s*([\d.]+)"), times(r"freeze_end:\s*([\d.]+)"), fps, last),
                    black)
    s_start, s_end = times(r"silence_start:\s*(-?[\d.]+)"), times(r"silence_end:\s*([\d.]+)")
    duration = info["duration"]
    silence_s = [(max(0.0, s), s_end[i] if i < len(s_end) else duration) for i, s in enumerate(s_start)]
    silence = [(round(a * fps), max(round(a * fps), round(b * fps) - 1)) for a, b in silence_s]
    return {"black": black, "frozen": frozen, "silence": silence, "silence_s": silence_s}


def _fps(value: Any) -> Fraction | None:
    try:
        return Fraction(str(value)).limit_denominator(1001)
    except (ValueError, ZeroDivisionError):
        return None


def _span(r: tuple[int, int]) -> str:
    return f"frames {r[0]}-{r[1]}" if r[1] != r[0] else f"frame {r[0]}"


def check_render(path: str | Path, expect: dict) -> list[Problem]:
    """Compare a rendered file with ``expect`` (keys in ``EXPECT_KEYS``). Empty list means it matches."""
    problems = []
    unknown = [k for k in expect if k not in EXPECT_KEYS]
    if unknown:
        return [Problem("unknown_field", f"expect.{unknown[0]}", f"expect has no field {', '.join(unknown)}",
                        f"Use only these fields in expect: {', '.join(EXPECT_KEYS)}.")]
    if not Path(path).is_file():
        return [Problem("no_file", "path", f"{path} does not exist", "Render the file first, or fix the path.")]
    try:
        info = probe(path)
    except RuntimeError as exc:
        return [Problem("unreadable", "path", str(exc), "Render the file again; it is damaged or not a media file.")]

    def differs(key: str, got: Any, want: Any, fix: str) -> None:
        problems.append(Problem(f"wrong_{key}", f"expect.{key}", f"{key} is {got}, expected {want}", fix))

    for key in ("width", "height"):
        if key in expect and info[key] != expect[key]:
            differs(key, info[key], expect[key], "Set the render profile (or project) size to "
                    f"{expect.get('width', info['width'])}x{expect.get('height', info['height'])} and render again.")
    if "fps" in expect:
        want = _fps(expect["fps"])
        got = info["fps"].limit_denominator(1001) if info["fps"] else None
        if want is None or got != want:
            differs("fps", got, want if want is not None else expect["fps"],
                    f"Render with the project frame rate {expect['fps']}; do not let the encoder change it.")
    if "frames" in expect and info["frames"] != expect["frames"]:
        d = info["frames"] - expect["frames"]
        differs("frames", info["frames"], expect["frames"],
                f"The render is {abs(d)} frames {'longer' if d > 0 else 'shorter'}; set the render range "
                f"(zone or out point) to end at frame {expect['frames'] - 1}.")
    if "alpha" in expect and info["alpha"] != bool(expect["alpha"]):
        differs("alpha", f"{info['alpha']} (pix_fmt {info['pix_fmt']})", bool(expect["alpha"]),
                "Render with an alpha-capable profile (ProRes 4444, QuickTime PNG/Animation, VP9 with alpha)."
                if expect["alpha"] else "Render with an opaque profile such as H.264 yuv420p.")
    if "audio" in expect and bool(info["audio"]) != bool(expect["audio"]):
        differs("audio", f"{len(info['audio'])} stream(s)", "an audio stream" if expect["audio"] else "no audio",
                "Enable audio in the render settings." if expect["audio"] else "Disable audio export in the render settings.")
    limits = [k for k in ("max_black_run", "max_frozen_run", "max_silence") if k in expect]
    if limits:
        found = detect(path, info)
        for key, name, runs in (("max_black_run", "black", found["black"]), ("max_frozen_run", "frozen", found["frozen"])):
            if key in expect:
                over = [r for r in runs if r[1] - r[0] + 1 > expect[key]]
                for r in over:
                    problems.append(Problem(f"{name}_run", f"expect.{key}",
                                            f"{name} for {r[1] - r[0] + 1} frames ({_span(r)}), limit {expect[key]}",
                                            f"Check the edit at {_span(r)}: fill the gap or fix the clip there."
                                            if name == "black" else
                                            f"Check the clip at {_span(r)}: a still image, a held frame or a "
                                            "speed of 0 freezes the picture."))
        if "max_silence" in expect:
            for (a, b), r in zip(found["silence_s"], found["silence"]):
                if b - a > expect["max_silence"]:
                    problems.append(Problem("silence", "expect.max_silence",
                                            f"silent for {b - a:.2f}s ({a:.2f}-{b:.2f}s, {_span(r)}), "
                                            f"limit {expect['max_silence']}s",
                                            f"Check the audio tracks at {a:.2f}-{b:.2f}s: a muted track, a gap "
                                            "or a clip without sound."))
    return problems


# -- against the spec --------------------------------------------------------------------------

def _invert(covered: list[tuple[int, int]], end: int) -> list[tuple[int, int]]:
    """Empty ranges in 0..end-1 given covered [start, stop) intervals."""
    gaps, pos = [], 0
    for a, b in sorted(covered):
        if a > pos:
            gaps.append((pos, a - 1))
        pos = max(pos, b)
    if pos < end:
        gaps.append((pos, end - 1))
    return gaps


def _gaps(doc: dict) -> dict:
    clips = doc["clips"]
    end = max((c["start"] + c["duration"] for c in clips), default=0)
    tracks = {t["id"]: _invert([(c["start"], c["start"] + c["duration"]) for c in clips if c["track"] == t["id"]], end)
              for t in doc["tracks"]}
    video = {t["id"] for t in doc["tracks"] if t["kind"] == "video"}
    no_video = _invert([(c["start"], c["start"] + c["duration"]) for c in clips if c["track"] in video], end)
    return {"end": end, "tracks": tracks, "no_video": no_video}


def find_gaps(spec: dict, fps: float, context: dict | None = None) -> dict:
    """``{"end": frames, "tracks": {track_id: [(first, last)]}, "no_video": [(first, last)]}``.

    Raise ``SpecError`` when the spec cannot be resolved.
    """
    return _gaps(normalize(spec, fps, context))


def _frames(ranges) -> set[int]:
    return {f for a, b in ranges for f in range(a, b + 1)}


def _runs(frames: set[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for f in sorted(frames):
        if out and f == out[-1][1] + 1:
            out[-1][1] = f
        else:
            out.append([f, f])
    return [(a, b) for a, b in out]


def check_against_spec(path: str | Path, spec: dict, fps: float, context: dict | None = None,
                       frame_size: tuple[int, int] | None = None, found: dict | None = None) -> list[Problem]:
    """Check frame count and black stretches of a render against the edit spec.

    ``found``: the result of ``detect(path)`` when the caller already has it (one ffmpeg pass)."""
    from .motion import _samples

    try:
        doc = normalize(spec, fps, context, frame_size)
    except SpecError as exc:
        return list(exc.problems)
    gaps = _gaps(doc)
    problems = check_render(path, {"frames": gaps["end"], "fps": fps})
    if any(p.code in ("no_file", "unreadable") for p in problems):
        return problems
    video = {t["id"] for t in doc["tracks"] if t["kind"] == "video"}
    vclips = [c for c in doc["clips"] if c["track"] in video]
    size = tuple(doc["frame_size"])
    dark: set[int] = set()  # frames where every covering video clip is (nearly) transparent
    opacity: dict[int, list[float]] = {}
    for c in vclips:
        for s in _samples(c, fps, size):
            opacity.setdefault(s.frame, []).append(s.opacity)
    dark = {f for f, ops in opacity.items() if max(ops) < 0.1}
    required = _frames(gaps["no_video"])
    allowed = required | dark
    black = _frames((found or detect(path))["black"])

    def slack(frames: set[int], ranges: list[tuple[int, int]]) -> set[int]:
        edges = {f for a, b in ranges for f in (a - 1, a, b, b + 1)}
        return frames - edges

    for r in _runs(slack(required - black, gaps["no_video"])):
        problems.append(Problem("gap_not_black", "spec", f"the spec has no video clip on {_span(r)}, but the "
                                "render is not black there",
                                f"Check what fills {_span(r)} in the render: a clip outside the spec, or a "
                                "render of a different project version."))
    for r in _runs(slack(black - allowed, _runs(allowed))):
        ids = sorted({c["id"] for c in vclips if c["start"] <= r[1] and c["start"] + c["duration"] > r[0]})
        problems.append(Problem("unexpected_black", "spec",
                                f"the render is black on {_span(r)}, where the spec has clip(s) {', '.join(ids)}",
                                f"Check {', '.join(ids)} at {_span(r)}: a missing or offline source, a wrong 'in' "
                                "point, or footage that is dark there (then ignore this)."))
    return problems
