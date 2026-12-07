"""Renderer interface. A renderer turns a scene into frames with alpha."""

from __future__ import annotations

import os
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

# Heavy output and temp files stay off C: and O: (both are tight). Override with EXTERNAL_MEDIA_WORKDIR.
DEFAULT_WORKDIR = r"F:\kdenlive-work\external-media"


def workdir() -> Path:
    p = Path(os.environ.get("EXTERNAL_MEDIA_WORKDIR", DEFAULT_WORKDIR))
    p.mkdir(parents=True, exist_ok=True)
    return p


@dataclass(frozen=True)
class RenderRequest:
    scene: Path                 # scene source (.blend, ...)
    out_dir: Path               # where the output goes
    start: int                  # first frame, in project frames (inclusive)
    end: int                    # last frame (exclusive)
    fps: float                  # project fps
    width: int
    height: int
    fmt: str = "png_sequence"   # "png_sequence" | "prores4444"

    @property
    def frame_count(self) -> int:
        return self.end - self.start

    def validate(self) -> None:
        if self.end <= self.start:
            raise ValueError(f"empty range: start={self.start} end={self.end}")
        if self.fps <= 0 or self.width <= 0 or self.height <= 0:
            raise ValueError("fps, width and height must be positive")
        if self.fmt not in ("png_sequence", "prores4444"):
            raise ValueError(f"unknown format: {self.fmt}")


@dataclass
class RenderResult:
    path: Path                  # the .mov, or the printf pattern of the PNG sequence
    frames: int
    fmt: str
    extra: dict = field(default_factory=dict)


class ExternalMediaGenerator(ABC):
    name: str = "base"

    @abstractmethod
    def render(self, req: RenderRequest) -> RenderResult:
        """Produce req.frame_count frames (frame i = time (req.start + i) / req.fps). Not used yet: this module only describes how the tool is called."""
