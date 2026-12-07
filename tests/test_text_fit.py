"""Tests for mcp_kdenlive.text.fit with fonts every Windows has (Arial, Segoe UI)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.text import (FontNotFoundError, check_text, find_font, fit_size, installed_faces,  # noqa: E402
                               measure, missing_glyphs, wrap)

if sys.platform != "win32":
    pytest.skip("Windows font folders only", allow_module_level=True)

FAMILIES = ["Arial", "Segoe UI"]
POLISH = "Zażółć gęślą jaźń ąęłńóśźż"


@pytest.mark.parametrize("family", FAMILIES)
def test_find_font_picks_regular_and_bold(family):
    regular = find_font(family)
    assert regular.weight == 400 and not regular.italic and regular.stretch == 5
    assert find_font(family, 700).weight == 700
    assert find_font(family, 400, italic=True).italic


def test_find_font_is_case_insensitive_and_scan_is_cached():
    assert find_font("arial") == find_font("Arial")
    assert installed_faces() is installed_faces()


def test_missing_font_suggests_three_close_families():
    with pytest.raises(FontNotFoundError) as info:
        find_font("Ariel")
    p = info.value.problem
    assert p.code == "font_missing" and p.fix.startswith("Use an installed family such as Arial,")
    assert p.fix.count(",") >= 3


def test_measure_lines_and_letter_spacing():
    m = measure("Hello\nWorld wide", "Arial", 100)
    assert len(m.lines) == 2 and m.height == 2 * m.line_height
    assert m.width == max(ln.advance for ln in m.lines) == m.lines[1].advance
    left, top, right, bottom = m.lines[0].ink
    assert 0 <= left < 20 and right <= m.lines[0].advance + 10 and bottom > top
    spaced = measure("Hello", "Arial", 100, letter_spacing=5)
    assert spaced.width == pytest.approx(m.lines[0].advance + 4 * 5)
    assert measure("Hello", "Arial", 200).width == pytest.approx(2 * m.lines[0].advance, rel=0.01)


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("text, limit", [("NIGHT DRIVE", 1500), ("Zażółć", 777), ("i", 333)])
def test_fit_size_is_within_one_pixel_of_the_width(family, text, limit):
    fit = fit_size(text, family, limit)
    assert not fit.problems
    assert limit - 1 <= fit.width <= limit
    assert measure(text, family, fit.size_px).width == pytest.approx(fit.width)
    assert measure(text, family, fit.size_px + 0.05).width > limit


def test_fit_size_respects_height_and_bounds():
    fit = fit_size("Line one\nLine two\nLine three", "Arial", 5000, max_height_px=300)
    assert fit.height <= 300 and measure("Line one\nLine two\nLine three", "Arial", fit.size_px + 0.05).height > 300
    assert fit_size("x", "Arial", 100000, max_size=120).size_px == 120
    small = fit_size("A very long line that cannot fit", "Arial", 30, min_size=8)
    assert small.problems[0].code == "does_not_fit" and small.problems[0].fix
    assert fit_size("x", "Ariel", 100).problems[0].code == "font_missing"


@pytest.mark.parametrize("family", FAMILIES)
@pytest.mark.parametrize("width", [300, 640, 1200])
def test_wrap_never_exceeds_the_width(family, width):
    text = "The quick brown fox jumps over the lazy dog while the band plays a night drive on repeat"
    lines = wrap(text, family, 72, width)
    assert " ".join(lines) == text
    assert all(measure(line, family, 72).width <= width for line in lines)
    # greedy: the next word would not have fitted on the line before
    for a, b in zip(lines, lines[1:]):
        assert measure(a + " " + b.split(" ")[0], family, 72).width > width


def test_wrap_keeps_newlines_and_long_words():
    assert wrap("one two\nthree", "Arial", 50, 10000) == ["one two", "three"]
    assert wrap("Supercalifragilistic is long", "Arial", 100, 200)[0] == "Supercalifragilistic"


def test_polish_letters_are_covered_by_arial_and_segoe():
    for family in FAMILIES:
        assert missing_glyphs(POLISH, find_font(family)) == []
        assert check_text(POLISH, family, 40, (1920, 1080)) == []


def test_missing_glyph_is_named():
    [p] = check_text("Night ✈ drive 漢", "Arial", 40, (1920, 1080))
    assert p.code == "glyph_missing" and "✈ (U+2708)" in p.message and "漢 (U+6F22)" in p.message
    assert p.fix.endswith("or replace the characters.")


def test_missing_glyph_in_a_font_without_polish_suggests_a_covering_font():
    faces = [f for f in installed_faces() if f.stretch == 5 and not f.italic]
    lacking = next((f for f in faces if "a" not in missing_glyphs("a", f) and missing_glyphs("ą", f)
                    and find_font(f.family) == f), None)
    if lacking is None:
        pytest.skip("every installed font covers Polish")
    [p] = check_text("Gęś", lacking.family, 40, (1920, 1080))
    assert p.code == "glyph_missing" and "ę (U+0119)" in p.message and "ś (U+015B)" in p.message
    assert p.fix.startswith("Use a font that has them, such as ")


def test_title_safe_width():
    text = "A title that is far too wide for the frame"
    [p] = check_text(text, "Arial", 120, (1920, 1080))
    assert p.code == "outside_title_safe" and "1536 x 864" in p.message
    size = int(p.fix.split("Set the size to ")[1].split(" ")[0])
    assert measure(text, "Arial", size).width <= 1536 < measure(text, "Arial", size + 1).width
    assert "wrap it into" in p.fix
    assert check_text(text, "Arial", size, (1920, 1080)) == []
    assert check_text("x", "Ariel", 10, (1920, 1080))[0].code == "font_missing"


def test_missing_font_never_raises_except_find_font_and_content_box():
    from mcp_kdenlive.text import FontNotFoundError, check_text, content_box, fit_size, find_font, measure, wrap
    m = measure("Hi", "No Such Font 123", 40)
    assert m.width == 0 and m.problems[0].code == "font_missing"
    w = wrap("a b", "No Such Font 123", 40, 100)
    assert list(w) == ["a b"] and w.problems[0].code == "font_missing"
    assert fit_size("a", "No Such Font 123", 100).problems[0].code == "font_missing"
    assert check_text("a", "No Such Font 123", 40, (1920, 1080))[0].code == "font_missing"
    for call in (lambda: find_font("No Such Font 123"), lambda: content_box("a", "No Such Font 123", 40, (1920, 1080))):
        with pytest.raises(FontNotFoundError):
            call()


def test_content_box():
    from mcp_kdenlive.text import content_box, measure
    m = measure("Sample Name", "Arial", 72)
    box = content_box("Sample Name", "Arial", 72, (1920, 1080))
    assert box == {"w": round(m.width, 1), "h": round(m.height, 1), "anchor": [0.5, 0.5]}
    left = content_box("Sample Name", "Arial", 72, (1920, 1080), align="left")
    assert abs(left["anchor"][0] * 1920 - (192 + m.width / 2)) < 0.2
