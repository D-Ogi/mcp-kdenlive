"""E15: every LIVE_TEST.md row has a step in a live script, and the row scripts run against the fake.

The scripts run in this process (``LIVE_FAKE=1``), so the hold gate of conftest.py holds their melt and
ffmpeg runs. Rows whose guess the fake does not model fail there, and only those: the fake's monitor is
melt drawing what ``describe`` reads (no subtitles), it has no render queue, and it does not mix the
sound parts of a mixed pair.
"""

from __future__ import annotations

import importlib
import re
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import live_all  # noqa: E402

from mcp_kdenlive.vector.render import _melt  # noqa: E402

needs_melt = pytest.mark.skipif(not _melt(None).exists(), reason="needs melt")

FAKE_CANNOT = {"live_effects": set(), "live_mixes": set(),"live_titles": {50}, "live_speed": {68}, "live_smoke": set()}


def named_rows() -> dict[int, set[str]]:
    """Each row and the scripts whose step lines or ``steps.add`` calls name it."""
    out: dict[int, set[str]] = {}
    for f in SCRIPTS.glob("live_*.py"):
        text = f.read_text(encoding="utf-8")
        rows = {r for line in text.splitlines() for r in live_all.rows_of(line)}
        for m in re.finditer(r"steps\.add\((\d+|\([\d, ]+\))", text):
            rows.update(int(x) for x in re.findall(r"\d+", m.group(1)))
        for r in rows:
            out.setdefault(r, set()).add(f.stem)
    return out


def test_every_row_of_live_test_has_a_step_in_a_script_live_all_runs():
    named = named_rows()
    run = {s.name for s in live_all.scripts(Path("w"), {"video": "v", "audio": "a"})}
    missing = [r for r in live_all.live_test_rows() if not named.get(r, set()) & run]
    assert missing == [], f"rows without a step in a script live_all runs: {missing}"


def test_live_test_points_to_the_results_file():
    text = (SCRIPTS.parent / "docs" / "agent-guide" / "LIVE_TEST.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| (\d+) \|.*\| (.*?) \|$", text, re.M)
    assert rows and all("live-results.md" in result for _, result in rows), \
        [n for n, result in rows if "live-results.md" not in result]


def run_fake(name: str, tmp_path: Path, monkeypatch, capsys) -> str:
    monkeypatch.setenv("LIVE_FAKE", "1")
    monkeypatch.setattr(sys, "argv", [name, "--work", str(tmp_path / name)])
    for mod in [m for m in sys.modules if m in ("live_smoke", "rowsteps", name)]:
        del sys.modules[mod]
    module = importlib.import_module(name)
    module.main()
    return capsys.readouterr().out


@needs_melt
@pytest.mark.parametrize("name", sorted(FAKE_CANNOT))
def test_a_row_script_runs_against_the_fake(name, tmp_path, monkeypatch, capsys):
    out = run_fake(name, tmp_path, monkeypatch, capsys)
    rows = live_all.row_results(out)
    failed = {r for r, ok in rows.items() if not ok}
    assert failed == FAKE_CANNOT[name], out
    if name != "live_smoke":
        module = sys.modules[name]
        assert set(rows) == set(module.steps.rows())  # every registered step printed its rows


PASS_WITHOUT_APPLY = {"live_mixes": set(), "live_effects": set(), "live_speed": set(), "live_titles": {58}}
"""Rows that pass when Live.apply only claims success (the mutant of E15): row 58 applies nothing."""


@needs_melt
@pytest.mark.parametrize("name", sorted(PASS_WITHOUT_APPLY))
def test_a_step_fails_when_nothing_is_applied(name, tmp_path, monkeypatch, capsys):
    """E23 c: each step sees what it applied before it reads the result (rows 39 and 54 did not)."""
    monkeypatch.setenv("LIVE_FAKE", "1")
    monkeypatch.setattr(sys, "argv", [name, "--work", str(tmp_path / name)])
    for mod in [m for m in sys.modules if m in ("live_smoke", "rowsteps", name)]:
        del sys.modules[mod]
    import rowsteps

    class Claimed:
        ok, summary, problems, operations = True, "(mutant: nothing applied)", [], []
    monkeypatch.setattr(rowsteps.Live, "apply", lambda self, *a, **k: Claimed())
    importlib.import_module(name).main()
    rows = live_all.row_results(capsys.readouterr().out)
    assert rows and {r for r, ok in rows.items() if ok} == PASS_WITHOUT_APPLY[name]
