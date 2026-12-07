"""Source lengths offline (E17 h): a map, an in point or a mix past the end of a file is found by
``validate``, the offline apply and ``preflight`` when the file exists; read once per file."""

from __future__ import annotations

import subprocess

import pytest

from mcp_kdenlive import sources
from mcp_kdenlive.checks.preflight import preflight
from mcp_kdenlive.edit import MemoryBackend, apply_edit, validate

FPS = 25
TRACKS = [{"id": "V1", "kind": "video"}]


@pytest.fixture(scope="module")
def four_seconds(tmp_path_factory):
    """A 4 s video (100 frames)."""
    from mcp_kdenlive.audio_analysis.decode import tool
    out = tmp_path_factory.mktemp("media") / "four.mp4"
    subprocess.run([tool("ffmpeg"), "-v", "error", "-y", "-f", "lavfi", "-i", f"color=gray:s=64x36:r={FPS}:d=4",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", "-g", "1", str(out)],
                   check=True, stdin=subprocess.DEVNULL, timeout=120)
    return out.as_posix()


def clip(src, **fields):
    c = {"id": "a", "source": src, "track": "V1", "start": 0, "duration": "4s"}
    c.update(fields)
    return c


def codes(problems):
    return [p.code for p in problems]


def test_the_length_is_read_once_per_file(four_seconds, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_KDENLIVE_SOURCE_CACHE", str(tmp_path / "cache"))  # no entry from an earlier test
    sources._CACHE.clear()
    calls = []
    real = subprocess.run
    monkeypatch.setattr(sources.subprocess, "run", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert sources.source_length(four_seconds, FPS) == 100
    assert sources.source_length(four_seconds, 50) == 200  # seconds are cached, frames at the asked rate
    assert len(calls) == 1
    assert sources.source_length("C:/no/such/file.mp4", FPS) is None
    assert not sources.has_length("still.png") and not sources.has_length("color:#000000")
    assert sources.unreadable(["C:/no/such/file.mp4", "still.png", four_seconds]) == ["C:/no/such/file.mp4"]


def test_a_map_past_the_end_is_found_offline(four_seconds):
    """The probe: a map to 9 s of a 4 s source froze on the last frame for 55 of 100 frames."""
    spec = {"tracks": TRACKS, "clips": [clip(four_seconds, remap=[{"at": 0, "source": 0},
                                                                   {"at": "4s", "source": "9s"}])]}
    assert codes(validate(spec, FPS)) == ["remap_past_source"]
    result = apply_edit(MemoryBackend(fps=FPS), spec, FPS)
    assert not result.ok and codes(result.problems) == ["remap_past_source"]
    pf = preflight(spec, FPS, contrast=False)
    assert "remap_past_source" in codes(pf.errors)
    lane = {"tracks": TRACKS, "clips": [clip(four_seconds, animate=[{"property": "speed", "keyframes": [
        {"at": 0, "value": 2}]}])]}
    assert codes(validate(lane, FPS)) == ["remap_past_source"]


def test_in_and_duration_past_the_end(four_seconds):
    spec = {"tracks": TRACKS, "clips": [clip(four_seconds, **{"in": 40})]}
    found = validate(spec, FPS)
    assert codes(found) == ["in_past_source"] and "at most 60 frames" in found[0].fix
    assert validate({"tracks": TRACKS, "clips": [clip(four_seconds, **{"in": 40}, duration=60)]}, FPS) == []
    assert found[0].fix.endswith(", or lower its in.")
    fast = {"tracks": TRACKS, "clips": [clip(four_seconds, speed=2, duration=60)]}
    [p] = validate(fast, FPS)
    assert p.code == "in_past_source" and p.fix.endswith("at most 50 frames.")  # in 0: nothing to lower (E29 b)


def test_a_mix_needs_tail_frames_the_file_does_not_have(four_seconds):
    spec = {"tracks": TRACKS, "clips": [
        clip(four_seconds),
        {"id": "b", "source": four_seconds, "track": "V1", "start": "after:a", "duration": 50, "in": 20,
         "mix": {"duration": 20}}]}
    assert "mix_handle" in codes(validate(spec, FPS))


def test_unknown_lengths_pass_and_preflight_says_what_it_did_not_check():
    spec = {"tracks": TRACKS, "clips": [clip("C:/no/such/file.mp4", remap=[{"at": 0, "source": 0},
                                                                          {"at": "4s", "source": "9s"}])]}
    assert validate(spec, FPS) == []
    pf = preflight(spec, FPS, contrast=False)
    assert any("C:/no/such/file.mp4" in s and "not checked" in s for s in pf.skipped)
