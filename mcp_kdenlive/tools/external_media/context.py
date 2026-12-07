"""(a) Timeline context -> JSON. The source is a duck-typed provider so tests need no Kdenlive."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Protocol


class ContextProvider(Protocol):
    def project_profile(self) -> dict: ...          # {"fps": float, "width": int, "height": int}
    def markers(self) -> list[dict]: ...            # [{"frame": int, "comment": str, "color": str}]
    def cuts(self) -> list[int]: ...                # cut frames on the main video track
    def subtitles(self) -> list[dict]: ...          # [{"start": int, "end": int, "text": str}]
    def reference_frame(self, frame: int, out_path: Path) -> Path | None: ...


def export_timeline_context(provider: ContextProvider, at_frame: int, out_dir: Path, ref_span: int = 0) -> dict:
    """Collect context for a graphic that will stand at `at_frame` (and `ref_span` frames after it).

    Reference frames are written under out_dir/ref; frames the provider cannot render are listed as null.
    """
    out_dir = Path(out_dir)
    ref_dir = out_dir / "ref"
    ref_dir.mkdir(parents=True, exist_ok=True)
    profile = provider.project_profile()
    frames = sorted({at_frame, at_frame + max(ref_span, 0)})
    refs = {}
    for f in frames:
        p = provider.reference_frame(f, ref_dir / f"ref_{f:07d}.jpg")
        refs[str(f)] = str(p) if p else None
    ctx = {
        "version": 1,
        "profile": profile,
        "at_frame": at_frame,
        "markers": sorted(provider.markers(), key=lambda m: m["frame"]),
        "cuts": sorted(provider.cuts()),
        "subtitles": sorted(provider.subtitles(), key=lambda s: s["start"]),
        "reference_frames": refs,
    }
    (out_dir / "timeline_context.json").write_text(json.dumps(ctx, indent=2, ensure_ascii=False), encoding="utf-8")
    return ctx
