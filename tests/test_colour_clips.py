"""Colour clips: {"source": "color:#rrggbb"} in validate, MemoryBackend, the preview and KdenliveBackend."""

from __future__ import annotations

import xml.etree.ElementTree as ET

import pytest
from PIL import Image

from mcp_kdenlive.edit import MemoryBackend, apply_edit, describe, validate
from mcp_kdenlive.edit.colour import colour_key, colour_png
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend, same_file
from mcp_kdenlive.preview import render_frames, spec_to_mlt
from mcp_kdenlive.vector.render import _melt

from fake_kdenlive import FakeClientWithUndoGroup

FPS = 25
SIZE = (320, 180)
needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")


def spec(*colours: str) -> dict:
    return {"tracks": [{"id": "V1", "kind": "video"}, {"id": "A1", "kind": "audio"}],
            "clips": [{"id": f"c{i}", "source": f"color:{c}", "track": "V1", "start": i * 30, "duration": 25}
                      for i, c in enumerate(colours)]}


KEYS = [("color:#112233", "#112233ff"), ("color:#11223380", "#11223380"), ("COLOR: #AABBCC", "#aabbccff"),
        ("0x112233ff", "#112233ff"), ("F:/w/colours/colour_112233ff.png", "#112233ff"), ("color:red", None),
        ("color:#1234", None), ("C:/media/a.mp4", None), (None, None)]


@pytest.mark.parametrize("source,key", KEYS)
def test_colour_key_reads_every_form(source, key):
    assert colour_key(source) == key


def test_validate_checks_the_colour_and_its_track():
    assert validate(spec("#000000", "#ff000080"), FPS) == []
    [p] = validate(spec("red"), FPS)
    assert p.code == "bad_color" and p.where == "clips[0] (id 'c0').source" and "color:#000000" in p.fix
    bad = spec("#000000")
    bad["clips"][0]["track"] = "A1"
    assert [p.code for p in validate(bad, FPS)] == ["wrong_track_kind"]


def test_memory_backend_round_trip():
    memory = MemoryBackend(fps=FPS, frame_size=SIZE)
    assert apply_edit(memory, spec("#112233"), FPS).ok
    assert describe(memory)["clips"][0]["source"] == "color:#112233"
    assert apply_edit(memory, describe(memory), FPS, dry_run=True).operations == []


def test_preview_uses_mlt_colour_producer(tmp_path):
    root = ET.parse(spec_to_mlt(spec("#11223380"), FPS, SIZE, path=tmp_path / "p.mlt").path).getroot()
    props = [{p.get("name"): p.text for p in prod.findall("property")} for prod in root.findall("producer")]
    assert {"mlt_service": "color", "resource": "0x11223380"} in [
        {k: v for k, v in p.items() if k in ("mlt_service", "resource")} for p in props]


@needs_melt
def test_preview_draws_the_colour(tmp_path):
    frames = render_frames(spec("#3366cc"), [10], tmp_path / "f", FPS, frame_size=SIZE)
    r, g, b = Image.open(frames.paths[10]).convert("RGB").getpixel((160, 90))
    assert abs(r - 0x33) <= 3 and abs(g - 0x66) <= 3 and abs(b - 0xcc) <= 3


def fresh(tmp_path):
    client = FakeClientWithUndoGroup(project_path=tmp_path / "film.kdenlive")
    client.add_track("V1", False)
    client.add_track("A1", True)
    client.undo_stack.clear()
    return client


def test_kdenlive_makes_one_colour_clip_per_colour_in_one_undo_step(tmp_path, kd_transport):
    client = fresh(tmp_path)
    backend = KdenliveBackend(client)
    result = apply_edit(backend, spec("#112233", "#112233", "#445566"), FPS)
    assert result.ok, result.problems
    assert [c[0] for c in backend.calls].count("create_color_clip") == 2
    assert len(client.undo_stack) == 1
    assert sorted(b["url"] for b in client.bin.values()) == ["0x112233ff", "0x445566ff"]
    again = KdenliveBackend(client)
    assert [c["source"] for c in describe(again)["clips"]] == ["color:#112233", "color:#112233", "color:#445566"]
    assert apply_edit(again, spec("#112233", "#112233", "#445566"), FPS, dry_run=True).operations == []
    backend.undo_last_apply()
    assert not client.clips


def test_a_colour_clip_with_an_empty_url_keeps_its_source(tmp_path, kd_transport):
    client = fresh(tmp_path)
    client.colour_url = "empty"
    assert apply_edit(KdenliveBackend(client), spec("#112233"), FPS).ok
    assert describe(KdenliveBackend(client))["clips"][0]["source"] == "color:#112233"


def test_without_create_color_clip_a_png_of_the_colour_is_imported(tmp_path, kd_transport, monkeypatch):
    monkeypatch.setenv("MCP_KDENLIVE_WORK_DIR", str(tmp_path / "work"))
    client = fresh(tmp_path)
    client.create_color_clip = None
    backend = KdenliveBackend(client)
    assert apply_edit(backend, spec("#112233"), FPS).ok
    [item] = client.bin.values()
    assert item["url"].endswith("colours/colour_112233ff.png") or item["url"].endswith("colours\\colour_112233ff.png")
    assert Image.open(item["url"]).size == (1920, 1080)  # the fake's project size
    assert Image.open(item["url"]).getpixel((5, 5)) == (0x11, 0x22, 0x33, 0xff)
    again = KdenliveBackend(client)
    assert describe(again)["clips"][0]["source"] == "color:#112233"
    assert apply_edit(again, spec("#112233"), FPS, dry_run=True).operations == []
    assert same_file(item["url"], "color:#112233") and not same_file(item["url"], "color:#112234")
    assert colour_png("color:#112233", (8, 8), tmp_path / "work").name == "colour_112233ff.png"
