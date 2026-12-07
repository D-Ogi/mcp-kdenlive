# Reference: captions (`mcp_kdenlive.captions`)

Captions as data (plan item M5). Start from word timings (`[{"word", "start", "end"}]` in seconds, for
example from a speech recogniser), an SRT or WebVTT file, or plain lines with a start and an end. Group
the words into captions, check them, then write a file or place them on the timeline.

What works today, with no running Kdenlive: grouping, SRT and ASS files (ASS with a karaoke highlight),
the checks, the per-word highlight frames, title files with edit-spec clips. What needs the live program
and has not run yet: `import_subtitle` of the SRT text and `add_subtitle` of the events
(`docs/agent-guide/LIVE_TEST.md`). Speech recognition itself is not here: Kdenlive's own dialog
(`speech_recognition` in the client) or any tool that writes word timings.

Reading speed counts the characters of the caption, spaces included and line breaks not, per second of
caption. A word longer than `max_chars` is never split; `check_captions` reports it with `too_wide`
when it does not fit title-safe.

## Functions and types in `mcp_kdenlive.captions`

### `group_words`

```text
group_words(words: list[dict], max_chars: int = 32, max_lines: int = 2, max_duration: Any = 4s, min_gap: Any = 0.2s) -> list[Caption]
```

Caption groups from word timings, breaking at pauses, punctuation and size limits.

```python runnable
from mcp_kdenlive.captions import group_words
words, t = [], 0.5
for w in "Wszędzie wokół mnie znajome twarze, zniszczone miejsca. Jasne i wcześnie.".split():
    words.append({"word": w, "start": round(t, 2), "end": round(t + 0.07 * len(w), 2)})
    t += 0.07 * len(w) + 0.05
for c in group_words(words):
    print(c.start, c.end, c.lines)
```

```text output
0.5 2.87 ['Wszędzie wokół mnie znajome', 'twarze,']
2.92 4.23 ['zniszczone miejsca.']
4.28 5.43 ['Jasne i wcześnie.']
```

### `check_captions`

```text
check_captions(groups: list[Caption], fps: float, frame_size: tuple[int, int], family: str, size_px: float, max_cps: float = 17.0, min_duration: float = 0.5, max_lines: int = 2, safe: float = 0.8, weight: int = 400) -> list[Problem]
```

Reading speed, length, overlap, line count and width (title-safe) of each caption.

```python runnable
from mcp_kdenlive.captions import check_captions, lines_to_captions
caps = lines_to_captions([{"text": "Zażółć gęślą jaźń, szybko i bez przerwy", "start": 0, "end": "1.5s"}])
for p in check_captions(caps, 25, (1920, 1080), "Arial", 64):
    print(p.code, "|", p.message, "|", p.fix)
```

```text output
reading_speed | 39 characters in 1.50 s is 26.0 characters per second (at most 17) | Give caption 1 at least 2.29 s, or cut it to 25 characters.
```

### `captions_to_srt`

```text
captions_to_srt(groups: list[Caption]) -> str
```

SRT text, numbered from 1.

```python runnable
from mcp_kdenlive.captions import captions_to_srt, lines_to_captions
print(captions_to_srt(lines_to_captions([(1, 2.5, "Cześć,\nświecie")])))
```

```text output
1
00:00:01,000 --> 00:00:02,500
Cześć,
świecie

```

### `captions_to_ass`

```text
captions_to_ass(groups: list[Caption], frame_size: tuple[int, int] = (1920, 1080), family: str = Arial, size_px: float = 64, margin_v: int | None = None, highlight: str | None = None) -> str
```

ASS text with one `Default` style. `highlight` (`"&H00FFFF&"`, ASS colour) adds `\k` karaoke timing per word, so a player colours the active word.

### `word_highlights`

```text
word_highlights(c: Caption | list[Caption], fps: float) -> list
```

Per word: `{"index", "word", "line", "first", "last"}`, the frames in which it is active.

```python runnable
from mcp_kdenlive.captions import lines_to_captions, word_highlights
[cap] = lines_to_captions([(1, 3, "night drive everywhere")])
for w in word_highlights(cap, 25):
    print(w)
```

```text output
{'index': 0, 'word': 'night', 'line': 0, 'first': 25, 'last': 37}
{'index': 1, 'word': 'drive', 'line': 0, 'first': 38, 'last': 49}
{'index': 2, 'word': 'everywhere', 'line': 0, 'first': 50, 'last': 74}
```

### `caption_spec`

```text
caption_spec(groups: list[Caption], fps: float, mode: str = subtitles, track: str = V3, frame_size: tuple[int, int] = (1920, 1080), family: str = Arial, size_px: float = 64, out_dir: str | Path | None = None, layer: int = 0, prefix: str = cap) -> dict
```

`mode="subtitles"`: `{"events": [...], "srt": text}` for `add_subtitle` / `import_subtitle`. `mode="titles"`: `{"clips": [...], "files": [...]}`; one title file per caption in `out_dir`.

```python runnable
from mcp_kdenlive.captions import caption_spec, lines_to_captions
caps = lines_to_captions([(1, 2.5, "Cześć"), (3, 4, "świecie")])
print(caption_spec(caps, 25)["events"])
```

```text output
[{'start_frame': 25, 'end_frame': 62, 'text': 'Cześć', 'layer': 0}, {'start_frame': 75, 'end_frame': 100, 'text': 'świecie', 'layer': 0}]
```

### `parse_srt`

```text
parse_srt(text: str) -> list[Caption]
```

Captions from SRT text.

### `parse_vtt`

```text
parse_vtt(text: str) -> list[Caption]
```

Captions from WebVTT text (the `WEBVTT` header, notes and cue settings are ignored).

### `load_captions`

```text
load_captions(path: str | Path) -> list[Caption]
```

Captions from an `.srt` or `.vtt` file (UTF-8).

### `lines_to_captions`

```text
lines_to_captions(lines: list[Any]) -> list[Caption]
```

Captions from `[{"text", "start", "end"}]` or `[(start, end, text)]`; text may hold `\n`.

### `spread_words`

```text
spread_words(text: str, start: float, end: float) -> list[dict]
```

Word timings spread over `[start, end]` in proportion to word length.

### `wrap_words`

```text
wrap_words(words: list[str], max_chars: int) -> list[str]
```

Greedy wrap at `max_chars`; a longer word gets a line of its own and is not split.

### `frame_range`

```text
frame_range(c: Caption, fps: float) -> tuple[int, int]
```

First and last frame of a caption.

### `seconds`

```text
seconds(value: Any) -> float
```

Seconds from a number, `"4s"`, `"200ms"` or `"HH:MM:SS,mmm"` / `"MM:SS.mmm"`.

### `Caption`

```text
Caption(start: float, end: float, lines: list[str], words: list[dict] = <factory>) -> None
```

One caption: its time span, its lines and the words in it (seconds).

## Problem codes

Every problem has a `code`, a `where` (the field or place), a `message` and a one-sentence `fix`.
Text in braces is filled in at run time.

| Code | Source | Fix line |
|---|---|---|
| `caption_overlap` | core.py | End caption {i + 1} at {_stamp(groups[i + 1].start)} or start caption {i + 2} later. |
| `reading_speed` | core.py | Give caption {i + 1} at least {need} s, or cut it to {int(max_cps * c.duration)} characters. |
| `too_many_lines` | core.py | Split caption {i + 1} into {-(-len(c.lines) // max_lines)} captions. |
| `too_short` | core.py | Join caption {i + 1} with the next one, or extend it to {min_duration} s. |
| `too_short` | core.py | Set the end of caption {i + 1} after {_stamp(c.start)}. |
| `too_wide` | core.py | Set the caption size to {size_px * safe_w / m.width} px or less, or use a smaller max_chars in group_words (the line is one word that cannot be broken). / . |
