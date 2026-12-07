"""E7: library generators go on the clip as their installed Kdenlive effect gen.<name>."""

from __future__ import annotations

from mcp_kdenlive.edit import apply_edit, describe
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend
from mcp_kdenlive.shaders import convert_shadertoy
from mcp_kdenlive.shaders.library import LIBRARY, generator_clip, install_library, library_effect

from fake_kdenlive import FakeClientWithNotes

FPS = 25
SIZE = (320, 180)


def spec(tmp_path, name="gradient_drift", **params):
    clip = generator_clip(name, "g", "V1", 0, 50, params or None, out_dir=tmp_path / "gen", frame_size=SIZE)
    return {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}


def live(tmp_path):
    client = FakeClientWithNotes(project_path=tmp_path / "film.kdenlive")
    return client, KdenliveBackend(client)


def effects_of(client, backend, clip="g"):
    return client.effects[backend._kid[clip]]


def test_a_library_generator_is_its_installed_effect_with_one_colour_param(tmp_path, kd_transport):
    client, backend = live(tmp_path)
    s = spec(tmp_path, color_a="#ff8000")
    r = apply_edit(backend, s, FPS)
    assert r.ok, r.summary
    assert set(client.installed) == {"gradient_drift"}
    fx = effects_of(client, backend)
    assert list(fx) == ["gen.gradient_drift"], fx
    props = fx["gen.gradient_drift"]
    assert props["shader_param.color_a"] == "0xff8000ff"  # one colour, Kdenlive's form
    assert "shader_path" not in props and not any(k.endswith(("_r", "_g", "_b")) for k in props)
    again = apply_edit(backend, s, FPS)
    assert again.ok and not again.operations, again.summary  # gen.<name> counts as the managed effect
    fresh = KdenliveBackend(client)
    assert describe(fresh)["clips"][0]["effects"][0]["effect"] == "placebo.shader"  # the spec form stays
    assert not apply_edit(fresh, s, FPS).operations
    client.reopen()
    assert not apply_edit(KdenliveBackend(client), s, FPS).operations


def test_a_param_change_is_one_write_to_the_installed_effect(tmp_path, kd_transport):
    client, backend = live(tmp_path)
    apply_edit(backend, spec(tmp_path, color_a="#ff8000"), FPS)
    client.log.clear()
    r = apply_edit(backend, spec(tmp_path, color_a="#00ff00"), FPS)
    assert r.ok and len(r.operations) == 1, r.summary
    writes = [c for c in client.log if c[0] in ("set_effect_param", "add_clip_effect", "remove_clip_effect")]
    assert writes == [("set_effect_param", (backend._kid["g"], "gen.gradient_drift", "shader_param.color_a",
                                            "0x00ff00ff"))], writes
    assert backend.undo_last_apply() == 1
    assert effects_of(client, backend)["gen.gradient_drift"]["shader_param.color_a"] == "0xff8000ff"


def test_a_dry_run_installs_nothing(tmp_path, kd_transport):
    client, backend = live(tmp_path)
    r = apply_edit(backend, spec(tmp_path), FPS, dry_run=True)
    assert r.ok and r.operations and client.installed == {}


def test_without_install_effect_or_with_a_keyed_colour_it_stays_placebo_shader(tmp_path, kd_transport):
    client, backend = live(tmp_path)
    client.install_effect = None
    assert apply_edit(backend, spec(tmp_path), FPS).ok
    [(eid, props)] = effects_of(client, backend).items()
    assert eid == "placebo.shader" and props["shader_path"].endswith("gradient_drift.hook")
    client, backend = live(tmp_path / "keyed")
    keyed = spec(tmp_path, color_a=[{"at": 0, "value": "#ff0000"}, {"at": 40, "value": "#0000ff"}])
    assert apply_edit(backend, keyed, FPS).ok
    assert list(effects_of(client, backend)) == ["placebo.shader"] and client.installed == {}


def test_a_users_own_shader_with_a_library_name_is_not_replaced(tmp_path, kd_transport):
    own = convert_shadertoy("void mainImage(out vec4 fragColor, in vec2 fragCoord) { fragColor = vec4(1.0); }",
                            "vignette", alpha="opaque")
    own.write(tmp_path / "mine")
    clip = generator_clip(own, "g", "V1", 0, 50, frame_size=SIZE)
    client, backend = live(tmp_path)
    assert apply_edit(backend, {"tracks": [{"id": "V1", "kind": "video"}], "clips": [clip]}, FPS).ok
    assert list(effects_of(client, backend)) == ["placebo.shader"] and client.installed == {}


def test_a_failed_install_keeps_placebo_shader_and_says_why(tmp_path, kd_transport):
    client, backend = live(tmp_path)

    def refuse(name, descriptor):
        raise RuntimeError("Kdenlive did not load gen.gradient_drift")
    client.install_effect = refuse
    assert apply_edit(backend, spec(tmp_path), FPS).ok
    assert list(effects_of(client, backend)) == ["placebo.shader"]
    assert "did not load" in backend.install_errors["gradient_drift"]


def test_install_library_installs_every_generator(tmp_path):
    client, _ = live(tmp_path)
    ids = install_library(client)
    assert ids == {name: f"gen.{name}" for name in LIBRARY} and set(client.installed) == set(LIBRARY)
    assert client.installed["vignette"] == library_effect("vignette", tmp_path / "gen").descriptor
