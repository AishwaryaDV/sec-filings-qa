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


def test_rerank_reorders_and_rescores(monkeypatch):
    from secqa import retrieve
    from secqa.retrieve import Evidence

    class Fake:
        def rerank(self, question, texts):
            return [len(t) for t in texts]  # longer text scores higher

    monkeypatch.setattr(retrieve, "_cross_encoder", lambda model: Fake())
    hits = [
        Evidence(
            chunk_id=i,
            label="l",
            ticker="T",
            fiscal_year=2025,
            item="1",
            heading=None,
            text="x" * n,
            url="u",
            score=0.03,
            token_count=10,
        )  # fmt: skip
        for i, n in ((1, 5), (2, 50), (3, 20))
    ]
    out = retrieve.rerank("q", hits, "m")
    assert [e.chunk_id for e in out] == [2, 3, 1] and out[0].score == 50.0
