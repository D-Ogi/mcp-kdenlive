"""E23 d: the map data folder comes from CRAFT_ROOT, not from a CraftRoot on C: that is gone."""

from __future__ import annotations

from mcp_kdenlive.tools import geo_utils


def test_the_craft_root_comes_from_craft_root(tmp_path, monkeypatch):
    data = tmp_path / "share" / "mlt" / "mapclip" / "data"
    data.mkdir(parents=True)
    monkeypatch.delenv("MLT_DATA", raising=False)
    monkeypatch.setenv("CRAFT_ROOT", str(tmp_path))
    assert geo_utils._find_data_dir() == str(data)


def test_mlt_data_comes_first(tmp_path, monkeypatch):
    (tmp_path / "mlt" / "mapclip" / "data").mkdir(parents=True)
    monkeypatch.setenv("MLT_DATA", str(tmp_path / "mlt"))
    monkeypatch.setenv("CRAFT_ROOT", str(tmp_path / "nowhere"))
    assert geo_utils._find_data_dir() == str(tmp_path / "mlt" / "mapclip" / "data")
