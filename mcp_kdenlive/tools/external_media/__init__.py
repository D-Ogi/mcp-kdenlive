"""External media (Blender, ComfyUI) on the Kdenlive timeline, with recorded origin.

This module does not render. Media made elsewhere enters as ordinary files, the origin is
recorded, and the clip is replaced in place when the source changes.
  context   - timeline context -> JSON
  registry  - sidecar record: clip -> source file / scene and tool
  shotlist  - shotlist.md <-> markers diff
  verify    - ffprobe checks: frame count, fps, alpha
  renderers - ExternalMediaGenerator interface; Blender builds its command only

Rule for the whole module: everything runs locally with our own code. No account, no network,
no usage data sent anywhere.
"""
from .renderers.base import ExternalMediaGenerator, RenderRequest, RenderResult  # noqa: F401
