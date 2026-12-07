"""(b, c) Sidecar record linking a clip to the file and tool it came from, so it can be replaced in place.

Phase 1 keeps the link in a JSON file next to the project (external_media.json).
Kdenlive clip metadata can replace it after the build exists.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class ExternalMediaRecord:
    clip_id: str            # bin clip id (string, as D-Bus returns it)
    scene: str              # absolute path to the scene source
    renderer: str           # "blender" | "comfyui" | "other"
    start: int              # frame range at render time
    end: int
    fmt: str
    output: str             # rendered file or PNG pattern currently in the bin


class ExternalMediaRegistry:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _load(self) -> dict:
        if not self.path.exists():
            return {}
        return json.loads(self.path.read_text(encoding="utf-8"))

    def put(self, rec: ExternalMediaRecord) -> None:
        data = self._load()
        data[rec.clip_id] = asdict(rec)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)

    def get(self, clip_id: str) -> ExternalMediaRecord:
        data = self._load()
        if clip_id not in data:
            raise KeyError(f"clip {clip_id} is not a registered external media clip")
        return ExternalMediaRecord(**data[clip_id])

    def all(self) -> list[ExternalMediaRecord]:
        return [ExternalMediaRecord(**v) for v in self._load().values()]
