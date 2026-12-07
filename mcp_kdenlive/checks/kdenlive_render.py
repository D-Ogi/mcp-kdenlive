"""Render through Kdenlive's own queue (fork F2, scripting contract 5), with no window.

The client calls (``kdenlive_api.dbus_client``):

- ``get_render_presets()`` -> ``[{"name", "group", "extension", "editable", "error"}]`` (``error``: why the
  preset cannot be used here, else "");
- ``render(preset, path, in_point, out_point, overwrite, params)`` -> ``{"output", "warning"}``, or
  ``RenderError`` with Kdenlive's reason. ``out_point`` is the first frame NOT rendered. The project
  is not changed (no undo step);
- ``get_render_jobs()`` -> ``[{"path", "state", "progress", "error", "message", "started", "finished",
  "seconds"}]``, ``state`` one of waiting, running, finished, error, aborted;
- ``wait_for_render(path, timeout)`` -> the job when it ends, ``TimeoutError`` before that;
  ``find_render_job(path)``; ``abort_render(path)``.

``start_render`` checks what it can before it asks Kdenlive (absolute path, existing folder, the
preset, an existing file without ``overwrite``), then waits for the job when asked. Every refusal is a
``Problem`` with a fix line.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import Problem

ENDED = ("finished", "error", "aborted")
DEFAULT_WAIT = 900.0


@dataclass
class RenderResult:
    output: str = ""
    preset: str = ""
    warning: str = ""
    job: dict | None = None
    problems: list[Problem] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems

    def text(self) -> str:
        if self.problems:
            return "\n".join([f"Render not done: {len(self.problems)} problem(s)."]
                             + [f"[{p.code}] {p.where}: {p.message}\nFix: {p.fix}" for p in self.problems])
        job = self.job or {}
        state = job.get("state", "started")
        line = f"Render {state}: {self.output} (preset {self.preset!r}"
        if job.get("seconds"):
            line += f", {float(job['seconds']):.1f} s"
        line += ")."
        if state != "finished":
            line += " Read get_render_jobs, or run preflight with render_path to wait for it and check it."
        return line + (f"\nWarning from Kdenlive: {self.warning}" if self.warning else "")


def _missing(client: Any, *names: str) -> Problem | None:
    lacking = [n for n in names if not callable(getattr(client, n, None))]
    if lacking:
        return Problem("render_unavailable", "client", f"the Kdenlive client has no {', '.join(lacking)} "
                       "(render through the script API, fork F2)",
                       "Update kdenlive-api and Kdenlive to the fork build with scripting contract 5.")
    return None


def presets(client: Any) -> list[dict]:
    """The presets as dicts; an old client's plain names become ``{"name": n}``."""
    out = []
    for p in client.get_render_presets() or []:
        out.append(dict(p) if isinstance(p, dict) else {"name": str(p), "group": "", "extension": "",
                                                        "editable": False, "error": ""})
    return out


def presets_text(items: list[dict]) -> str:
    if not items:
        return "No render presets found."
    usable = [p for p in items if not p.get("error")]
    lines = [f"{len(items)} presets ({len(usable)} usable here):", "| name | group | extension | note |",
             "|---|---|---|---|"]
    for p in items:
        lines.append(f"| {p.get('name', '')} | {p.get('group', '')} | {p.get('extension', '')} | "
                     f"{('cannot be used: ' + p['error']) if p.get('error') else ''} |")
    return "\n".join(lines)


def default_preset(items: list[dict]) -> dict | None:
    """The first usable MP4 H.264 preset, else the first usable one; presets that carry an ``error`` are
    skipped, and software presets come before hardware ones (group ``hw``: they need a matching GPU)."""
    usable = [p for p in items if not p.get("error")]
    usable.sort(key=lambda p: str(p.get("group", "")).lower() == "hw")  # stable: keeps Kdenlive's order
    for p in usable:
        name = str(p.get("name", ""))
        if str(p.get("extension", "")).lower().lstrip(".") == "mp4" and ("264" in name):
            return p
    return usable[0] if usable else None


def pick_preset(items: list[dict], name: str) -> tuple[dict | None, Problem | None]:
    if not name:
        p = default_preset(items)
        if p is None:
            return None, Problem("no_preset", "preset", "Kdenlive has no usable render preset",
                                 "Check Kdenlive's Render dialog: its presets need ffmpeg's codecs.")
        return p, None
    for p in items:
        if p.get("name") == name:
            if p.get("error"):
                return None, Problem("preset_unusable", "preset", f"preset {name!r} cannot be used here: "
                                     f"{p['error']}", "Pick another preset from get_render_presets.")
            return p, None
    close = [p["name"] for p in items if name.lower() in str(p.get("name", "")).lower()][:5]
    return None, Problem("unknown_preset", "preset", f"Kdenlive has no preset {name!r}",
                         f"Use a name from get_render_presets{', such as ' + repr(close[0]) if close else ''}.")


def start_render(client: Any, path: str, preset: str = "", in_point: int | None = None, out_point: int | None = None,
                 overwrite: bool = False, params: dict | None = None, wait: bool = True,
                 timeout: float = DEFAULT_WAIT) -> RenderResult:
    """Put a render job in Kdenlive's queue; with ``wait``, return when it ends (or the timeout passes)."""
    gap = _missing(client, "render", "get_render_presets", "get_render_jobs")
    if gap:
        return RenderResult(problems=[gap])
    out = Path(path)
    problems = []
    if not out.is_absolute():
        problems.append(Problem("relative_path", "path", f"{path!r} is not an absolute path",
                                "Give the full path, such as 'F:/renders/film.mp4'."))
    elif not out.parent.is_dir():
        problems.append(Problem("no_folder", "path", f"the folder {out.parent.as_posix()} does not exist",
                                "Make the folder first, or render into an existing one."))
    elif out.exists() and not overwrite:
        problems.append(Problem("file_exists", "path", f"{out.as_posix()} exists",
                                "Pass overwrite=true to replace it, or choose a new file name."))
    if in_point is not None and out_point is not None and out_point <= in_point:
        problems.append(Problem("bad_range", "out_point", f"out_point {out_point} is not after in_point {in_point}",
                                "Set out_point to the first frame NOT rendered, after in_point."))
    chosen, problem = pick_preset(presets(client), preset)
    if problem:
        problems.append(problem)
    if problems:
        return RenderResult(output=out.as_posix(), preset=preset, problems=problems)
    ext = str(chosen.get("extension", "")).lower().lstrip(".")
    warning = ""
    if ext and out.suffix.lower().lstrip(".") != ext:
        warning = f"the file name ends in {out.suffix or '(nothing)'}, preset {chosen['name']!r} writes .{ext}"
    try:
        got = client.render(chosen["name"], out.as_posix(), in_point, out_point, overwrite, params or None)
    except Exception as exc:  # noqa: BLE001 - RenderError carries Kdenlive's reason
        return RenderResult(output=out.as_posix(), preset=chosen["name"], problems=[
            Problem("render_refused", "render", f"Kdenlive refused the render: {exc}",
                    "Fix what Kdenlive names (path, preset, range, an empty timeline), then render again.")])
    result = RenderResult(output=str(got.get("output") or out.as_posix()), preset=chosen["name"],
                          warning="; ".join(w for w in (str(got.get("warning") or ""), warning) if w))
    if wait:
        result.job, problem = wait_job(client, result.output, timeout)
        if problem:
            result.problems.append(problem)
    else:
        result.job = find_job(client, result.output)
    return result


def find_job(client: Any, path: str) -> dict | None:
    finder = getattr(client, "find_render_job", None)
    if callable(finder):
        return finder(path)
    want = Path(path).resolve()
    jobs = [j for j in client.get_render_jobs() or [] if Path(str(j.get("path", ""))).resolve() == want]
    return jobs[-1] if jobs else None


def wait_job(client: Any, path: str, timeout: float = DEFAULT_WAIT) -> tuple[dict | None, Problem | None]:
    """Wait for the job writing ``path``; the job, and a problem when it did not finish."""
    try:
        job = client.wait_for_render(path, timeout=timeout)
    except TimeoutError as exc:
        return find_job(client, path), Problem("render_timeout", "render", f"{exc}",
                                               "Wait longer (preflight with render_path waits again), or "
                                               "abort it with abort_render_job.")
    except Exception as exc:  # noqa: BLE001 - RenderError: no job writes the path
        return None, Problem("no_render_job", "render", str(exc), "Start the render with the render tool first.")
    return job, job_problem(job, path)


def job_problem(job: dict | None, path: str) -> Problem | None:
    if not job or job.get("state") == "finished":
        return None
    state = job.get("state")
    reason = job.get("error") or job.get("message") or "no reason given"
    if state == "aborted":
        return Problem("render_aborted", "render", f"the render of {path} was aborted",
                       "Render again (overwrite=true if a part of the file was written).")
    if state == "error":
        return Problem("render_failed", "render", f"Kdenlive's render of {path} failed: {reason}",
                       "Read Kdenlive's reason, fix it (often a codec or a missing file), and render again.")
    return Problem("render_not_done", "render", f"the render of {path} is still {state} "
                   f"({job.get('progress', 0)}%)", "Wait for it (preflight with render_path waits) and check again.")


def jobs_text(jobs: list[dict]) -> str:
    if not jobs:
        return "No render jobs."
    lines = ["| path | state | progress | seconds | reason |", "|---|---|---|---|---|"]
    for j in jobs:
        state = j.get("state", j.get("status", "?"))
        reason = j.get("error") or (j.get("message") if state in ("error", "aborted") else "") or ""
        seconds = j.get("seconds")
        lines.append(f"| {j.get('path', '?')} | {state} | {j.get('progress', 0)}% | "
                     f"{'' if seconds in (None, '') else f'{float(seconds):.1f}'} | {reason} |")
    return "\n".join(lines)


def await_for_check(client: Any, path: str, timeout: float = DEFAULT_WAIT) -> list[Problem]:
    """For preflight: when Kdenlive has a job writing ``path``, wait until it ends; a failed, aborted or
    unfinished job is a problem (the file is then not checked). No job, or no client: nothing to wait for."""
    if client is None or not callable(getattr(client, "get_render_jobs", None)):
        return []
    try:
        job = find_job(client, path)
    except Exception:  # noqa: BLE001 - Kdenlive not answering: check the file as it is
        return []
    if job is None:
        return []
    if job.get("state") not in ENDED:
        if not callable(getattr(client, "wait_for_render", None)):
            problem = job_problem(job, path)
            return [problem] if problem else []
        job, problem = wait_job(client, path, timeout)
        if problem:
            return [problem]
    problem = job_problem(job, path)
    return [problem] if problem else []


__all__ = ["DEFAULT_WAIT", "RenderResult", "await_for_check", "default_preset", "find_job", "jobs_text",
           "pick_preset", "presets", "presets_text", "start_render", "wait_job"]
