import pytest
from eval.questions import Evidence, Question
from eval.run_retrieval import aggregate, score_question

pytestmark = pytest.mark.unit


def q(id_, qtype="single", **kw):
    base = dict(id=id_, type=qtype, question="q?", companies=["TGT"], years=[2026])
    return Question(**{**base, **kw})


def test_retrieval_metrics():
    ev = [Evidence(ticker="TGT", fiscal_year=2026, item="1A", quote="x")]
    question = q("a", evidence=ev)
    hits = [("WMT", 2026, "1A"), ("TGT", 2026, "1A")] + [("TGT", 2025, "1")] * 3
    r = score_question(question, hits)
    assert r["hit5"] is True and r["rr"] == 0.5 and r["right_filing"] == 0.2
    miss = score_question(question, [("WMT", 2026, "1A")] * 5)
    assert miss["hit5"] is False and miss["rr"] == 0.0


def test_comparison_balance():
    ev = [
        Evidence(ticker="F", fiscal_year=2025, item="1", quote="x"),
        Evidence(ticker="GM", fiscal_year=2025, item="1", quote="y"),
    ]
    question = q("c", qtype="compare", companies=["F", "GM"], years=[2025, 2025], evidence=ev)
    one_sided = score_question(question, [("F", 2025, "1")] * 8)
    both = score_question(question, [("F", 2025, "1")] * 4 + [("GM", 2025, "1")] * 4)
    assert one_sided["balanced"] is False and both["balanced"] is True
    m = aggregate([{"type": "compare", **one_sided}, {"type": "compare", **both}])
    assert m["comparison_balance"] == 0.5
    assert one_sided["evenness"] == 0.0 and both["evenness"] == 1.0
    skewed = score_question(question, [("F", 2025, "1")] * 6 + [("GM", 2025, "1")] * 2)
    assert skewed["evenness"] == round(2 / 6, 4)


def test_understanding_scores_refusals_and_filings():
    from eval.run_retrieval import score_understanding, understanding_metrics

    ev = [Evidence(ticker="TGT", fiscal_year=2026, item="1A", quote="x")]
    answerable = q("a", companies=["TGT"], years=[2026], evidence=ev)
    right = score_understanding(answerable, {"companies": ["TGT"], "targets": [["TGT", 2026]]})
    stale = score_understanding(answerable, {"companies": ["TGT"], "targets": [["TGT", 2025]]})
    refused = score_understanding(answerable, {"refuse": "off_topic"})
    assert right == {"refusal_ok": True, "companies_ok": True, "filings_ok": True}
    assert stale["filings_ok"] is False and refused["refusal_ok"] is False
    refusal = q("r", qtype="refuse", expected_refusal="investment_advice")
    assert score_understanding(refusal, {"refuse": "investment_advice"}) == {"refusal_ok": True}
    m = understanding_metrics([right, stale, refused])
    assert m["refusal_accuracy"] == round(2 / 3, 4) and m["filings_correct"] == round(1 / 3, 4)


def test_passage_hit_needs_the_gold_quote_itself():
    ev = [
        Evidence(
            ticker="WMT", fiscal_year=2025, item="7", quote="acquisition of VIZIO Holding Corp."
        )
    ]
    question = q("p", companies=["WMT"], years=[2025], evidence=ev)
    hits = [("WMT", 2025, "7")]
    found = score_question(
        question, hits, ["...completed the acquisition of\nVIZIO Holding Corp. for"]
    )
    missed = score_question(question, hits, ["Walmart's revenue grew in fiscal 2025."])
    assert found["passage_hit"] is True and missed["passage_hit"] is False
    assert missed["hit5"] is True  # the right section, but not the passage
