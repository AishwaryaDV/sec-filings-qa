from decimal import Decimal

import pytest

from secqa.calc import CalcError, calculate

pytestmark = pytest.mark.unit


# --- calculator ---------------------------------------------------------------------------


def test_pct_change():
    c = calculate("pct_change", 680985, 713163)
    assert c.result == Decimal("4.7252")
    assert c.formula == "(713163 - 680985) / 680985 x 100 = 4.7252%"


def test_pct_change_with_negatives_and_a_fall():
    assert calculate("pct_change", 200, 150).result == Decimal(-25)
    assert calculate("pct_change", -4701, -5076).result == Decimal("7.9770")


def test_ratio_and_difference():
    assert calculate("ratio", 3, 4).result == Decimal("0.75")
    assert calculate("difference", 7.9, 7.7).result == Decimal("0.2")
    assert calculate("difference", 5, 5).result == Decimal(0)
    assert calculate("difference", -3, 2).result == Decimal(-5)


def test_zero_denominators_are_refused():
    with pytest.raises(CalcError, match="zero"):
        calculate("ratio", 5, 0)
    with pytest.raises(CalcError, match="0"):
        calculate("pct_change", 0, 5)
    assert calculate("ratio", 0, 5).result == 0  # a zero numerator is fine


def test_bad_input_is_refused():
    with pytest.raises(CalcError):
        calculate("multiply", 1, 2)
    with pytest.raises(CalcError):
        calculate("ratio", "lots", 2)
    with pytest.raises(CalcError):
        calculate("ratio", float("inf"), 2)
    assert calculate("ratio", "1,000", "250").result == 4  # commas tolerated
