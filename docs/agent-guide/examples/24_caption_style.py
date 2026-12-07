"""Element 24, caption styles: the ASS file takes a font, a size, a margin and a highlight colour."""
from __future__ import annotations

from pathlib import Path

from media import SIZE, tracks

from mcp_kdenlive.captions import captions_to_ass, group_words

ROW = 24
PART = "no library of named caption styles"


def example(out: Path) -> dict:
    words = [{"word": w, "start": 0.2 + 0.5 * i, "end": 0.6 + 0.5 * i} for i, w in enumerate("bold and low".split())]
    path = out / "styled.ass"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(captions_to_ass(group_words(words), SIZE, "Georgia", 80, margin_v=120, highlight="#7fdbff"),
                    encoding="utf-8")
    return {"subtitles": [path.as_posix()], "spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
        {"id": "bg", "source": "color:#1a1a1a", "track": "V1", "start": 0, "duration": "2.5s"}]}}
