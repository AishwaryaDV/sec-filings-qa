import pytest

from secqa.retrieve import keyword_query

pytestmark = pytest.mark.unit


def test_drops_filler_and_joins_content_words_with_or():
    q = keyword_query("What does Target say about supply chain risk?")
    assert q == "target or supply or chain or risk"


def test_can_drop_company_names_and_deduplicates():
    q = keyword_query("Compare Ford and GM on electric vehicles and vehicles", drop={"ford", "gm"})
    assert q == "compare or electric or vehicles"


def test_empty_when_nothing_is_left():
    assert keyword_query("What is it?") == ""
