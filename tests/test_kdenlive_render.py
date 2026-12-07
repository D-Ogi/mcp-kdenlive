"""E8: the render tool and preflight(render_path=...) on Kdenlive's render queue (fork F2, contract 5)."""

from __future__ import annotations

import os

from mcp_kdenlive.checks import kdenlive_render as kr
from mcp_kdenlive.checks.preflight import preflight
from mcp_kdenlive.edit import MemoryBackend

FPS = 25
PRESETS = [
    {"name": "WebM-VP9", "group": "Web", "extension": "webm", "editable": False, "error": ""},
    {"name": "MP4-H264/AAC", "group": "Generic", "extension": "mp4", "editable": False, "error": ""},
    {"name": "ProRes", "group": "Pro", "extension": "mov", "editable": False, "error": "codec prores_ks missing"},
]


class RenderError(RuntimeError):
    pass


class FakeRender:
    """The render calls of kdenlive_api (contract 5): ``ends`` says how each job ends, ``polls`` how many
    reads it stays running."""

    def __init__(self, ends="finished", polls=1, write=True):
        self.jobs: list[dict] = []
        self.calls: list[tuple] = []
        self.ends, self.polls, self.write = ends, polls, write

    def get_render_presets(self):
        return [dict(p) for p in PRESETS]

    def render(self, preset, path, in_point=None, out_point=None, overwrite=False, params=None):
        self.calls.append(("render", preset, path, in_point, out_point, overwrite, params))
        if preset not in [p["name"] for p in PRESETS]:
            raise RenderError(f"unknown preset {preset}")
        if os.path.exists(path) and not overwrite:
            raise RenderError("file exists")
        self.jobs.append({"path": path, "state": "waiting", "progress": 0, "error": "", "message": "",
                          "seconds": 0.0, "_polls": self.polls})
        return {"output": path, "warning": ""}

    def get_render_jobs(self):
        for j in self.jobs:
            if j["state"] in ("waiting", "running"):
                if j["_polls"] > 0:
                    j["_polls"] -= 1
                    j["state"], j["progress"] = "running", 50
                else:
                    j["state"], j["progress"], j["seconds"] = self.ends, 100, 1.5
                    if self.ends == "error":
                        j["error"] = "ffmpeg: Unknown encoder"
                    elif self.ends == "finished" and self.write:
                        with open(j["path"], "wb") as f:
                            f.write(b"x")
        return [{k: v for k, v in j.items() if not k.startswith("_")} for j in self.jobs]

    def find_render_job(self, path):
        want = os.path.normcase(os.path.abspath(path))
        found = [j for j in self.get_render_jobs() if os.path.normcase(os.path.abspath(j["path"])) == want]
        return found[-1] if found else None

    def wait_for_render(self, path, timeout=600, poll=1.0):
        for _ in range(int(timeout) + 1):
            job = self.find_render_job(path)
            if job is None:
                raise RenderError(f"no render job writes {path}")
            if job["state"] in kr.ENDED:
                return job
        raise TimeoutError(f"render of {path} still {job['state']} at {job['progress']}% after {timeout} s")

    def abort_render(self, path):
        self.calls.append(("abort", path))


def test_presets_list_names_groups_and_why_one_cannot_be_used():
    text = kr.presets_text(kr.presets(FakeRender()))
    assert "3 presets (2 usable here)" in text and "| ProRes | Pro | mov | cannot be used: codec prores_ks missing |" in text
    assert kr.default_preset(PRESETS)["name"] == "MP4-H264/AAC"
    old = type("Old", (), {"get_render_presets": lambda self: ["A", "B"]})()
    assert [p["name"] for p in kr.presets(old)] == ["A", "B"]


def test_render_waits_for_the_job_and_reports_it(tmp_path):
    client = FakeRender(polls=3)
    out = (tmp_path / "film.mp4").as_posix()
    got = kr.start_render(client, out, in_point=0, out_point=50, params={"crf": "18"})
    assert got.ok and got.preset == "MP4-H264/AAC" and got.job["state"] == "finished"
    assert client.calls == [("render", "MP4-H264/AAC", out, 0, 50, False, {"crf": "18"})]
    assert got.text().startswith(f"Render finished: {out} (preset 'MP4-H264/AAC', 1.5 s).")
    later = kr.start_render(FakeRender(polls=3), (tmp_path / "b.mp4").as_posix(), wait=False)
    assert later.ok and later.job["state"] == "running" and "get_render_jobs" in later.text()


def test_what_is_refused_before_kdenlive_is_asked(tmp_path):
    client = FakeRender()
    (tmp_path / "old.mp4").write_bytes(b"x")
    cases = {
        "relative_path": dict(path="film.mp4"),
        "no_folder": dict(path=(tmp_path / "missing" / "film.mp4").as_posix()),
        "file_exists": dict(path=(tmp_path / "old.mp4").as_posix()),
        "unknown_preset": dict(path=(tmp_path / "a.mp4").as_posix(), preset="H264"),
        "preset_unusable": dict(path=(tmp_path / "a.mov").as_posix(), preset="ProRes"),
        "bad_range": dict(path=(tmp_path / "a.mp4").as_posix(), in_point=50, out_point=50),
    }
    for code, args in cases.items():
        got = kr.start_render(client, **args)
        assert [p.code for p in got.problems] == [code], (code, got.problems)
        assert got.problems[0].fix and "Render not done" in got.text()
    assert client.calls == []
    assert "'MP4-H264/AAC'" in kr.start_render(client, (tmp_path / "a.mp4").as_posix(), preset="H264").problems[0].fix
    assert kr.start_render(client, (tmp_path / "old.mp4").as_posix(), overwrite=True).ok
    mismatch = kr.start_render(client, (tmp_path / "c.mkv").as_posix())
    assert mismatch.ok and "writes .mp4" in mismatch.warning


def test_a_failed_aborted_or_slow_job_is_a_problem(tmp_path):
    failed = kr.start_render(FakeRender(ends="error"), (tmp_path / "a.mp4").as_posix())
    assert [p.code for p in failed.problems] == ["render_failed"] and "Unknown encoder" in failed.problems[0].message
    aborted = kr.start_render(FakeRender(ends="aborted"), (tmp_path / "b.mp4").as_posix())
    assert [p.code for p in aborted.problems] == ["render_aborted"]
    slow = kr.start_render(FakeRender(polls=10), (tmp_path / "c.mp4").as_posix(), timeout=2)
    assert [p.code for p in slow.problems] == ["render_timeout"] and slow.job["state"] == "running"

    class Refusing(FakeRender):
        def render(self, *a, **k):
            raise RenderError("the timeline is empty")
    refused = kr.start_render(Refusing(), (tmp_path / "d.mp4").as_posix())
    assert [p.code for p in refused.problems] == ["render_refused"] and "timeline is empty" in refused.problems[0].message
    assert [p.code for p in kr.start_render(object(), "F:/x.mp4").problems] == ["render_unavailable"]


def test_jobs_table_shows_state_seconds_and_reason(tmp_path):
    client = FakeRender(ends="error", polls=0)
    kr.start_render(client, (tmp_path / "a.mp4").as_posix())
    text = kr.jobs_text(client.get_render_jobs())
    assert "| error | 100% | 1.5 | ffmpeg: Unknown encoder |" in text
    assert kr.jobs_text([]) == "No render jobs."


def _spec():
    return {"tracks": [{"id": "V1", "kind": "video"}],
            "clips": [{"id": "bg", "source": "color:#204060", "track": "V1", "start": 0, "duration": 50}]}


def _backend(client):
    b = MemoryBackend(fps=FPS)
    b.client = client
    return b


def test_preflight_waits_for_a_kdenlive_job_and_reports_its_failure(tmp_path):
    client = FakeRender(ends="error", polls=2)
    out = (tmp_path / "film.mp4").as_posix()
    kr.start_render(client, out, wait=False)
    r = preflight(_spec(), FPS, render_path=out, backend=_backend(client), contrast=False, out_dir=tmp_path / "pf")
    assert not r.ready and [p.code for p in r.errors] == ["render_failed"]
    assert any("did not finish (render_failed)" in s for s in r.skipped)


def test_preflight_waits_until_the_job_ends_before_it_checks_the_file(tmp_path):
    client = FakeRender(polls=3, write=False)
    out = (tmp_path / "film.mp4").as_posix()
    kr.start_render(client, out, wait=False)
    assert client.find_render_job(out)["state"] == "running"
    assert kr.await_for_check(client, out, 30) == []
    assert client.find_render_job(out)["state"] == "finished"
    assert kr.await_for_check(FakeRender(), out) == [] and kr.await_for_check(None, out) == []
    slow = FakeRender(polls=10)
    kr.start_render(slow, (tmp_path / "s.mp4").as_posix(), wait=False)
    assert [p.code for p in kr.await_for_check(slow, (tmp_path / "s.mp4").as_posix(), 2)] == ["render_timeout"]


def test_the_default_preset_is_software_and_usable():
    """E14: a hardware H.264 preset listed first, or one that carries an error, is not the default."""
    items = [{"name": "MP4-H264-NVENC", "group": "hw", "extension": "mp4", "error": ""},
             {"name": "MP4-H264/AAC-broken", "group": "Generic", "extension": "mp4", "error": "codec libx264 missing"},
             {"name": "MP4-H264/AAC", "group": "Generic", "extension": "mp4", "error": ""}]
    assert kr.default_preset(items)["name"] == "MP4-H264/AAC"
    assert kr.default_preset(items[:1])["name"] == "MP4-H264-NVENC"  # hardware only: still a choice
    assert kr.default_preset(items[1:2]) is None
