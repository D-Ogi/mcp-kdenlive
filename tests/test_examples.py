"""The element coverage examples (docs/agent-guide/examples, item E16): each validates, applies and
previews offline; the table is whole; SKILL.md links every example; the live script's lines are
elements, not LIVE_TEST rows."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "agent-guide"
sys.path[:0] = [str(GUIDE / "tools"), str(ROOT / "scripts")]

import element_coverage as cov  # noqa: E402

FILES = cov.example_files()
MISSING = {14, 20, 26, 27, 30, 31, 32, 34, 36, 40, 41, 43, 47}


def test_the_table_has_the_54_elements_and_each_example_its_own_row():
    assert sorted(cov.ELEMENTS) == list(range(1, 55))
    assert set(FILES) == set(cov.ELEMENTS) - MISSING
    for n, f in FILES.items():
        assert cov.load(f).ROW == n, f.name


@pytest.mark.parametrize("n", sorted(FILES))
def test_the_example_validates_applies_and_previews(n, tmp_path):
    result = cov.offline(cov.load(FILES[n]), tmp_path)
    assert result.verdict == "PASS", result.detail


def test_skill_md_links_every_example_and_every_link_resolves():
    text = (GUIDE / "SKILL.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\((examples/[^)]+)\)", text)
    assert all((GUIDE / link).is_file() for link in links), [link for link in links if not (GUIDE / link).is_file()]
    assert {f"examples/{f.name}" for f in FILES.values()} <= set(links)


def test_the_coverage_file_has_a_row_per_element_and_the_totals():
    rows = cov.read_coverage(cov.COVERAGE)
    assert set(rows) == set(cov.ELEMENTS)
    assert all(rows[n][0] == "-" for n in MISSING)
    assert all(rows[n][0] in ("PASS", "FAIL", cov.NOT_RUN) for n in FILES)
    assert f"missing {len(MISSING)}" in cov.COVERAGE.read_text(encoding="utf-8")


def test_a_merge_keeps_the_cells_this_run_did_not_prove(tmp_path):
    path = tmp_path / "coverage.md"
    cov.write_coverage(path, {1: cov.Result("PASS")}, {1: cov.Result("FAIL")}, "2026-01-01")
    cov.write_coverage(path, {2: cov.Result("PASS")}, {}, "2026-01-02")
    rows = cov.read_coverage(path)
    assert rows[1] == ("PASS", "FAIL", "2026-01-01")
    assert rows[2] == ("PASS", cov.NOT_RUN, "2026-01-02")


def test_an_element_proved_by_a_live_test_row_points_to_that_row(tmp_path, monkeypatch, capsys):
    """live_all writes live-results.md after all scripts: copying the row would copy the gate before."""
    assert _fake_run(tmp_path, monkeypatch, ["--work", str(tmp_path), "--only", "53"]) == 0
    assert cov.read_coverage(tmp_path / "coverage.md")[53][1] == "row 68"


def _fake_run(tmp_path, monkeypatch, argv):
    import live_coverage
    monkeypatch.setenv("LIVE_FAKE", "1")
    return live_coverage.main(argv)


def test_the_live_script_lines_are_elements_not_live_test_rows(tmp_path, monkeypatch, capsys):
    import live_all
    code = _fake_run(tmp_path, monkeypatch, ["--work", str(tmp_path), "--only", "1,49"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "(element 1)" in out and "(element 49)" in out
    assert live_all.row_results(out) == {}
    rows = cov.read_coverage(tmp_path / "coverage.md")
    assert rows[1][:2] == ("PASS", "PASS") and rows[2][1] == cov.NOT_RUN


def test_the_fake_run_never_writes_the_guide_coverage_file(tmp_path, monkeypatch):
    assert _fake_run(tmp_path, monkeypatch, ["--work", str(tmp_path), "--out", str(cov.COVERAGE)]) == 2


def test_a_live_step_fails_when_nothing_is_applied(tmp_path, monkeypatch):
    """The live check needs the apply to change the timeline: with apply_edit doing nothing every step fails."""
    from mcp_kdenlive.edit import apply_edit as real
    from mcp_kdenlive.edit import plan

    def nothing(backend, spec, fps, context=None, **kw):
        return real(backend, spec, fps, context, **dict(kw, dry_run=True))

    import mcp_kdenlive.edit as edit
    monkeypatch.setattr(edit, "apply_edit", nothing)
    monkeypatch.setattr(plan, "apply_edit", nothing, raising=False)
    sys.path.insert(0, str(ROOT / "tests"))
    from fake_kdenlive import FakeClientWithUndoGroup
    client = FakeClientWithUndoGroup(project_path=tmp_path / "p.kdenlive")
    client.add_track("V1", False)
    for n in (1, 15):
        assert cov.live(cov.load(FILES[n]), tmp_path / str(n), client).verdict == "FAIL"


def test_live_all_runs_the_coverage_script():
    import live_all
    assert "live_coverage" in [s.name for s in live_all.scripts(Path("w"), {"video": "v", "audio": "a"})]


if os.environ.get("LIVE_FAKE"):  # the module's fake runs set it themselves
    pytestmark = pytest.mark.skip("LIVE_FAKE is set for the whole run")
