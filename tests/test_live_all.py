"""scripts/live_all.py (board rule 8): counting, time limit, the scratch project, one table, exit code."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("live_all", Path(__file__).resolve().parents[1] / "scripts" / "live_all.py")
live_all = importlib.util.module_from_spec(SPEC)
sys.modules["live_all"] = live_all  # dataclasses look the module up
SPEC.loader.exec_module(live_all)


def test_count_reads_every_report_form_of_the_live_scripts():
    smoke = "INFO  x\nPASS  connect: 25 fps\nFAIL  apply: moved\nPASS  undo\nFAIL  smoke: 2 of 3 step(s) passed\n"
    assert live_all.count(smoke) == (2, 1, ["FAIL  apply: moved"])
    batch = "version 26.12\nPASS one group: ok\nFAIL wrong expect: kept\n1 of 2 passed\n"
    assert live_all.count(batch) == (1, 1, ["FAIL wrong expect: kept"])
    audit = "| method | result | detail |\n|---|---|---|\n| set_clip_volume | OK | 0 -> -6 |\n| fade | FAIL | no step |\n"
    assert live_all.count(audit) == (1, 1, ["| fade | FAIL | no step |"])
    timing = "| what (batch) | median s | goal s | |\n|---|---|---|---|\n| one call | 0.010 |  |  |\n" \
             "| apply of 60 operations | 2.400 | 2.0 | MISSED |\n| describe of 20 clips | 0.100 | 0.3 | met |\n"
    assert live_all.count(timing) == (1, 1, ["| apply of 60 operations | 2.400 | 2.0 | MISSED |"])


def scripts_in(folder: Path) -> list:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "good.py").write_text("print('PASS  a')\nprint('PASS  b')\n", encoding="utf-8")
    (folder / "bad.py").write_text("import sys\nprint('PASS  a')\nprint('FAIL  b: | pipe')\nsys.exit(1)\n",
                                   encoding="utf-8")
    (folder / "crash.py").write_text("raise ValueError('no Kdenlive')\n", encoding="utf-8")
    (folder / "hang.py").write_text("import time\nprint('PASS  a', flush=True)\ntime.sleep(60)\n", encoding="utf-8")
    return [live_all.Script(n, []) for n in ("good", "bad", "crash", "hang")]


def test_run_script_keeps_exit_code_failures_and_stops_a_script_over_its_limit(tmp_path):
    folder = tmp_path / "scripts"
    good, bad, crash, hang = scripts_in(folder)
    r = live_all.run_script(good, 60, tmp_path / "good.log", folder=folder)
    assert (r.ok, r.code, r.passed, r.failed) == (True, 0, 2, 0)
    assert (tmp_path / "good.log").read_text(encoding="utf-8").count("PASS") == 2
    r = live_all.run_script(bad, 60, tmp_path / "bad.log", folder=folder)
    assert (r.ok, r.code, r.passed, r.failed, r.failures) == (False, 1, 1, 1, ["FAIL  b: | pipe"])
    r = live_all.run_script(crash, 60, tmp_path / "crash.log", folder=folder)
    assert r.code == 1 and r.failures == ["ValueError: no Kdenlive"]  # a crash shows its last line
    r = live_all.run_script(hang, 1, tmp_path / "hang.log", folder=folder)
    assert r.code is None and not r.ok and "stopped after 1 s" in r.note
    text = live_all.table([live_all.run_script(good, 60, tmp_path / "g.log", folder=folder), r,
                           live_all.run_script(bad, 60, tmp_path / "b.log", folder=folder)])
    assert "| good | pass | 0 | 2 | 0 |" in text and "| hang | FAIL | - |" in text
    assert "FAIL  b: / pipe" in text  # a | in a failed line does not break the table
    assert text.endswith("1 of 3 script(s) passed; failed: hang, bad")


class FakeClient:
    def __init__(self, unsaved: bool = False):
        self.unsaved, self.saved, self.news = unsaved, [], []

    def new_project(self, name: str = "", discard: bool = False) -> str:
        if self.unsaved and not discard:
            raise RuntimeError("refused: unsaved changes")
        self.unsaved = False
        self.news.append(discard)
        return "untitled"

    def save_project_as(self, path: str) -> bool:
        self.saved.append(path)
        return True

    def get_project_fps(self):
        return 25.0

    def get_project_resolution_width(self):
        return 320

    def get_project_resolution_height(self):
        return 180


def test_unsaved_changes_of_the_open_project_stop_the_run_unless_discard(tmp_path, capsys):
    client = FakeClient(unsaved=True)
    with pytest.raises(live_all.ProjectRefused, match="save or close it, or pass --discard"):
        live_all.fresh_project(client, tmp_path / "p.kdenlive", False)
    assert client.saved == []
    assert live_all.main(["--work", str(tmp_path / "w"), "--out", str(tmp_path / "t.txt")], client=client) == 2
    assert "unsaved changes" in capsys.readouterr().err and not (tmp_path / "t.txt").exists()
    assert live_all.fresh_project(client, tmp_path / "p.kdenlive", True) == (tmp_path / "p.kdenlive").as_posix()


def test_main_gives_each_script_a_new_scratch_project_and_writes_one_table(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "scripts"
    fakes = scripts_in(folder)[:2]
    monkeypatch.setattr(live_all, "SCRIPTS", folder)
    monkeypatch.setattr(live_all, "make_media", lambda work, fps, size: {"video": "v.mp4", "audio": "a.wav"})
    monkeypatch.setattr(live_all, "scripts", lambda work, media: fakes)
    client, work, out = FakeClient(), tmp_path / "w", tmp_path / "logs" / "live_all.txt"
    results = ["--results", str(tmp_path / "live-results.md")]
    assert live_all.main(["--work", str(work), "--out", str(out), *results], client=client) == 1  # "bad" fails
    assert client.news == [False, True, True]  # the person's project never discarded; our scratch ones are
    assert client.saved == [(work / n / "scratch.kdenlive").as_posix() for n in ("start", "good", "bad")]
    text = out.read_text(encoding="utf-8")
    assert "| good | pass |" in text and "| bad | FAIL | 1 |" in text and "1 of 2 script(s) passed" in text
    assert "rows covered 0 of " in text
    assert live_all.main(["--work", str(work), "--out", str(out), "--only", "good", *results],
                         client=FakeClient()) == 0
    assert live_all.main(["--work", str(work), "--out", str(out), "--skip", "nope", *results],
                         client=FakeClient()) == 2
    assert "unknown script name(s): nope" in capsys.readouterr().err


def test_every_live_script_is_run_or_named_as_left_out():
    here = {p.stem for p in (Path(live_all.__file__).parent).glob("live_*.py")} - {"live_all"}
    run = {s.name for s in live_all.scripts(Path("w"), {"video": "v", "audio": "a"})}
    assert here == run, "a new live script must be added to live_all.scripts"


def test_the_media_folder_has_what_live_undo_audit_reads(tmp_path):
    video = tmp_path / "av_testsrc.mp4"
    video.write_bytes(b"not a real video")
    live_all.side_media(tmp_path, str(video), (1920, 1080))
    title = (tmp_path / "title.kdenlivetitle").read_text(encoding="utf-8")
    assert title.startswith('<kdenlivetitle width="1920" height="1080"') and "Smoke test" in title
    assert (tmp_path / "shot2.mp4").read_bytes() == b"not a real video"


def test_steps_name_their_rows_and_a_row_passes_only_when_all_its_steps_do():
    out = ("PASS  a (row 1)\nFAIL  b (rows 1, 2)\nPASS  c (rows 3 to 5)\nINFO  d (row 9)\n"
           "| U1 undo (row 6) | OK | x |\n| U2 (row 7) | FAIL | y |\n| info (row 8) | z |\n"
           "PASS  smoke: 2 of 3 step(s) passed\n")
    assert live_all.row_results(out) == {1: False, 2: False, 3: True, 4: True, 5: True, 6: True, 7: False}


def test_a_row_checked_by_two_scripts_passes_only_when_both_pass(tmp_path):
    """E23 a: rows 31, 36, 45 and 46 are in live_smoke_fx and in live_undo_audit."""
    path = tmp_path / "live-results.md"
    fx = live_all.Row("live_smoke_fx", 1, 0, 1, 1.0, rows={31: False, 36: True})
    audit = live_all.Row("live_undo_audit", 0, 2, 0, 1.0, rows={31: True, 36: True})
    assert live_all.write_results(path, [fx, audit], "2026-12-07 11:00", [31, 36]) == \
        "rows covered 2 of 2, passed 1"
    text = path.read_text(encoding="utf-8")
    assert "| 31 | FAIL | 2026-12-07 11:00 | live_smoke_fx, live_undo_audit |" in text
    assert "| 36 | PASS | 2026-12-07 11:00 | live_smoke_fx, live_undo_audit |" in text
    assert live_all.read_results(path)[31] == ("FAIL", "2026-12-07 11:00", "live_smoke_fx, live_undo_audit")


def test_live_all_refuses_to_run_with_live_fake_set(tmp_path, monkeypatch, capsys):
    """E23 b: with LIVE_FAKE the scripts run against the fake but their rows would be written as live."""
    from fake_kdenlive import FakeClient
    monkeypatch.setenv("LIVE_FAKE", "1")
    client = FakeClient()
    assert live_all.main(["--work", str(tmp_path / "w"), "--out", str(tmp_path / "t.txt"),
                          "--results", str(tmp_path / "r.md")], client=client) == 2
    err = capsys.readouterr().err.strip().splitlines()
    assert len(err) == 1 and "LIVE_FAKE" in err[0]
    assert not (tmp_path / "r.md").exists() and not (tmp_path / "w").exists() and client.log == []


def test_the_results_file_is_merged_and_the_coverage_line_counts_rows_of_live_test(tmp_path):
    path = tmp_path / "live-results.md"
    first = live_all.Row("live_a", 0, 2, 0, 1.0, rows={1: True, 2: True})
    assert live_all.write_results(path, [first], "2026-12-07 09:00", [1, 2, 3, 4]) == \
        "rows covered 2 of 4, passed 2"
    second = live_all.Row("live_b", 1, 0, 1, 1.0, rows={2: False, 3: False, 99: True})
    assert live_all.write_results(path, [second], "2026-12-07 10:00", [1, 2, 3, 4]) == \
        "rows covered 3 of 4, passed 1"
    text = path.read_text(encoding="utf-8")
    assert "| 1 | PASS | 2026-12-07 09:00 | live_a |" in text and "| 2 | FAIL | 2026-12-07 10:00 | live_b |" in text
    assert "do not edit by hand" in text
    assert live_all.live_test_rows()[:3] == [1, 2, 3]
