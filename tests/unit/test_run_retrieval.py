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
