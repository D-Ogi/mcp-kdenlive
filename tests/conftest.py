"""The KdenliveBackend tests run on both transports: one batch per apply, and one call at a time."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hold as _hold  # noqa: E402  (the hold of board rule 13, item E11)

BOTH_TRANSPORTS = {"test_kdenlive_backend", "test_mixes", "test_sound", "test_effects", "test_edit_spec",
                   "test_edit_spec_tools", "test_batch_backend", "test_colour_clips", "test_clock_keys",
                   "test_generator_install"}


def pytest_generate_tests(metafunc):
    if metafunc.module.__name__.rsplit(".", 1)[-1] in BOTH_TRANSPORTS and "kd_transport" in metafunc.fixturenames:
        metafunc.parametrize("kd_transport", ["batch", "single"], indirect=True)


@pytest.fixture(autouse=True)
def kd_transport(request, monkeypatch):
    """``"single"`` takes ``batch`` away from the fake clients, so the backend calls one at a time."""
    mode = getattr(request, "param", "batch")
    if mode == "single":
        from fake_kdenlive import FakeClient
        monkeypatch.setattr(FakeClient, "batch", None)
    return mode


@pytest.fixture(autouse=True)
def no_real_dialogs(monkeypatch):
    """KdenliveBackend.connect answers Kdenlive's modal dialogs through window access; never in tests."""
    from mcp_kdenlive.edit import kdenlive_backend
    monkeypatch.setattr(kdenlive_backend, "dismiss_dialogs", lambda: [])


# -- the hold (tests/hold.py) ------------------------------------------------------------------

def pytest_configure(config):
    path = _hold.hold_file()
    config._hold_gate = _hold.Gate(path) if path is not None else None


def pytest_sessionstart(session):
    gate = session.config._hold_gate
    if gate is None:
        return
    gate.install()
    h = _hold.current(gate.path)
    if h is not None and h.starts_within(gate.clock(), _hold.FULL_RUN_MINUTES) and             _hold.is_full_run(list(session.config.invocation_params.args), Path(str(session.config.invocation_params.dir))):
        gate.remove()
        pytest.exit(f"full run refused: {_hold.REASON.format(until=h.until)} (the hold file {gate.path} "
                    f"says {'now' if h.active(gate.clock()) else 'within ' + str(_hold.FULL_RUN_MINUTES) + ' min'}); "
                    "run single pure-Python test files, or wait", returncode=1)


def _held(report) -> bool:
    return report.skipped and isinstance(report.longrepr, tuple) and str(report.longrepr[2]).startswith(
        "Skipped: hold until")


def pytest_runtest_logreport(report):
    if _held(report):
        _HELD.append((report.nodeid, str(report.longrepr[2])[len("Skipped: "):]))


def pytest_collectreport(report):
    """A module that starts melt, ffmpeg or ffprobe while it is imported is held as a whole."""
    if _held(report):
        _HELD.append((report.nodeid + " (the whole module)", str(report.longrepr[2])[len("Skipped: "):]))


_HELD: list[tuple[str, str]] = []


def pytest_terminal_summary(terminalreporter):
    if _HELD:
        terminalreporter.write_line(f"HELD: {len(_HELD)} test(s) or module(s) skipped by the hold, {_HELD[-1][1]} "
                                    "(they start melt, ffmpeg or ffprobe); this run is not a pass",
                                    red=True, bold=True)
        for nodeid, _ in _HELD[:20]:
            terminalreporter.write_line(f"  held: {nodeid}")


def pytest_sessionfinish(session, exitstatus):
    gate = getattr(session.config, "_hold_gate", None)
    if gate is not None:
        gate.remove()
    if _HELD and exitstatus in (0, 5):  # 5: nothing ran because every module was held
        session.exitstatus = 1
