"""Live check: the preview (melt from the spec) against Kdenlive's own render, for a dissolve and a wipe.

    python scripts/live_compare_render.py [--work F:/kdenlive-work/tmp/live_compare]

Two solid-colour sources (red, blue), A then B with a 20-frame mix: first a dissolve, then a
linear_x wipe with softness 0.2. Each spec is applied to the open project (run it on a scratch
project), Kdenlive renders the whole timeline to MP4 through its own queue (the render call of
fork F2, no melt fallback), and compare_with_render gives the mean
absolute difference per frame (0..255) around the mix. Prints the luma mix parameters from the
saved project (alpha_over, fix_background_alpha) when the render and the preview disagree.
CHANGES AND SAVES THE OPEN PROJECT.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_smoke as base  # noqa: E402,F401  (sets sys.path for mcp_kdenlive and kdenlive_api)
from live_smoke_av import tracks  # noqa: E402

from mcp_kdenlive.edit import apply_edit  # noqa: E402
from mcp_kdenlive.edit.kdenlive_backend import KdenliveBackend  # noqa: E402
from mcp_kdenlive.preview import compare_with_render  # noqa: E402

LIMIT = 6.0  # mean difference per frame above this counts as a mismatch (H.264 noise is ~1-3)


def solid(work: Path, name: str, color: str, fps: float, size: tuple[int, int]) -> str:
    out = work / f"{name}.mp4"
    if not out.exists():
        ffmpeg = shutil.which("ffmpeg") or "C:/Apps/ffmpeg-2022-10-30/bin/ffmpeg.exe"
        subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"color=c={color}:s={size[0]}x{size[1]}:r={fps}:d=8", "-pix_fmt", "yuv420p",
                        str(out)], check=True)
    return out.as_posix()


def render(client, out: Path, timeout: float = 300) -> str:
    """Render the saved project through Kdenlive's queue (``checks.kdenlive_render``); returns "kdenlive",
    or "" with the reason printed."""
    from mcp_kdenlive.checks.kdenlive_render import start_render
    got = start_render(client, out.as_posix(), overwrite=True, timeout=timeout)
    if not got.ok:
        print("render: " + "; ".join(f"{p.code}: {p.message}" for p in got.problems))
        return ""
    return "kdenlive" if out.exists() else ""


def luma_params(project: str) -> list[dict]:
    keys = ("mlt_service", "resource", "softness", "invert", "alpha_over", "fix_background_alpha", "reverse")
    out = []
    for tr in ET.parse(project).iter("transition"):
        p = {x.get("name"): x.text for x in tr.iter("property")}
        if p.get("mlt_service") == "luma":
            out.append({k: p.get(k) for k in keys})
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--work", default="F:/kdenlive-work/tmp/live_compare")
    args = parser.parse_args()
    from kdenlive_api.dbus_client import KdenliveDBus

    client = KdenliveDBus()
    fps = float(client.get_project_fps())
    size = (1920, 1080)
    work = Path(args.work)
    work.mkdir(parents=True, exist_ok=True)
    red, blue = solid(work, "red", "red", fps, size), solid(work, "blue", "blue", fps, size)
    results = []
    for name, mix in (("dissolve (row 51)", {"duration": 20, "type": "dissolve"}),
                      ("wipe linear_x (rows 48, 51)", {"duration": 20, "type": "linear_x", "softness": 0.2})):
        a = {"id": "a", "source": red, "track": "V1", "start": 0, "duration": 100, "in": 0}
        b = {"id": "b", "source": blue, "track": "V1", "start": "after:a", "duration": 100, "in": 50, "mix": mix}
        spec = {"tracks": tracks("V1"), "clips": [a, b]}
        r = apply_edit(KdenliveBackend(client), spec, fps)
        if not r.ok:
            results.append((name, False, f"apply failed: {r.summary} {[str(p) for p in r.problems][:2]}"))
            continue
        client.save_project()
        out = work / f"kdenlive_{name.split()[0]}.mp4"
        how = render(client, out)
        if not how:
            results.append((name, False, "render failed or timed out"))
            client.undo(1)
            continue
        frames = [85, 89, 90, 92, 95, 100, 105, 108, 110, 115]
        cmp = compare_with_render(spec, out, fps, frames=frames, out_dir=work / f"preview_{name.split()[0]}")
        bad = {f: d for f, d in cmp.frames.items() if d > LIMIT}
        detail = f"[{how}] mean {cmp.mean}, worst frame {cmp.worst[0]} ({cmp.worst[1]}); per frame {cmp.frames}"
        if bad and "wipe" in name:
            detail += f"; luma params in the project {luma_params(client.get_project_path())}"
        results.append((name, not bad, detail))
        client.undo(1)  # back to the empty timeline for the next spec
    for name, ok, detail in results:
        print(("PASS " if ok else "FAIL ") + name + ": " + detail)
    print(f"{sum(ok for _, ok, _ in results)} of {len(results)} passed")
    return 0 if all(ok for _, ok, _ in results) else 1


if __name__ == "__main__":
    sys.exit(main())
