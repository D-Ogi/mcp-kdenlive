"""Keyframe type names of the keyframe tools: the number sent over D-Bus is MLT's mlt_keyframe_type."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mcp_kdenlive.tools.keyframes import KEYFRAME_TYPES, keyframe_type_number  # noqa: E402

# MLT 7 mlt_animation.c: the letter of each mlt_keyframe_type, in enum order ("" is linear).
MLT_LETTERS = ["|", "", "~", "$", "-"] + list("abcdefghijklmnopqrstuvwxyzABCD")


def test_one_name_per_mlt_type():
    assert len(KEYFRAME_TYPES) == len(MLT_LETTERS) == 35
    assert len(set(KEYFRAME_TYPES)) == 35


@pytest.mark.parametrize("name, number, letter", [
    ("discrete", 0, "|"), ("linear", 1, ""), ("smooth_loose", 2, "~"), ("smooth", 3, "$"),
    ("smooth_tight", 4, "-"), ("sinusoidal_in", 5, "a"), ("cubic_in", 11, "g"), ("cubic_out", 12, "h"),
    ("exponential_in", 20, "p"), ("back_in_out", 28, "x"), ("elastic_out", 30, "z"), ("bounce_in_out", 34, "D"),
])
def test_numbers_match_mlt(name, number, letter):
    assert keyframe_type_number(name) == number
    assert MLT_LETTERS[number] == letter


def test_aliases_and_spelling():
    assert keyframe_type_number("smooth_natural") == 3
    assert keyframe_type_number("sine_in_out") == 7
    assert keyframe_type_number("Cubic In-Out") == 13


def test_unknown_name_is_refused_with_the_list():
    with pytest.raises(ValueError, match="cubic_in_out"):
        keyframe_type_number("cubic")
