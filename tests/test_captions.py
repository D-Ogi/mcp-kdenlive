"""Captions as data: grouping, files, checks, highlights and timeline output, with Polish text."""

from __future__ import annotations

import pytest

from mcp_kdenlive.captions import (caption_spec, captions_to_ass, captions_to_srt, check_captions, group_words,
                                   lines_to_captions, load_captions, parse_srt, parse_vtt, seconds, word_highlights)

FPS = 25
TEXT = ("Wszędzie wokół mnie znajome twarze, zniszczone miejsca. "
        "Jasne i wcześnie na codzienne wyścigi, donikąd nie zmierzają.")


def timed(text: str, start: float = 0.5, per_char: float = 0.07, gap: float = 0.05, pauses=None) -> list[dict]:
    words, t = [], start
    for i, w in enumerate(text.split()):
        t += (pauses or {}).get(i, 0.0)
        words.append({"word": w, "start": round(t, 3), "end": round(t + per_char * len(w), 3)})
        t += per_char * len(w) + gap
    return words


def test_groups_break_at_sentence_ends_and_fit_two_lines():
    groups = group_words(timed(TEXT))
    assert [c.text for c in groups] == [
        "Wszędzie wokół mnie znajome\ntwarze,", "zniszczone miejsca.",
        "Jasne i wcześnie na codzienne\nwyścigi,", "donikąd nie zmierzają."]
    assert all(len(line) <= 32 for c in groups for line in c.lines)
    assert groups[0].start == 0.5 and groups[0].end == groups[0].words[-1]["end"]


def test_a_pause_and_the_duration_limit_close_a_group():
    words = timed("raz dwa trzy cztery", pauses={2: 0.5})
    assert [c.text for c in group_words(words)] == ["raz dwa", "trzy cztery"]
    slow = timed("ala ma kota i psa", per_char=0.5)
    assert all(c.duration <= 4.0 for c in group_words(slow, max_duration="4s"))


def test_a_long_word_is_never_split_and_is_reported_too_wide():
    word = "Konstantynopolitańczykowianeczkówna"  # 35 letters, longer than max_chars
    groups = group_words(timed(f"To jest {word} z Polski."))
    assert [c.lines for c in groups] == [["To jest", word], ["z Polski."]]
    problems = check_captions(groups, FPS, (1920, 1080), "Arial", 120)
    wide = [p for p in problems if p.code == "too_wide"]
    assert wide and "cannot be broken" in wide[0].fix and "px or less" in wide[0].fix


def test_check_captions_reports_speed_shortness_overlap_and_lines():
    groups = lines_to_captions([
        {"text": "Zażółć gęślą jaźń, szybko i bez przerwy czytaj", "start": 0, "end": "1.5s"},
        {"text": "Krótko", "start": "1.4s", "end": "1.7s"},
        {"text": "raz\ndwa\ntrzy", "start": 3, "end": 6},
    ])
    codes = sorted(p.code for p in check_captions(groups, FPS, (1920, 1080), "Arial", 64))
    assert codes == ["caption_overlap", "reading_speed", "reading_speed", "too_many_lines", "too_short"]
    speed = next(p for p in check_captions(groups, FPS, (1920, 1080), "Arial", 64) if p.code == "reading_speed")
    assert "characters per second" in speed.message and "at least" in speed.fix


def test_missing_font_is_one_problem():
    groups = group_words(timed(TEXT))
    problems = check_captions(groups, FPS, (1920, 1080), "No Such Family 123", 64)
    assert [p.code for p in problems] == ["font_missing"]


def test_srt_round_trip_and_vtt():
    groups = group_words(timed(TEXT))
    srt = captions_to_srt(groups)
    assert srt.startswith("1\n00:00:00,500 --> ")
    back = parse_srt(srt)
    assert [c.lines for c in back] == [c.lines for c in groups]
    assert [(c.start, c.end) for c in back] == [(round(c.start, 3), round(c.end, 3)) for c in groups]
    vtt = "WEBVTT\n\nNOTE test\n\n00:01.000 --> 00:02.500 align:start\n<b>Cześć</b> świecie\n"
    [cue] = parse_vtt(vtt)
    assert (cue.start, cue.end, cue.text) == (1.0, 2.5, "Cześć świecie")
    assert [w["word"] for w in cue.words] == ["Cześć", "świecie"] and cue.words[-1]["end"] == 2.5


def test_load_captions_reads_a_utf8_file(tmp_path):
    path = tmp_path / "pl.srt"
    path.write_bytes("﻿1\r\n00:00:01,000 --> 00:00:02,000\r\nŻółw\r\n".encode("utf-8"))
    [c] = load_captions(path)
    assert c.text == "Żółw" and (c.start, c.end) == (1.0, 2.0)


def test_ass_output_with_karaoke_highlight():
    groups = group_words(timed(TEXT))
    plain = captions_to_ass(groups, family="Arial", size_px=64)
    assert "Style: Default,Arial,64," in plain and "Wszędzie wokół mnie znajome\\Ntwarze," in plain
    karaoke = captions_to_ass(groups[:1], highlight="&H0000FFFF&").splitlines()[-1]
    assert karaoke.startswith("Dialogue: 0,0:00:00.50,") and "{\\k" in karaoke and "\\N{\\k" in karaoke


def test_word_highlights_cover_the_caption_without_gaps():
    [first, *_] = group_words(timed(TEXT))
    marks = word_highlights(first, FPS)
    assert [m["word"] for m in marks] == ["Wszędzie", "wokół", "mnie", "znajome", "twarze,"]
    assert marks[0]["first"] == round(first.start * FPS) and marks[-1]["last"] == round(first.end * FPS) - 1
    assert all(a["last"] + 1 == b["first"] for a, b in zip(marks, marks[1:]))
    assert [m["line"] for m in marks] == [0, 0, 0, 0, 1]
    groups = group_words(timed(TEXT))
    every = word_highlights(groups, FPS)
    assert len(every) == len(groups) and every[0] == marks


def test_caption_spec_subtitles_and_titles(tmp_path):
    from mcp_kdenlive.edit import validate
    groups = group_words(timed(TEXT))
    subs = caption_spec(groups, FPS)
    assert subs["events"][0] == {"start_frame": 12, "end_frame": round(groups[0].end * FPS), "text": groups[0].text,
                                 "layer": 0}
    assert subs["srt"] == captions_to_srt(groups)
    titles = caption_spec(groups, FPS, mode="titles", out_dir=tmp_path, track="V2")
    assert len(titles["files"]) == len(groups) == len(titles["clips"])
    assert "Wszędzie wokół" in (tmp_path / "cap001.kdenlivetitle").read_text(encoding="utf-8")
    spec = {"tracks": [{"id": "V2", "kind": "video"}], "clips": titles["clips"]}
    assert validate(spec, FPS) == []
    with pytest.raises(ValueError):
        caption_spec(groups, FPS, mode="titles")


def test_seconds_accepts_the_usual_forms():
    assert [seconds(v) for v in (1, 0.5, "4s", "200ms", "00:00:01,500", "01:02.250")] == [1, 0.5, 4, 0.2, 1.5, 62.25]
