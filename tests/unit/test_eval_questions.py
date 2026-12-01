import pytest
from eval.build_questions import assign_splits
from eval.questions import SPLIT_COUNTS, Evidence, Question, check

pytestmark = pytest.mark.unit


def q(id_, qtype="single", **kw):
    base = dict(id=id_, type=qtype, question="q?", companies=["TGT"], years=[2026])
    return Question(**{**base, **kw})


def test_split_is_fixed_by_seed_and_keeps_existing_assignments():
    questions = [q(f"s{i}") for i in range(25)]
    assign_splits(questions, {})
    first = {x.id: x.split for x in questions}
    assert sum(x.split == "tune" for x in questions) == SPLIT_COUNTS["single"][0]
    again = [q(f"s{i}") for i in range(25)]
    assign_splits(again, {})
    assert {x.id: x.split for x in again} == first  # same seed, same split
    kept = [q("s0")]
    existing = {"s0": q("s0", split="holdout", verified=True)}
    assign_splits(kept, existing)
    assert kept[0].split == "holdout" and kept[0].verified is True


def test_check_catches_a_quote_that_is_not_in_the_filing(tmp_path):
    import json

    (tmp_path / "TGT").mkdir()
    (tmp_path / "TGT" / "a.json").write_text(
        json.dumps(
            {"fiscal_year": 2026, "items": {"1A": {"text": "Supply chain disruption hurts."}}}
        )
    )
    good = Evidence(ticker="TGT", fiscal_year=2026, item="1A", quote="Supply chain disruption")
    bad = Evidence(ticker="TGT", fiscal_year=2026, item="1A", quote="made up sentence")
    ok = q("a", evidence=[good], must_contain_any=["supply chain"])
    wrong = q("b", evidence=[bad], gold_numbers=["$5 billion"])
    problems = check([ok, wrong], tmp_path)
    assert not [p for p in problems if p.startswith("a:")]
    assert any("b: quote not found" in p for p in problems)
    assert any("b: gold number" in p for p in problems)
