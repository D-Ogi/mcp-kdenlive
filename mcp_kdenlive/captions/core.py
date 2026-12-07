"""Captions as data: word timings to caption groups, SRT/ASS files, checks, edit-spec output.

Rules implemented here (times are seconds unless a name says frames):

- Input: word timings ``[{"word", "start", "end"}]``; an SRT or WebVTT file or text
  (``parse_srt``, ``parse_vtt``, ``load_captions``); or plain lines ``[{"text", "start",
  "end"}]`` (``lines_to_captions``). Captions read from a file or from lines get word
  timings spread over the caption in proportion to each word's length (``words``), so the
  highlight mode works on them too.
- ``group_words`` reads words in order and closes a group before a word when:
  1. the pause since the previous word is at least ``min_gap``; or
  2. the group would last longer than ``max_duration``; or
  3. the text, wrapped greedily at ``max_chars`` per line, would need more than
     ``max_lines`` lines; or
  4. the previous word ends a sentence (``.``, ``!``, ``?``, ``...``); or
  5. the previous word ends with ``,``, ``;``, ``:`` or a dash and the group already holds
     at least half of ``max_chars * max_lines`` characters.
  A word longer than ``max_chars`` is never split: it takes a line of its own, and
  ``check_captions`` reports it when it is wider than title-safe.
- A caption runs from its first word's start to its last word's end.
- ``check_captions`` problems: ``reading_speed`` (more than ``max_cps``, default 17,
  characters per second; spaces count, line breaks do not), ``too_short`` (under 0.5 s),
  ``caption_overlap``, ``too_many_lines`` (more than 2), ``too_wide`` (a line wider than
  title-safe, measured with ``text.measure``), and ``font_missing`` once.
- Frames: a caption covers frames ``round(start * fps)`` to ``round(end * fps) - 1``.
- ``word_highlights``: per word, the frames in which it is the active word: from its own
  start frame (the first word from the caption's first frame) to the frame before the next
  word starts (the last word to the caption's last frame).
- ``caption_spec``: ``mode="subtitles"`` returns events for the client's ``add_subtitle``
  (start frame, end frame, text, layer) and SRT text for ``import_subtitle``;
  ``mode="titles"`` writes one ``.kdenlivetitle`` per caption and returns edit-spec clips
  with a ``content`` box. Neither path has run against Kdenlive yet (LIVE_TEST.md).
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..edit.spec import Problem

SENTENCE_END = re.compile(r"(\.|!|\?|…)[\"'”»)]*$")
CLAUSE_END = re.compile(r"[,;:–—-][\"'”»)]*$")


@dataclass
class Caption:
    """One caption: its time span, its lines and the words in it (seconds)."""

    start: float
    end: float
    lines: list[str]
    words: list[dict] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def duration(self) -> float:
        return self.end - self.start


# -- time values ------------------------------------------------------------------------------

def seconds(value: Any) -> float:
    """Seconds from a number, ``"4s"``, ``"200ms"`` or ``"HH:MM:SS,mmm"`` / ``"MM:SS.mmm"``."""
    if isinstance(value, bool):
        raise ValueError(f"{value!r} is not a time")
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if text.endswith("ms"):
        return float(text[:-2]) / 1000.0
    if text.endswith("s"):
        return float(text[:-1])
    m = re.fullmatch(r"(?:(\d+):)?(\d+):(\d+)(?:[.,](\d+))?", text)
    if m:
        h, mi, s, frac = m.groups()
        return int(h or 0) * 3600 + int(mi) * 60 + int(s) + (float("0." + frac) if frac else 0.0)
    return float(text)


def _stamp(t: float, sep: str = ",") -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


# -- grouping ---------------------------------------------------------------------------------

def wrap_words(words: list[str], max_chars: int) -> list[str]:
    """Greedy wrap at ``max_chars``; a longer word gets a line of its own and is not split."""
    lines: list[str] = []
    for w in words:
        if lines and len(lines[-1]) + 1 + len(w) <= max_chars:
            lines[-1] += " " + w
        else:
            lines.append(w)
    return lines


def _caption(words: list[dict], max_chars: int) -> Caption:
    return Caption(words[0]["start"], words[-1]["end"], wrap_words([w["word"] for w in words], max_chars),
                   [dict(w) for w in words])


def group_words(words: list[dict], max_chars: int = 32, max_lines: int = 2, max_duration: Any = "4s",
                min_gap: Any = "0.2s") -> list[Caption]:
    """Caption groups from word timings, breaking at pauses, punctuation and size limits."""
    limit, gap = seconds(max_duration), seconds(min_gap)
    clean = [{"word": str(w["word"]).strip(), "start": seconds(w["start"]), "end": seconds(w["end"])}
             for w in words if str(w.get("word", "")).strip()]
    groups: list[Caption] = []
    current: list[dict] = []
    for w in clean:
        if current:
            prev = current[-1]
            chars = len(" ".join(x["word"] for x in current))
            close = (w["start"] - prev["end"] >= gap
                     or w["end"] - current[0]["start"] > limit
                     or len(wrap_words([x["word"] for x in current + [w]], max_chars)) > max_lines
                     or SENTENCE_END.search(prev["word"])
                     or (CLAUSE_END.search(prev["word"]) and chars >= max_chars * max_lines / 2))
            if close:
                groups.append(_caption(current, max_chars))
                current = []
        current.append(w)
    if current:
        groups.append(_caption(current, max_chars))
    return groups


# -- reading files and lines ------------------------------------------------------------------

def spread_words(text: str, start: float, end: float) -> list[dict]:
    """Word timings spread over ``[start, end]`` in proportion to word length."""
    words = text.split()
    total = sum(len(w) for w in words) or 1
    out, t = [], start
    for w in words:
        d = (end - start) * len(w) / total
        out.append({"word": w, "start": round(t, 3), "end": round(t + d, 3)})
        t += d
    if out:
        out[-1]["end"] = end
    return out


def lines_to_captions(lines: list[Any]) -> list[Caption]:
    """Captions from ``[{"text", "start", "end"}]`` or ``[(start, end, text)]``; text may hold ``\\n``."""
    out = []
    for item in lines:
        if isinstance(item, dict):
            text, start, end = item["text"], seconds(item["start"]), seconds(item["end"])
        else:
            start, end, text = seconds(item[0]), seconds(item[1]), item[2]
        rows = [r.strip() for r in str(text).split("\n") if r.strip()]
        out.append(Caption(start, end, rows, spread_words(" ".join(rows), start, end)))
    return out


_CUE = re.compile(r"((?:\d+:)?\d+:\d+[.,]\d+)\s*-->\s*((?:\d+:)?\d+:\d+[.,]\d+)")
_TAG = re.compile(r"<[^>]+>")


def _parse_cues(text: str) -> list[Caption]:
    cues = []
    for block in re.split(r"\n\s*\n", re.sub(r"\r*\n|\r", "\n", text).lstrip("﻿")):
        rows = block.strip("\n").split("\n")
        for i, row in enumerate(rows):
            m = _CUE.search(row)
            if m:
                body = [html.unescape(_TAG.sub("", r)).strip() for r in rows[i + 1:]]
                cues.append({"start": m.group(1), "end": m.group(2), "text": "\n".join(r for r in body if r)})
                break
    return lines_to_captions(cues)


def parse_srt(text: str) -> list[Caption]:
    """Captions from SRT text."""
    return _parse_cues(text)


def parse_vtt(text: str) -> list[Caption]:
    """Captions from WebVTT text (the ``WEBVTT`` header, notes and cue settings are ignored)."""
    return _parse_cues(text)


def load_captions(path: str | Path) -> list[Caption]:
    """Captions from an ``.srt`` or ``.vtt`` file (UTF-8)."""
    return _parse_cues(Path(path).read_text(encoding="utf-8-sig"))


# -- writing ----------------------------------------------------------------------------------

def captions_to_srt(groups: list[Caption]) -> str:
    """SRT text, numbered from 1."""
    blocks = [f"{i}\n{_stamp(c.start)} --> {_stamp(c.end)}\n{c.text}" for i, c in enumerate(groups, 1)]
    return "\n\n".join(blocks) + "\n"


def _ass_time(t: float) -> str:
    cs = int(round(t * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h:d}:{m:02d}:{s:02d}.{cs:02d}"


def captions_to_ass(groups: list[Caption], frame_size: tuple[int, int] = (1920, 1080), family: str = "Arial",
                    size_px: float = 64, margin_v: int | None = None, highlight: str | None = None) -> str:
    """ASS text with one ``Default`` style. ``highlight`` (``"&H00FFFF&"``, ASS colour) adds
    ``\\k`` karaoke timing per word, so a player colours the active word."""
    w, h = frame_size
    mv = int(h * 0.1) if margin_v is None else margin_v
    head = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 2", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Default,{family},{_num(size_px)},&H00FFFFFF,{highlight or '&H00FFFFFF'},&H00000000,&H80000000,"
        f"0,0,0,0,100,100,0,0,1,2,0,2,{int(w * 0.1)},{int(w * 0.1)},{mv},1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for c in groups:
        if highlight and c.words:
            text = _karaoke(c)
        else:
            text = "\\N".join(_ass_escape(line) for line in c.lines)
        events.append(f"Dialogue: 0,{_ass_time(c.start)},{_ass_time(c.end)},Default,,0,0,0,,{text}")
    return "\n".join(head + events) + "\n"


def _ass_escape(text: str) -> str:
    return text.replace("{", "(").replace("}", ")")


def _karaoke(c: Caption) -> str:
    parts, line_of = [], _line_index(c)
    for i, w in enumerate(c.words):
        nxt = c.words[i + 1]["start"] if i + 1 < len(c.words) else c.end
        k = max(0, int(round((nxt - (w["start"] if i else c.start)) * 100)))
        sep = "" if i == 0 else ("\\N" if line_of[i] != line_of[i - 1] else " ")
        parts.append(f"{sep}{{\\k{k}}}{_ass_escape(w['word'])}")
    return "".join(parts)


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:g}"


def _line_index(c: Caption) -> list[int]:
    """Line number of each word of ``c`` (words in order fill the lines in order)."""
    out, line, used = [], 0, 0
    for w in c.words:
        while line < len(c.lines) - 1 and used >= len(c.lines[line].split()):
            line, used = line + 1, 0
        out.append(line)
        used += 1
    return out


# -- frames and highlights --------------------------------------------------------------------

def frame_range(c: Caption, fps: float) -> tuple[int, int]:
    """First and last frame of a caption."""
    first = int(round(c.start * fps))
    return first, max(first, int(round(c.end * fps)) - 1)


def word_highlights(c: Caption | list[Caption], fps: float) -> list:
    """Per word: ``{"index", "word", "line", "first", "last"}``, the frames in which it is active.

    Given a list of captions, returns one such list per caption.
    """
    if isinstance(c, (list, tuple)):
        return [word_highlights(one, fps) for one in c]
    first, last = frame_range(c, fps)
    lines = _line_index(c)
    starts = [first] + [max(first, int(round(w["start"] * fps))) for w in c.words[1:]]
    out = []
    for i, w in enumerate(c.words):
        end = starts[i + 1] - 1 if i + 1 < len(c.words) else last
        out.append({"index": i, "word": w["word"], "line": lines[i], "first": starts[i], "last": max(starts[i], end)})
    return out


# -- checks -----------------------------------------------------------------------------------

def check_captions(groups: list[Caption], fps: float, frame_size: tuple[int, int], family: str, size_px: float,
                   max_cps: float = 17.0, min_duration: float = 0.5, max_lines: int = 2,
                   safe: float = 0.8, weight: int = 400) -> list[Problem]:
    """Reading speed, length, overlap, line count and width (title-safe) of each caption."""
    from ..text import measure
    problems: list[Problem] = []
    safe_w = frame_size[0] * safe
    font_reported = False
    for i, c in enumerate(groups):
        where = f"caption {i + 1} ({_stamp(c.start)})"
        chars = len(" ".join(c.lines))
        if c.duration <= 0:
            problems.append(Problem("too_short", where, f"caption {i + 1} ends before it starts",
                                    f"Set the end of caption {i + 1} after {_stamp(c.start)}."))
            continue
        cps = chars / c.duration
        if cps > max_cps:
            need = chars / max_cps
            problems.append(Problem(
                "reading_speed", where, f"{chars} characters in {c.duration:.2f} s is {cps:.1f} characters per second "
                f"(at most {max_cps:g})",
                f"Give caption {i + 1} at least {need:.2f} s, or cut it to {int(max_cps * c.duration)} characters."))
        if c.duration < min_duration:
            problems.append(Problem("too_short", where, f"caption {i + 1} lasts {c.duration:.2f} s "
                                    f"(at least {min_duration:g} s)",
                                    f"Join caption {i + 1} with the next one, or extend it to {min_duration:g} s."))
        if i + 1 < len(groups) and groups[i + 1].start < c.end:
            problems.append(Problem(
                "caption_overlap", where, f"caption {i + 1} ends at {_stamp(c.end)}, after caption {i + 2} starts "
                f"({_stamp(groups[i + 1].start)})",
                f"End caption {i + 1} at {_stamp(groups[i + 1].start)} or start caption {i + 2} later."))
        if len(c.lines) > max_lines:
            problems.append(Problem("too_many_lines", where, f"caption {i + 1} has {len(c.lines)} lines "
                                    f"(at most {max_lines})",
                                    f"Split caption {i + 1} into {-(-len(c.lines) // max_lines)} captions."))
        for n, line in enumerate(c.lines, 1):
            m = measure(line, family, size_px, weight)
            if m.problems:
                if not font_reported:
                    problems += m.problems
                    font_reported = True
                break
            if m.width > safe_w:
                problems.append(Problem(
                    "too_wide", f"{where} line {n}", f"line {n} is {m.width:.0f} px wide; title-safe is "
                    f"{safe_w:.0f} px",
                    f"Set the caption size to {size_px * safe_w / m.width:.1f} px or less, or use a smaller "
                    f"max_chars in group_words" + (" (the line is one word that cannot be broken)."
                                                   if " " not in line else ".")))
    return problems


# -- output for the timeline ------------------------------------------------------------------

def _title_xml(c: Caption, frame_size: tuple[int, int], family: str, size_px: float, frames: int) -> str:
    w, h = frame_size
    text = html.escape(c.text)
    y = int(h * 0.8)
    return (f'<kdenlivetitle width="{w}" height="{h}" duration="{frames}" out="{frames - 1}" LC_NUMERIC="C">'
            f'<item type="QGraphicsTextItem" z-index="0"><position x="{int(w * 0.1)}" y="{y}">'
            f'<transform>1,0,0,0,1,0,0,0,1</transform></position>'
            f'<content font="{html.escape(family)}" font-pixel-size="{int(round(size_px))}" font-weight="400" '
            f'font-color="255,255,255,255" font-outline="2" font-outline-color="0,0,0,255" alignment="4" '
            f'box-width="{int(w * 0.8)}">{text}</content></item>'
            f'<startviewport rect="0,0,{w},{h}"/><endviewport rect="0,0,{w},{h}"/>'
            f'<background color="0,0,0,0"/></kdenlivetitle>\n')


def caption_spec(groups: list[Caption], fps: float, mode: str = "subtitles", track: str = "V3",
                 frame_size: tuple[int, int] = (1920, 1080), family: str = "Arial", size_px: float = 64,
                 out_dir: str | Path | None = None, layer: int = 0, prefix: str = "cap") -> dict:
    """``mode="subtitles"``: ``{"events": [...], "srt": text}`` for ``add_subtitle`` / ``import_subtitle``.
    ``mode="titles"``: ``{"clips": [...], "files": [...]}``; one title file per caption in ``out_dir``."""
    if mode == "subtitles":
        events = []
        for c in groups:
            first, last = frame_range(c, fps)
            events.append({"start_frame": first, "end_frame": last + 1, "text": c.text, "layer": layer})
        return {"events": events, "srt": captions_to_srt(groups)}
    if mode != "titles":
        raise ValueError(f"mode must be 'subtitles' or 'titles', not {mode!r}")
    if out_dir is None:
        raise ValueError("mode 'titles' writes one .kdenlivetitle per caption; pass out_dir")
    from ..text import measure
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    clips, files = [], []
    for i, c in enumerate(groups, 1):
        first, last = frame_range(c, fps)
        frames = last - first + 1
        path = folder / f"{prefix}{i:03d}.kdenlivetitle"
        path.write_text(_title_xml(c, frame_size, family, size_px, frames), encoding="utf-8")
        files.append(str(path))
        m = measure(c.text, family, size_px)
        clip = {"id": f"{prefix}{i}", "source": path.as_posix(), "track": track, "start": first, "duration": frames}
        if not m.problems:
            clip["content"] = {"w": round(m.width, 1), "h": round(m.height, 1),
                               "anchor": [0.5, round((frame_size[1] * 0.8 + m.height / 2) / frame_size[1], 4)]}
        clips.append(clip)
    return {"clips": clips, "files": files}
