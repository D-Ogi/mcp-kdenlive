"""Live gate: run every live script against the running Kdenlive and print one table.

    python scripts/live_all.py [--work F:/kdenlive-work/tmp/live_all] [--out F:/kdenlive-work/logs/live_all.txt]
                               [--only live_smoke,live_batch] [--skip live_compare_render] [--discard]

Before each script it starts a new project and saves it as ``<work>/<script>/scratch.kdenlive``, so
every script gets an empty, saved scratch project. The first new project never drops unsaved changes:
when the open project has them, the run stops (save or close it, or pass --discard). It makes the
media the scripts need (a video with sound, a tone) with ffmpeg in ``<work>/media``.

Each script runs in its own Python process with a time limit (``--timeout``, the render comparison
gets three times as much). Its whole output goes to ``<work>/<script>.log``. The table has one row per
script: result, exit code, passed and failed steps (PASS/FAIL lines, OK/FAIL table rows, met/MISSED
goals), seconds, and the first failed lines. The table is printed and written to ``--out``.
Exit code 0 only when every script exits with 0.

Steps name the LIVE_TEST.md rows they check, as ``(row 25)`` or ``(rows 26, 44)``. The run writes
``docs/agent-guide/live-results.md`` (``--results``): one line per row with its result (PASS when every
step of the row passed), the date and the script. Rows the run did not reach keep their earlier line.
The last line printed is "rows covered N of M, passed P" (M: the rows of LIVE_TEST.md).

``measure_transport.py`` is not run: it measures and has no pass or fail.
CHANGES THE OPEN PROJECT: it closes it (unchanged) and works in new scratch projects.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = Path(__file__).resolve().parent
API = Path(os.environ.get("KDENLIVE_API_DIR", ROOT.parent / "kdenlive-api"))


@dataclass
class Script:
    """One live script: its name (file without .py), the arguments, and its time-limit factor."""

    name: str
    args: list[str]
    slow: float = 1.0


@dataclass
class Row:
    name: str
    code: int | None  # None: stopped at the time limit, or not started
    passed: int
    failed: int
    seconds: float
    failures: list[str] = field(default_factory=list)
    note: str = ""
    rows: dict[int, bool] = field(default_factory=dict)  # LIVE_TEST.md row -> every step of it passed

    @property
    def ok(self) -> bool:
        return self.code == 0


_STEP = re.compile(r"^(PASS|FAIL)\b")
_VERDICTS = {"OK": "PASS", "met": "PASS", "FAIL": "FAIL", "MISSED": "FAIL"}  # a table cell


def count(output: str) -> tuple[int, int, list[str]]:
    """Passed and failed steps in a script's output, and the failed lines.

    Counts ``PASS``/``FAIL`` lines (the smoke scripts' closing "N of M step(s) passed" line is a summary,
    not a step) and table rows with a cell ``OK``/``FAIL`` (undo audit) or ``met``/``MISSED`` (timing); the first
    cell is a name, never a verdict."""
    passed, failed, failures = 0, 0, []
    for line in output.splitlines():
        line = line.rstrip()
        m = _STEP.match(line)
        if m and "step(s) passed" not in line:
            word = m.group(1)
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            verdict = next((c for c in cells[1:] if c in _VERDICTS), None)
            if verdict is None:
                continue
            word = _VERDICTS[verdict]
        else:
            continue
        if word == "PASS":
            passed += 1
        else:
            failed += 1
            failures.append(line)
    return passed, failed, failures


_ROWS = re.compile(r"\(rows? ([0-9][0-9 ,\-to and]*)\)")


def rows_of(line: str) -> list[int]:
    """The LIVE_TEST.md rows a step line names: ``(row 25)``, ``(rows 26, 44)``, ``(rows 36 to 40)``."""
    out: list[int] = []
    for m in _ROWS.finditer(line):
        text = m.group(1).replace(" to ", "-").replace(" and ", ",")
        for part in text.split(","):
            part = part.strip()
            if "-" in part:
                a, b = (int(x) for x in part.split("-", 1))
                out += range(a, b + 1)
            elif part.isdigit():
                out.append(int(part))
    return out


def row_results(output: str) -> dict[int, bool]:
    """Each row a step line names, and whether every one of its steps passed (steps as ``count`` reads them)."""
    _, _, failures = count(output)
    failed = set(failures)
    rows: dict[int, bool] = {}
    for line in output.splitlines():
        line = line.rstrip()
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            if not any(c in _VERDICTS for c in cells[1:]):
                continue  # a table row that is no step
        elif not _STEP.match(line):
            continue
        for row in rows_of(line):
            rows[row] = rows.get(row, True) and line not in failed
    return rows


def live_test_rows(path: Path | None = None) -> list[int]:
    """The row numbers of LIVE_TEST.md."""
    text = (path or ROOT / "docs" / "agent-guide" / "LIVE_TEST.md").read_text(encoding="utf-8")
    return sorted({int(m) for m in re.findall(r"^\| (\d+) \|", text, re.M)})


RESULTS_HEAD = """# Live results

Written by `scripts/live_all.py` after each live gate run: do not edit by hand. One line per row of
`LIVE_TEST.md` that a live script checks: PASS when every step of the row passed. A row the last run
did not reach keeps the line of the run that did.

| Row | Result | Date | Script |
|---|---|---|---|
"""


def read_results(path: Path) -> dict[int, tuple[str, str, str]]:
    if not path.is_file():
        return {}
    out = {}
    for m in re.finditer(r"^\| (\d+) \| (\w+) \| ([^|]*) \| ([^|]*) \|$", path.read_text(encoding="utf-8"), re.M):
        out[int(m.group(1))] = (m.group(2), m.group(3).strip(), m.group(4).strip())
    return out


def write_results(path: Path, rows: list[Row], when: str, known: list[int]) -> str:
    """Merge this run's rows into ``path``; return the "rows covered N of M, passed P" line.

    A row that several scripts of this run check passes only when it passes in every one of them;
    the Script cell names them all (E23 a)."""
    table_ = read_results(path)
    seen: dict[int, tuple[bool, list[str]]] = {}
    for r in rows:
        for row, ok in r.rows.items():
            was_ok, names = seen.get(row, (True, []))
            seen[row] = (was_ok and ok, names + ([r.name] if r.name not in names else []))
    for row, (ok, names) in seen.items():
        table_[row] = ("PASS" if ok else "FAIL", when, ", ".join(names))
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [f"| {n} | {v[0]} | {v[1]} | {v[2]} |" for n, v in sorted(table_.items())]
    path.write_text(RESULTS_HEAD + "\n".join(lines) + "\n", encoding="utf-8")
    covered = [n for n in known if n in table_]
    passed = [n for n in covered if table_[n][0] == "PASS"]
    return f"rows covered {len(covered)} of {len(known)}, passed {len(passed)}"


def environment() -> dict[str, str]:
    """The scripts import mcp_kdenlive and kdenlive_api: both go on PYTHONPATH."""
    paths = [str(ROOT)] + ([str(API)] if API.is_dir() else [])
    old = os.environ.get("PYTHONPATH")
    return dict(os.environ, PYTHONPATH=os.pathsep.join(paths + ([old] if old else [])), PYTHONIOENCODING="utf-8")


def run_script(script: Script, timeout: float, log: Path, python: str = sys.executable,
               folder: Path | None = None) -> Row:
    """Run one script; its output goes to ``log``. A script over its time limit is stopped (code None)."""
    limit = timeout * script.slow
    t0 = time.perf_counter()
    try:
        proc = subprocess.run([python, str((folder or SCRIPTS) / f"{script.name}.py"), *script.args], cwd=str(ROOT),
                              env=environment(), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=limit, stdin=subprocess.DEVNULL)
        code, output = proc.returncode, (proc.stdout or "") + (proc.stderr or "")
        note = "" if code == 0 or output.strip() else "no output"
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        err = exc.stderr or ""
        output = (out.decode("utf-8", "replace") if isinstance(out, bytes) else out) + \
                 (err.decode("utf-8", "replace") if isinstance(err, bytes) else err)
        code, note = None, f"stopped after {limit:g} s (a modal dialog in Kdenlive is the usual cause)"
    seconds = time.perf_counter() - t0
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(output, encoding="utf-8")
    passed, failed, failures = count(output)
    if code not in (0, None) and not failures:
        tail = [line for line in output.strip().splitlines() if line.strip()][-1:]
        failures = tail or ["(no output)"]
    return Row(script.name, code, passed, failed, seconds, failures, note, row_results(output))


def table(rows: list[Row]) -> str:
    def cell(text: str) -> str:
        return text.replace("|", "/").replace("\n", " ")
    lines = ["| script | result | exit code | passed | failed | seconds | first failures |",
             "|---|---|---|---|---|---|---|"]
    for r in rows:
        detail = "; ".join(cell(f)[:140] for f in r.failures[:3])
        if r.note:
            detail = (cell(r.note) + ("; " + detail if detail else ""))
        lines.append(f"| {r.name} | {'pass' if r.ok else 'FAIL'} | {'-' if r.code is None else r.code} | "
                     f"{r.passed} | {r.failed} | {r.seconds:.1f} | {detail} |")
    failed = [r.name for r in rows if not r.ok]
    lines.append("")
    lines.append(f"{len(rows) - len(failed)} of {len(rows)} script(s) passed" +
                 (f"; failed: {', '.join(failed)}" if failed else ""))
    return "\n".join(lines)


class ProjectRefused(RuntimeError):
    """The open project has unsaved changes and --discard was not given."""


def fresh_project(client, path: Path, discard: bool) -> str:
    """Start a new, empty project and save it as ``path``. ``discard`` drops unsaved changes of the open
    project; without it a project with unsaved changes stops the run (ProjectRefused)."""
    try:
        client.new_project(discard=discard)
    except Exception as exc:  # kdenlive_api.dbus_client.ProjectRefused, or a client without the call
        if "unsaved" in str(exc).lower():
            raise ProjectRefused(f"the open project has unsaved changes ({exc}); save or close it, or pass "
                                 "--discard") from exc
        raise
    path.parent.mkdir(parents=True, exist_ok=True)
    if not client.save_project_as(path.as_posix()):
        raise RuntimeError(f"could not save the scratch project as {path}")
    return path.as_posix()


def title_xml(size: tuple[int, int]) -> str:
    """The title live_undo_audit reads next to the video (text "Smoke test", as live_smoke writes it)."""
    w, h = size
    return (f'<kdenlivetitle width="{w}" height="{h}" LC_NUMERIC="C" duration="125" out="124">'
            f'<item type="QGraphicsTextItem" z-index="0"><position x="{w // 2 - 300}" y="{h // 2 - 60}">'
            f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
            f'<content font="Arial" font-pixel-size="96" font-weight="700" font-color="255,255,255,255" '
            f'alignment="4">Smoke test</content></item>'
            f'<startviewport rect="0,0,{w},{h}"/><endviewport rect="0,0,{w},{h}"/>'
            f'<background color="0,0,0,0"/></kdenlivetitle>\n')


def side_media(folder: Path, video: str, size: tuple[int, int]) -> None:
    """What live_undo_audit reads next to the video: ``title.kdenlivetitle`` and ``shot2.mp4`` (relink)."""
    import shutil
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "title.kdenlivetitle").write_text(title_xml(size), encoding="utf-8")
    shot2 = folder / "shot2.mp4"
    if not shot2.exists():
        shutil.copyfile(video, shot2)


def make_media(work: Path, fps: float, size: tuple[int, int]) -> dict[str, str]:
    """A 10 s video with sound and a 10 s tone, made with ffmpeg once (kept for later runs), and the
    title and second shot live_undo_audit reads next to the video."""
    sys.path[:0] = [str(SCRIPTS), str(ROOT)] + ([str(API)] if API.is_dir() else [])
    from live_smoke_av import make_av
    video = make_av(work, fps, size)
    side_media(Path(video).parent, video, size)
    tone = work / "tone.wav"
    if not tone.exists():
        import shutil
        ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=330:duration=10",
                        "-ar", "48000", str(tone)], check=True, stdin=subprocess.DEVNULL)
    return {"video": video, "audio": tone.as_posix()}


def scripts(work: Path, media: dict[str, str]) -> list[Script]:
    """Every live script with its arguments, in the order they run."""
    return [
        Script("live_smoke", ["--work", (work / "live_smoke").as_posix()]),
        Script("live_smoke_av", ["--work", (work / "live_smoke_av").as_posix()]),
        Script("live_smoke_fx", ["--work", (work / "live_smoke_fx").as_posix()]),
        Script("live_batch", [media["video"]]),
        Script("live_undo_steps", [media["video"]]),
        Script("live_undo_audit", [media["video"], media["audio"]]),
        Script("live_effects", ["--work", (work / "live_effects").as_posix()]),
        Script("live_mixes", ["--work", (work / "live_mixes").as_posix()]),
        Script("live_titles", ["--work", (work / "live_titles").as_posix()]),
        Script("live_speed", ["--work", (work / "live_speed").as_posix()], slow=2.0),
        Script("live_compare_render", ["--work", (work / "live_compare_render").as_posix()], slow=3.0),
        Script("live_timing", ["--work", (work / "live_timing").as_posix(), "--transport", "auto"]),
        Script("live_ui_parity", [media["video"], media["audio"]]),
        Script("live_keys", ["--work", (work / "live_keys").as_posix()]),
        Script("live_coverage", ["--work", (work / "live_coverage").as_posix()], slow=3.0),
    ]


def main(argv: list[str] | None = None, client=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default=os.environ.get("LIVE_ALL_DIR", "F:/kdenlive-work/tmp/live_all"))
    parser.add_argument("--out", default="F:/kdenlive-work/logs/live_all.txt", help="where the table is written")
    parser.add_argument("--only", default="", help="comma-separated script names to run (default: all)")
    parser.add_argument("--skip", default="", help="comma-separated script names to leave out")
    parser.add_argument("--timeout", type=float, default=900.0, help="seconds per script (render comparison x3)")
    parser.add_argument("--results", default=str(ROOT / "docs" / "agent-guide" / "live-results.md"),
                        help="the row results file (merged: rows this run did not reach keep their line)")
    parser.add_argument("--discard", action="store_true",
                        help="drop unsaved changes of the project open now (default: stop instead)")
    args = parser.parse_args(argv)
    if os.environ.get("LIVE_FAKE"):  # E23 b: the scripts would run against the fake and be written as live
        print("live_all: LIVE_FAKE is set, so the scripts would run against the fake client; unset it for the "
              "live gate (its results are written as live results)", file=sys.stderr)
        return 2
    work = Path(args.work)
    if client is None:
        sys.path[:0] = [str(ROOT)] + ([str(API)] if API.is_dir() else [])
        from kdenlive_api.dbus_client import KdenliveDBus
        client = KdenliveDBus()
    try:
        fresh_project(client, work / "start" / "scratch.kdenlive", args.discard)
    except ProjectRefused as exc:
        print(f"live_all: {exc}", file=sys.stderr)
        return 2
    fps = float(client.get_project_fps() or 25)
    size = (int(client.get_project_resolution_width()), int(client.get_project_resolution_height()))
    media = make_media(work / "media", fps, size)
    only = {n for n in args.only.split(",") if n}
    skip = {n for n in args.skip.split(",") if n}
    chosen = [s for s in scripts(work, media) if (not only or s.name in only) and s.name not in skip]
    unknown = (only | skip) - {s.name for s in scripts(work, media)}
    if unknown:
        print(f"live_all: unknown script name(s): {', '.join(sorted(unknown))}", file=sys.stderr)
        return 2
    rows = []
    for s in chosen:
        print(f"live_all: {s.name} ...", flush=True)
        try:
            fresh_project(client, work / s.name / "scratch.kdenlive", True)  # our own scratch: no question
        except Exception as exc:  # noqa: BLE001 - one row, then the next script
            rows.append(Row(s.name, None, 0, 0, 0.0, [], f"no scratch project: {exc}"))
            continue
        rows.append(run_script(s, args.timeout, work / f"{s.name}.log"))
    text = table(rows)
    when = time.strftime("%Y-%m-%d %H:%M")
    coverage = write_results(Path(args.results), rows, when, live_test_rows())
    text += "\n" + coverage
    print("\n" + text)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(f"live_all {when}\n\n{text}\n", encoding="utf-8")
    return 0 if all(r.ok for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
