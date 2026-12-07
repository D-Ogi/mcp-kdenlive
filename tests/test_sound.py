"""Clip sound: volume, fades, envelopes, duck, mix peak; backends and a melt render."""

from __future__ import annotations

import os
import subprocess
import wave

import numpy as np
import pytest

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, normalize, validate
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
from mcp_kdenlive.edit.sound import duck, level, mix_peak, sound_state
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClient

FPS = 25
SONG, VOICE = "C:/media/song.wav", "C:/media/voice.wav"


def spec(*clips):
    return {"tracks": [{"id": "A1", "kind": "audio"}, {"id": "A2", "kind": "audio"}], "clips": list(clips)}


def music(**fields):
    return {"id": "m", "source": SONG, "track": "A1", "start": 0, "duration": 250, **fields}


def voice(**fields):
    return {"id": "v", "source": VOICE, "track": "A2", "start": 50, "duration": 100, **fields}


def test_problems_with_fix_lines():
    problems = validate(spec(music(volume=80, fade_in="6s", fade_out="5s")), FPS)
    assert [p.code for p in problems] == ["out_of_range", "fades_too_long"]
    assert "-6 halves it" in problems[0].fix
    clip = {"id": "s", "source": "C:/media/shot.mp4", "track": "A1", "start": 0, "duration": 50,
            "streams": "video", "volume": -3}
    assert [p.code for p in validate(spec(clip), FPS) if p.code == "no_sound"] == ["no_sound"]
    env = music(animate=[{"property": "volume", "from": 0, "to": -200, "duration": 10}])
    assert [p.code for p in validate(spec(env), FPS)] == ["out_of_range"]


def test_volume_animates_but_other_names_do_not():
    bad = music(animate=[{"property": "pitch", "from": 0, "to": 1, "duration": 10}])
    [p] = validate(spec(bad), FPS)
    assert p.code == "bad_property" and "opacity, volume" in p.fix
    assert validate(spec(music(animate=[duck([(50, 100)], FPS)])), FPS) == []


def test_level_adds_the_envelope_to_the_volume_with_native_eases():
    state = sound_state(normalize(spec(music(volume=-3, animate=[
        {"property": "volume", "from": 0, "to": -12, "duration": 10, "ease": "power2.out"}])), FPS)["clips"][0])
    assert level(state, FPS) == ("0h=-3;10=-15", [])
    assert level({"volume": -6.0}, FPS) == ("-6", [])


def test_duck_merges_close_ranges_and_starts_the_fall_before_the_voice():
    track = duck([(50, 100), (110, 150), {"start": 300, "duration": 20}], FPS, depth=-10, attack=4, release=10)
    keys = [(k["at"], k["value"]) for k in track["keyframes"]]
    assert keys == [(0, 0), (46, 0), (50, -10), (150, -10), (160, 0), (296, 0), (300, -10), (320, -10), (330, 0)]
    late = duck([(10, 40)], FPS, music_start=20, depth=-6)
    assert [(k["at"], k["value"]) for k in late["keyframes"]] == [(0, -6), (20, -6), (30, 0)]


def test_mix_peak_counts_the_duck_and_warns_in_the_dry_run():
    peaks = {SONG: -1.0, VOICE: -3.0}
    loud = normalize(spec(music(volume=-3), voice()), FPS)
    p = mix_peak(loud, peaks)
    assert (p.start, p.end, p.clips) == (50, 150, ["m", "v"]) and abs(p.estimate - -0.46) < 0.01
    ducked = normalize(spec(music(volume=-3, animate=[duck([(50, 150)], FPS)]), voice()), FPS)
    assert mix_peak(ducked, peaks).estimate < -2
    result = apply_edit(MemoryBackend(fps=FPS), spec(music(volume=-3), voice()), FPS,
                        {"source_peaks": peaks}, dry_run=True)
    [note] = result.notes
    assert note.code == "mix_clipping" and "Lower 'v' by about 1 dB" in note.fix


def test_memory_round_trip_and_operations():
    b = MemoryBackend(fps=FPS)
    first = spec(music(volume=-3, fade_out="1s", animate=[duck([(50, 150)], FPS)]), voice(fade_in=5))
    ops = apply_edit(b, first, FPS).operations
    assert [o.kind for o in ops].count("set_sound") == 2
    assert apply_edit(b, describe(b), FPS, dry_run=True).operations == []
    ops = apply_edit(b, spec(music(volume=-3, fade_out="1s"), voice(fade_in=5)), FPS).operations
    assert [o.kind for o in ops] == ["set_sound"]
    clip = describe(b)["clips"][0]
    assert clip["animate"] == [] and clip["volume"] == -3.0 and clip["fade_out"] == 25


def test_motion_and_volume_tracks_live_side_by_side():
    b = MemoryBackend(fps=FPS)
    clip = {"id": "t", "source": "C:/media/shot.mp4", "track": "V1", "start": 0, "duration": 50,
            "animate": [{"property": "opacity", "from": 0, "to": 1, "duration": 10},
                        {"property": "volume", "from": -20, "to": 0, "duration": 10}]}
    s = {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}
    assert [o.kind for o in apply_edit(b, s, FPS).operations][-2:] == ["set_animation", "set_sound"]
    assert [t["property"] for t in describe(b)["clips"][0]["animate"]] == ["opacity", "volume"]
    assert apply_edit(b, describe(b), FPS, dry_run=True).operations == []
    clip["animate"] = clip["animate"][1:]
    assert [o.kind for o in apply_edit(b, s, FPS).operations] == ["set_animation"]


def test_kdenlive_backend_calls_and_round_trip(tmp_path):
    client = FakeClient(project_path=tmp_path / "film.kdenlive")
    backend = KdenliveBackend(client, has_audio=lambda s: False)
    first = spec(music(volume=-3, fade_out="1s", animate=[duck([(50, 150)], FPS)]), voice(fade_in=5))
    assert apply_edit(backend, first, FPS).ok
    kid_m, kid_v = list(client.clips)
    assert client.effects[kid_m]["volume"]["level"] == "0=-3;46=-3;50=-15;150=-15;160=-3"
    assert client.effects[kid_m]["fadeout"] == {"out": 25} and client.effects[kid_v]["fadein"] == {"out": 5}
    memory = MemoryBackend(fps=FPS)
    apply_edit(memory, first, FPS)
    fresh = KdenliveBackend(client, has_audio=lambda s: False)
    assert describe(fresh)["clips"] == describe(memory)["clips"]
    assert apply_edit(fresh, describe(fresh), FPS, dry_run=True).operations == []
    again = KdenliveBackend(client, has_audio=lambda s: False)
    apply_edit(again, spec(music(volume=-3), voice(fade_in=5)), FPS)
    assert [c[0] for c in again.calls] == ["set_clip_volume", "set_audio_fade"]
    assert client.effects[kid_m]["volume"]["level"] == "-3.0"
    assert client.effects[kid_m]["fadeout"] == {"out": 0}


def test_sound_of_a_video_with_sound_goes_to_its_sound_part(tmp_path):
    client = FakeClient(project_path=tmp_path / "film.kdenlive", audio_sources={"C:/media/shot.mp4"})
    backend = KdenliveBackend(client, has_audio=lambda s: s in client.audio_sources)
    s = {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
         "clips": [{"id": "shot", "source": "C:/media/shot.mp4", "track": "V1", "start": 0, "duration": 50,
                    "volume": -9}]}
    assert apply_edit(backend, s, FPS).ok
    [sound_part] = backend.partners["shot"]
    assert client.effects[sound_part]["volume"]["level"] == "-9.0"


# -- melt ------------------------------------------------------------------------------------------

needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def rms_db(path, a, b):
    with wave.open(str(path)) as w:
        data = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(float) / 32768
        rate = w.getframerate()
    seg = data[int(a * rate):int(b * rate)]
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12)


@needs_melt
def test_melt_plays_the_compiled_envelope_in_db(tmp_path):
    rate = 48000
    t = np.arange(2 * rate) / rate
    tone = (0.5 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
    with wave.open(str(tmp_path / "sine.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(tone.tobytes())
    (tmp_path / "p.profile").write_text("width=160\nheight=90\nframe_rate_num=25\nframe_rate_den=1\nprogressive=1\n"
                                        "sample_aspect_num=1\nsample_aspect_den=1\ndisplay_aspect_num=16\n"
                                        "display_aspect_den=9\ncolorspace=709\n")
    clip = music(duration=50, volume=-6, animate=[duck([(25, 50)], FPS, music_duration=50, depth=-12, attack=5,
                                                     release=5)])
    value, _ = level(sound_state(normalize(spec(clip), FPS)["clips"][0]), FPS)
    melt = _melt(None)
    env = dict(os.environ, PATH=str(melt.parent) + os.pathsep + os.environ["PATH"])
    out = tmp_path / "out.wav"
    subprocess.run([str(melt), "-profile", str(tmp_path / "p.profile"), str(tmp_path / "sine.wav"), "out=49",
                    "-attach", "volume", f"level={value}", "-consumer", f"avformat:{out}", "acodec=pcm_s16le",
                    "vn=1", "ar=48000", "channels=1"], env=env, capture_output=True, timeout=120, check=True)
    ref = 20 * np.log10(0.5 / np.sqrt(2))
    assert abs(rms_db(out, 0.0, 0.15) - (ref - 6)) < 0.3  # volume -6 before the dip
    assert abs(rms_db(out, 1.1, 1.5) - (ref - 18)) < 0.3  # -6 plus the -12 dip
