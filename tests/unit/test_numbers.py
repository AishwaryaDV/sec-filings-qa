from decimal import Decimal

import pytest

from secqa.numbers import extract_numbers, normalise_text, rounds_to

pytestmark = pytest.mark.unit


# --- number extraction --------------------------------------------------------------------


def values(text):
    return [(str(m.value.normalize()), m.percent) for m in extract_numbers(text)]


@pytest.mark.parametrize(
    "text,expected",
    [
        ("$1.9 billion", [("1.9E+9", False)]),
        ("$1,900 million", [("1.9E+9", False)]),
        ("306,000 people", [("3.06E+5", False)]),
        ("306k people", [("3.06E+5", False)]),
        ("2.6 percent", [("2.6", True)]),
        ("41%", [("41", True)]),
        ("$5B in costs", [("5E+9", False)]),
        ("a loss of (5,076)", [("5076", False)]),
    ],
)
def test_figures_are_normalised(text, expected):
    assert values(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "in fiscal 2025",
        "as cited [1] and [E2] and [1, 3]",
        "the 10-K, GLP-1 drugs, Q4 and Item 1A or Item 1B",
        "1. a list item\n2) another",
        "as of December 31, 2025 and Sept. 26",
    ],
)
def test_non_figures_are_skipped(text):
    assert values(text) == []


def test_a_year_with_a_unit_is_a_figure():
    assert values("$2025 million") == [("2.025E+9", False)]


def test_rounding_of_calculated_results():
    assert rounds_to(Decimal("4.7"), Decimal("4.7252"))
    assert rounds_to(Decimal("4.73"), Decimal("4.7252"))
    assert not rounds_to(Decimal("4.8"), Decimal("4.7252"))
    assert rounds_to(Decimal("25"), Decimal("-25"))


def test_normalise_text_for_phrase_matching():
    assert normalise_text("Nestlé grew 2.6 Percent") == "nestle grew 2.6%"
