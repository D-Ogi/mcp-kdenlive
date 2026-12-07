"""The element coverage examples on Kdenlive (docs/agent-guide/examples, item E16).

Run it with an EMPTY, SAVED 25 fps project open in the patched Kdenlive:

    python scripts/live_coverage.py --work F:/kdenlive-work/tmp/live_coverage

Each example is proved offline (validate, MemoryBackend apply twice, melt frames, the row's check)
and live (apply to the open project, a new session reads the clips back, a second apply from that
session finds no changes). One PASS or FAIL line per element, labelled ``(element N)``: these are
the 54 elements, not LIVE_TEST rows. The run writes docs/agent-guide/coverage.md; with
``LIVE_FAKE`` set it runs on the fake client and writes the table under ``--work`` instead.
``--offline`` proves the examples offline only (live cells keep what the file had).
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts"), str(ROOT / "docs" / "agent-guide" / "tools")]
API = Path(os.environ.get("KDENLIVE_API_DIR", ROOT.parent / "kdenlive-api"))
if API.is_dir():
    sys.path.insert(1, str(API))

import element_coverage as cov  # noqa: E402  (docs/agent-guide/tools/element_coverage.py)

FPS = 25


def step(n: int, result: cov.Result, where: str) -> None:
    print(f"{'PASS' if result.verdict == 'PASS' else 'FAIL'}  {where} (element {n}): {result.detail}", flush=True)


def _has_audio(path: str) -> bool:
    """The example media with sound: WAV files and the footage made by ``footage_with_sound``."""
    p = str(path).lower()
    return p.endswith(".wav") or Path(p).name.startswith("talk")


def main(argv: list[str] | None = None, client=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default="F:/kdenlive-work/tmp/live_coverage")
    parser.add_argument("--only", default="", help="comma-separated element numbers (default: every example)")
    parser.add_argument("--offline", action="store_true", help="prove the examples offline only")
    parser.add_argument("--out", default="", help="the coverage table (default: docs/agent-guide/coverage.md; "
                                                   "under LIVE_FAKE: <work>/coverage.md)")
    args = parser.parse_args(argv)
    work = Path(args.work)
    fake = bool(os.environ.get("LIVE_FAKE"))
    out = Path(args.out) if args.out else (work / "coverage.md" if fake else cov.COVERAGE)
    if fake and out.resolve() == cov.COVERAGE.resolve():
        print("live_coverage: LIVE_FAKE is set; the fake's results are not written to docs/agent-guide/coverage.md",
              file=sys.stderr)
        return 2
    only = {int(n) for n in args.only.split(",") if n}
    files = {n: f for n, f in cov.example_files().items() if not only or n in only}
    if not args.offline and client is None:
        from live_smoke import connect, info
        client, _backend, fps, _size, project = connect(work, "coverage")
        info(f"project {project}, {fps:g} fps")
        if abs(fps - FPS) > 1e-6:
            print(f"FAIL  project (element 0): the examples are written for {FPS} fps, the project is {fps:g}")
            return 1
    offline, live = {}, {}
    for n, f in files.items():
        module = cov.load(f)
        offline[n] = cov.offline(module, work / "offline" / f.stem)
        step(n, offline[n], f"offline {f.name}")
        if args.offline:
            continue
        if getattr(module, "LIVE_ROW", None):
            # live_all writes live-results.md after every script has run, so this run cannot read the
            # row's result of the same gate: the cell points to the row instead of copying an older result
            live[n] = cov.Result(f"row {module.LIVE_ROW}", "the result is that row's line of live-results.md")
            print(f"INFO  element {n}: the live result is LIVE_TEST row {module.LIVE_ROW}", flush=True)
            continue
        live[n] = cov.live(module, work / "live" / f.stem, client, has_audio=_has_audio)
        step(n, live[n], f"live {f.name}")
    if not args.offline and client is not None:
        cov.clear(client)
    summary = cov.write_coverage(out, offline, live, time.strftime("%Y-%m-%d"))
    print(f"INFO  {out}: {summary}", flush=True)
    failed = [n for n, r in [*offline.items(), *live.items()] if r.verdict == "FAIL"]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
