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


def test_drops_multi_word_names_and_possessives():
    q = keyword_query(
        "How is General Motors' and Target's EV plan?", drop={"General Motors", "Target"}
    )
    assert q == "plan"


def test_glossary_adds_filing_terms_and_quotes_phrases():
    glossary = {"shoplifting": ["theft", "organized retail crime"]}
    q = keyword_query("Is shoplifting a risk?", glossary=glossary)
    assert q == 'shoplifting or risk or theft or "organized retail crime"'


def test_the_shipped_glossary_loads():
    from secqa.retrieve import load_glossary

    terms = load_glossary()
    assert "shrink" in terms["shoplifting"] and all(isinstance(v, list) for v in terms.values())
