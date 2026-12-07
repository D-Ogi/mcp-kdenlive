"""Element 23, word-by-word captions with a highlight: ``captions.group_words`` from word timings,
``captions_to_ass(..., highlight=colour)``; the file is imported as subtitles (the preview takes it
with ``subtitles=``). The live apply places the picture only: subtitles are not part of a spec."""
from __future__ import annotations

from pathlib import Path

from media import FPS, SIZE, tracks

from mcp_kdenlive.captions import captions_to_ass, check_captions, group_words, word_highlights

ROW = 23
WORDS = [{"word": w, "start": 0.3 + 0.45 * i, "end": 0.3 + 0.45 * i + 0.4}
         for i, w in enumerate("the road was empty and the lights were on".split())]


def example(out: Path) -> dict:
    groups = group_words(WORDS)
    path = out / "captions.ass"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(captions_to_ass(groups, SIZE, "Arial", 64, highlight="#ffcc00"), encoding="utf-8")
    return {"subtitles": [path.as_posix()], "groups": groups,
            "spec": {"frame_size": list(SIZE), "tracks": tracks("V1"), "clips": [
                {"id": "bg", "source": "color:#202830", "track": "V1", "start": 0, "duration": "5s"}]}}


def check(out: Path, ex: dict) -> list[str]:
    problems = check_captions(ex["groups"], FPS, SIZE, "Arial", 64)
    lit = sum(len(words) for words in word_highlights(ex["groups"], FPS))  # one list per caption
    return ([f"{p.code}: {p.message}" for p in problems]
            + ([] if lit == len(WORDS) else [f"{lit} highlighted words of {len(WORDS)}"]))
