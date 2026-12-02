import pytest
from eval.questions import Question
from eval.score import aggregate, phrase_present, score_answer

pytestmark = pytest.mark.unit


def q(**kw):
    return Question(**{"id": "x", "type": "single", "question": "q?", **kw})


def single(text, kind="single", reason=None):
    response = {"answer": text, "refusal_reason": reason} if kind != "refusal" else {
        "message": "no", "refusal_reason": reason}  # fmt: skip
    return {"kind": kind, "response": response}


@pytest.mark.parametrize(
    "phrase,text,expected",
    [
        ("Nestlé", "competes with Nestle and Danone", True),
        ("2.6 percent", "comparable sales fell 2.6%", True),
        ("$32.2 billion", "revenue rose $32,200 million", True),
        ("down 6%", "NIKE Direct was down 6 percent", True),
        ("down 6%", "NIKE Direct was up 6%", False),
        ("$46.4 billion", "revenue was $46.3 billion", False),
        ("Vietnam", "mostly China", False),
    ],
)
def test_phrase_matching(phrase, text, expected):
    assert phrase_present(phrase, text) is expected


def test_single_correctness_needs_all_and_one_of_any():
    question = q(must_contain_all=["VIZIO"], must_contain_any=["$1.9 billion", "net cash"])
    assert score_answer(question, single("It bought VIZIO for $1.9 billion [1]."))["correct"]
    assert not score_answer(question, single("It bought a TV maker for $1.9 billion [1]."))[
        "correct"
    ]


def test_numeric_exact_match_and_stale_figures():
    question = q(type="numeric", gold_numbers=["$46.4 billion"])
    assert score_answer(question, single("Revenues were $46,400 million [1]."))["numeric_ok"]
    stale = score_answer(question, single("Revenues were $46.3 billion [1]."))
    assert not stale["numeric_ok"] and not stale["correct"]


def test_comparison_phrases_are_checked_in_each_companys_column():
    question = q(type="compare", must_contain_any={"F": ["$3 billion"], "GM": ["$3.1 billion"]})
    record = {
        "kind": "compare",
        "response": {
            "summary": "Both pay tariffs.",
            "rows": [{"topic": "Tariffs", "cells": {
                "F": {"text": "About $3.1 billion [1]."}, "GM": {"text": "Also large [2]."}}}],
        },
    }  # fmt: skip
    assert not score_answer(question, record)["correct"]  # GM's figure sits in Ford's column


def test_refusals():
    refuse = q(type="refuse", expected_refusal="investment_advice")
    assert score_answer(refuse, single("", "refusal", "investment_advice")) == {"refusal_ok": True}
    assert score_answer(refuse, single("", "refusal", "off_topic")) == {"refusal_ok": False}
    answerable = q(must_contain_any=["x"])
    wrongly = score_answer(answerable, single("", "refusal", "not_in_filings"))
    assert wrongly == {"refusal_ok": False, "correct": False}


def test_aggregate():
    base = {"model_calls": 1, "attempts": 1, "unsupported_number": False, "latency_ms": 100,
            "input_tokens": 90, "output_tokens": 10}  # fmt: skip
    records = [
        {**base, "type": "single", "refusal_ok": True, "correct": True},
        {
            **base,
            "type": "numeric",
            "refusal_ok": True,
            "correct": False,
            "numeric_ok": False,
            "unsupported_number": True,
            "attempts": 2,
            "latency_ms": 300,
        },  # fmt: skip
        {**base, "type": "refuse", "refusal_ok": True, "model_calls": 0},
    ]
    m = aggregate(records)
    assert m["answer_correctness"] == 0.5 and m["numeric_exact_match"] == 0.0
    assert m["refusal_accuracy"] == 1.0 and m["unsupported_number_rate"] == 0.5
    assert m["retried"] == 1 and m["latency_ms"] == {"mean": 200.0, "p95": 300}
    assert m["by_type"]["refuse"] == {"n": 1, "refusal_accuracy": 1.0}
