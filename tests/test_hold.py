"""E11: the hold is enforced by the test run (tests/hold.py, hooks in tests/conftest.py)."""

from __future__ import annotations

import datetime as dt
import os
import subprocess
import sys
from pathlib import Path

import pytest

import hold

TESTS = Path(__file__).resolve().parent
AT = dt.datetime(2026, 12, 7, 7, 15)


def test_the_first_line_says_the_hold():
    assert hold.parse("00:00\n# comment") is None
    assert hold.parse("") is None and hold.parse("soon") is None
    until = hold.parse("07:30\n")
    assert until.active(AT) and not until.active(AT.replace(hour=7, minute=30)) and until.until == "07:30"
    rng = hold.parse("07:14-07:24")
    assert rng.active(AT) and not rng.active(AT.replace(minute=24)) and not rng.active(AT.replace(minute=13))
    later = hold.parse("07:19-07:29")
    assert not later.active(AT) and later.starts_within(AT, 5) and not later.starts_within(AT, 3)
    assert not hold.parse("07:00").starts_within(AT, 5)


def test_where_the_hold_file_is(tmp_path):
    pointer = tmp_path / ".hold_file_path"
    assert hold.hold_file({}, pointer) is None
    pointer.write_text("F:/somewhere/hold.txt\nignored\n", encoding="utf-8")
    assert hold.hold_file({}, pointer) == Path("F:/somewhere/hold.txt")
    assert hold.hold_file({hold.ENV: "G:/h.txt"}, pointer) == Path("G:/h.txt")


@pytest.mark.parametrize("args, heavy", [
    (["ffmpeg", "-y"], True), (["C:/Apps/ffmpeg/bin/ffprobe.exe"], True), ([Path("F:/mlt/melt.exe"), "x"], True),
    ("melt -version", True), ([sys.executable, "-c", "pass"], False), (["meltdown"], False), ([], False),
])
def test_heavy_processes_are_named_by_their_program(args, heavy):
    assert hold.is_heavy(args) is heavy


def test_a_full_run_is_no_file_named_or_the_tests_folder(tmp_path):
    assert hold.is_full_run([], tmp_path, TESTS)
    assert hold.is_full_run(["-q", str(TESTS)], tmp_path, TESTS)
    assert not hold.is_full_run([str(TESTS / "test_hold.py")], tmp_path, TESTS)
    assert not hold.is_full_run([str(TESTS / "test_hold.py") + "::test_where_the_hold_file_is"], tmp_path, TESTS)
    assert hold.is_full_run(["-k", "not slow"], tmp_path, TESTS)


def test_the_gate_holds_only_heavy_processes_inside_a_hold(tmp_path):
    f = tmp_path / "hold.txt"
    f.write_text("07:14-07:24\n", encoding="utf-8")
    gate = hold.Gate(f, clock=lambda: AT)
    with pytest.raises(pytest.skip.Exception, match="hold until 07:24"):
        gate.check(["ffmpeg", "-version"])
    gate.check([sys.executable, "-c", "pass"])
    hold.Gate(f, clock=lambda: AT.replace(minute=30)).check(["ffmpeg"])
    f.write_text("00:00\n", encoding="utf-8")
    gate.check(["melt"])


def _child(tmp_path: Path, test_source: str, hold_line: str, *args: str) -> subprocess.CompletedProcess:
    """A pytest run in its own folder with this conftest's hooks and a hold file."""
    (tmp_path / "conftest.py").write_text(
        "import importlib.util, sys\n"
        f"sys.path.insert(0, {str(TESTS)!r})\n"
        f"spec = importlib.util.spec_from_file_location('mcp_tests_conftest', {str(TESTS / 'conftest.py')!r})\n"
        "m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)\n"
        "for n in ('pytest_configure', 'pytest_sessionstart', 'pytest_runtest_logreport', 'pytest_collectreport',\n"
        "          'pytest_terminal_summary', 'pytest_sessionfinish'):\n"
        "    globals()[n] = getattr(m, n)\n", encoding="utf-8")
    (tmp_path / "test_child.py").write_text(test_source, encoding="utf-8")
    hold_file = tmp_path / "hold.txt"
    hold_file.write_text(hold_line + "\n", encoding="utf-8")
    env = dict(os.environ, **{hold.ENV: str(hold_file)})
    return subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", *args],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
                          stdin=subprocess.DEVNULL)


def _range(start: int, end: int) -> str:
    now = dt.datetime.now()
    a, b = now + dt.timedelta(minutes=start), now + dt.timedelta(minutes=end)
    if a.date() != now.date() or b.date() != now.date():
        pytest.skip("too close to midnight for a range around now")
    return f"{a:%H:%M}-{b:%H:%M}"


CHILD = '''
import subprocess, sys
def test_ffmpeg():
    subprocess.run(["ffmpeg", "-version"], capture_output=True)
def test_python():
    subprocess.run([sys.executable, "-c", "pass"], check=True)
'''


def test_a_run_with_held_tests_says_so_and_fails(tmp_path):
    got = _child(tmp_path, CHILD, _range(-1, 3), "test_child.py")
    assert got.returncode == 1, got.stdout + got.stderr
    assert "HELD: 1 test(s) or module(s)" in got.stdout and "1 passed" in got.stdout and "1 skipped" in got.stdout


def test_a_module_that_starts_ffmpeg_on_import_is_held_as_a_whole(tmp_path):
    source = ("import subprocess\n"
              "subprocess.run(['ffmpeg', '-version'], capture_output=True)\n"
              "def test_a():\n"
              "    pass\n")
    got = _child(tmp_path, source, _range(-1, 3), "test_child.py")
    out = got.stdout + got.stderr
    assert got.returncode == 1 and "HELD: 1 test(s) or module(s)" in out and "hold until" in out, out
    assert "outside of a test" not in out and "error" not in out.lower()


def test_a_full_run_refuses_to_start_before_a_hold(tmp_path):
    got = _child(tmp_path, "def test_nothing():\n    pass\n", _range(3, 10))
    assert got.returncode == 1 and "full run refused: hold until" in got.stdout + got.stderr, got.stdout + got.stderr
    named = _child(tmp_path, "def test_nothing():\n    pass\n", _range(3, 10), "test_child.py")
    assert named.returncode == 0, named.stdout


def test_without_a_hold_file_there_is_no_hold_logic(monkeypatch, tmp_path):
    monkeypatch.delenv(hold.ENV, raising=False)
    assert hold.hold_file(os.environ, tmp_path / "missing") is None
