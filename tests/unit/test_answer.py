import json
from datetime import date

import pytest

from secqa import answer
from secqa.companies import load_companies
from secqa.config import Settings
from secqa.llm_client import LLMClient, ToolCall, Usage
from secqa.retrieve import Evidence
from secqa.understand import FilingInfo, Query

pytestmark = pytest.mark.unit

COMPANIES = load_companies()
CATALOG = {
    t: [
        FilingInfo(ticker=t, company=t, fiscal_year=y, period_end=date(y, 12, 31), url="u")
        for y in (2025, 2024)
    ]
    for t in ("F", "GM", "WMT")
}


def ev(chunk_id, ticker, text):
    label = f"{ticker} 10-K, year ending Dec 31 2025, Item 7 MD&A"
    return Evidence(
        chunk_id=chunk_id,
        label=label,
        ticker=ticker,
        fiscal_year=2025,
        item="7",
        heading=None,
        text=f"{label}\n{text}",
        url="https://www.sec.gov/x",
        score=0.03,
        token_count=50,
    )


WMT_EVIDENCE = [
    ev(101, "WMT", "Our total revenues increased $32.2 billion or 4.7% for fiscal 2026."),
    ev(102, "WMT", "Total revenues were $713,163 million and $680,985 million."),
]
COMPARE_EVIDENCE = [
    ev(201, "F", "Ford's gross costs related to tariffs was about $3 billion."),
    ev(202, "GM", "Impacts to EBIT-adjusted from tariffs were $3.1 billion."),
]
SINGLE = Query(companies=["WMT"], targets=[("WMT", 2025)], intent="numeric")
COMPARE = Query(companies=["F", "GM"], targets=[("F", 2025), ("GM", 2025)], intent="compare")


class Scripted:
    """A backend that replays scripted replies: a dict (JSON answer) or a list of tool calls."""

    name = "fake"
    default_model = "fake-model"

    def __init__(self, *replies):
        self.replies = list(replies)
        self.seen = []

    def generate(self, model, messages, tools, response_schema, temperature):
        self.seen.append(messages)
        reply = self.replies.pop(0)
        usage = Usage(input_tokens=100, output_tokens=20)
        if isinstance(reply, list):
            return None, reply, usage
        return (reply if isinstance(reply, str) else json.dumps(reply)), [], usage


def client(tmp_path, backend):
    settings = Settings(llm_mode="live", llm_calls_db=str(tmp_path / "calls.sqlite"))
    return LLMClient(settings, cache_dir=tmp_path / "cache", backend=backend)


def single(text, citations, answerable=True, reason=None):
    return {
        "answerable": answerable,
        "answer": text,
        "citations": citations,
        "refusal_reason": reason,
    }


def run_single(tmp_path, *replies, evidence=WMT_EVIDENCE):
    backend = Scripted(*replies)
    result = answer.generate_answer(
        client(tmp_path, backend), "How much did Walmart's revenue grow?", SINGLE, evidence,
        CATALOG, COMPANIES,
    )  # fmt: skip
    return result, backend


# --- single answers -----------------------------------------------------------------------


def test_a_valid_answer_maps_evidence_numbers_to_chunk_ids(tmp_path):
    result, backend = run_single(tmp_path, single("Revenue grew $32.2 billion, or 4.7% [1].", [1]))
    assert result.kind == "single" and result.attempts == 1 and result.errors == [[]]
    assert result.response["citations"] == [{"n": 1, "chunk_id": 101}]
    assert result.model_calls == 1 and result.input_tokens == 100
    user = backend.seen[0][1]["content"]
    assert "[E1] WMT 10-K" in user and "[E2] WMT 10-K" in user


def test_a_citation_outside_the_evidence_is_retried(tmp_path):
    result, backend = run_single(
        tmp_path,
        single("Revenue grew 4.7% [3].", [3]),
        single("Revenue grew 4.7% [1].", [1]),
    )
    assert result.kind == "single" and result.attempts == 2
    assert "evidence [3] was not retrieved" in result.errors[0][0]
    assert "failed these checks" in backend.seen[1][-1]["content"]


def test_an_answer_without_citations_fails(tmp_path):
    result, _ = run_single(tmp_path, single("Revenue grew.", []), single("Revenue grew.", []))
    assert result.kind == "refusal" and result.refusal_reason == "not_in_filings"
    assert "at least one citation" in result.errors[0][0]


def test_an_injected_unsupported_number_is_caught_and_twice_means_refusal(tmp_path):
    bad = single("Revenue grew $40 billion [1].", [1])
    result, _ = run_single(tmp_path, bad, bad)
    assert result.unsupported_number and result.kind == "refusal"
    assert result.errors[0][0].startswith(
        "unsupported_number: '$40 billion' is not in evidence [1]"
    )
    assert result.response["message"] == answer.REFUSAL_TEXT["not_in_filings"]
    assert result.response["searched"] == [WMT_EVIDENCE[0].label]


def test_a_number_must_be_in_the_chunk_its_statement_cites(tmp_path):
    # $713,163 million is in E2, but this statement cites E1 only.
    result, _ = run_single(
        tmp_path,
        single("Revenue was $713,163 million [1].", [1]),
        single("Revenue was $713,163 million [2].", [2]),
    )
    assert result.kind == "single" and result.unsupported_number and result.attempts == 2


def test_number_formats_are_normalised(tmp_path):
    result, _ = run_single(tmp_path, single("Revenue grew by $32,200 million [1].", [1]))
    assert result.kind == "single" and result.errors == [[]]


def test_schema_violation_is_retried(tmp_path):
    result, _ = run_single(tmp_path, {"answer": "no flags"}, single("Grew 4.7% [1].", [1]))
    assert result.kind == "single" and "schema" in result.errors[0][0]


def test_a_retry_never_sends_an_empty_assistant_message(tmp_path):
    # A schema violation is raised by the client, so there is no reply text to send back.
    result, backend = run_single(tmp_path, {"answer": "no flags"}, single("Grew 4.7% [1].", [1]))
    retry = backend.seen[1]
    assert result.attempts == 2
    assert all(m["content"] for m in retry if m["role"] == "assistant")
    assert [m["role"] for m in retry] == ["system", "user", "user"]
    assert "failed these checks" in retry[-1]["content"]


def test_reply_that_is_not_json_is_retried(tmp_path):
    result, _ = run_single(tmp_path, "Sure! Revenue grew.", single("Grew 4.7% [1].", [1]))
    assert result.kind == "single" and "schema" in result.errors[0][0]  # the client checks it


def test_the_model_can_decline_with_a_reason_and_code_writes_the_sentence(tmp_path):
    result, _ = run_single(tmp_path, single("", [], answerable=False, reason="not_in_filings"))
    assert result.kind == "refusal" and result.refusal_reason == "not_in_filings"
    assert result.response["message"] == answer.REFUSAL_TEXT["not_in_filings"]


# --- the calculator -----------------------------------------------------------------------


def calc_call(op, a, b, id_="t1"):
    return [ToolCall(id=id_, name="calculate", arguments={"op": op, "a": a, "b": b})]


def test_calculator_result_is_accepted_and_shown_with_its_formula(tmp_path):
    result, backend = run_single(
        tmp_path,
        calc_call("pct_change", 680985, 713163),
        single("Revenue rose from $680,985 million to $713,163 million [2], about 4.73% [2].", [2]),
    )
    assert result.kind == "single" and result.errors == [[]]
    assert result.response["calculations"][0]["result"] == "4.7252"
    assert "680985" in result.response["calculations"][0]["formula"]
    tool_turn = backend.seen[1][-1]["content"][0]
    assert tool_turn["type"] == "tool_result" and "4.7252" in tool_turn["content"]


def test_zero_denominator_is_reported_back_to_the_model(tmp_path):
    result, backend = run_single(
        tmp_path, calc_call("ratio", 5, 0), single("Revenue grew 4.7% [1].", [1])
    )
    assert "zero" in backend.seen[1][-1]["content"][0]["content"]
    assert result.kind == "single" and result.calculations == []


def test_calculator_inputs_must_come_from_the_evidence(tmp_path):
    reply = single("The change was 25% [1].", [1])
    result, _ = run_single(tmp_path, calc_call("pct_change", 100, 125), reply,
                           calc_call("pct_change", 100, 125, "t2"), reply)  # fmt: skip
    assert result.kind == "refusal"
    assert any("calculate input 100" in e for e in result.errors[0])


# --- comparisons --------------------------------------------------------------------------


def compare_reply(f_text, f_ev, gm_text, gm_ev, summary="Both report tariff costs."):
    return {
        "answerable": True,
        "summary": summary,
        "rows": [
            {
                "topic": "Tariffs",
                "cells": {
                    "F": {"text": f_text, "evidence": f_ev},
                    "GM": {"text": gm_text, "evidence": gm_ev},
                },
            }
        ],
        "refusal_reason": None,
    }


def run_compare(tmp_path, *replies):
    backend = Scripted(*replies)
    llm = client(tmp_path, backend)
    return answer.generate_answer(
        llm, "Tariffs at Ford vs GM?", COMPARE, COMPARE_EVIDENCE, CATALOG, COMPANIES
    ), backend


def test_comparison_contract(tmp_path):
    result, backend = run_compare(
        tmp_path, compare_reply("About $3 billion [1].", [1], "$3.1 billion [2].", [2])
    )
    assert result.kind == "compare"
    cells = result.response["rows"][0]["cells"]
    assert cells["F"]["chunk_ids"] == [201] and cells["GM"]["chunk_ids"] == [202]
    assert "one column per company: F (Ford), GM (General Motors)" in backend.seen[0][1]["content"]
    assert result.company_text("GM") == "$3.1 billion [2]."


def test_comparison_cells_need_citations_from_their_own_company(tmp_path):
    result, _ = run_compare(
        tmp_path,
        compare_reply("About $3 billion.", [], "$3.1 billion [1].", [1]),
        compare_reply("About $3 billion [1].", [1], "$3.1 billion [2].", [2]),
    )
    first = result.errors[0]
    assert any("F: a cell needs at least one citation" in e for e in first)
    assert any("GM: cites another company's evidence" in e for e in first)
    assert result.kind == "compare" and result.attempts == 2


def test_comparison_schema_requires_every_company():
    schema = answer.compare_schema(["F", "GM"])
    cells = schema["properties"]["rows"]["items"]["properties"]["cells"]
    assert cells["required"] == ["F", "GM"] and cells["additionalProperties"] is False


def test_comparison_summary_numbers_are_checked(tmp_path):
    bad = compare_reply("About $3 billion [1].", [1], "$3.1 billion [2].", [2], "Total $9 billion.")
    result, _ = run_compare(tmp_path, bad, bad)
    assert result.unsupported_number and result.kind == "refusal"


# --- refusals: all six reasons are reachable ----------------------------------------------


class NoModel:
    name = "none"
    default_model = "none"

    def generate(self, *args, **kwargs):
        raise AssertionError("a refusal decided in code must not call the model")


@pytest.mark.parametrize(
    "question,reason",
    [
        ("Tell me about Tesla's risks", "company_not_indexed"),
        ("What was Walmart's revenue in fiscal 2019?", "year_not_indexed"),
        ("What will Ford's revenue be in 2030?", "forward_looking"),
        ("Should I buy Ford stock?", "investment_advice"),
        ("What's a good recipe for banana bread?", "off_topic"),
    ],
)
def test_refusals_decided_before_any_model_call(tmp_path, question, reason):
    result = answer.answer_question(
        question, None, None, client(tmp_path, NoModel()), CATALOG, companies=COMPANIES
    )
    assert result.kind == "refusal" and result.refusal_reason == reason
    assert result.model_calls == 0


def test_refusal_sentences_are_written_in_code():
    q = Query(companies=["WMT"])
    year = answer.refusal("q", q, "year_not_indexed", CATALOG, COMPANIES)
    assert (
        year.response["message"]
        == "For that company I have these fiscal years: Walmart: FY2024, FY2025."
    )
    company = answer.refusal("q", Query(), "company_not_indexed", CATALOG, COMPANIES)
    assert company.response["message"].startswith("I only have these companies: Apple, Microsoft")


def test_not_in_filings_comes_from_the_model(tmp_path):
    result, _ = run_single(tmp_path, single("", [], answerable=False, reason="not_in_filings"))
    assert result.refusal_reason == "not_in_filings"


def test_understanding_fallback_asks_the_model_for_companies(tmp_path):
    backend = Scripted({"companies": ["WMT"]})
    fallback = answer.model_fallback(client(tmp_path, backend), COMPANIES)
    assert fallback("the biggest US retailer's tariffs").companies == ["WMT"]
    assert "WMT: Walmart Inc." in backend.seen[0][0]["content"]


def test_an_unmarked_sentence_is_checked_against_the_listed_citations(tmp_path):
    result, _ = run_single(tmp_path, single("Revenue grew 4.7%. It was a good year [1].", [1]))
    assert result.kind == "single" and result.errors == [[]]
    nothing, _ = run_single(
        tmp_path / "b", single("Revenue grew 9%.", []), single("Revenue grew 9%.", [])
    )
    assert any("no citation" in e for e in nothing.errors[0])


def test_a_figure_from_a_table_in_millions_matches_its_written_form(tmp_path):
    result, _ = run_single(tmp_path, single("Total revenues were $713,163 million [2].", [2]))
    table = [ev(103, "WMT", "(Amounts in millions)\nTotal revenues | 713,163 | 680,985")]
    from_table, _ = run_single(
        tmp_path / "b", single("Total revenues were $713,163 million [1].", [1]), evidence=table
    )
    assert result.errors == [[]] and from_table.errors == [[]]


def test_a_table_figure_only_takes_the_unit_its_table_declares(tmp_path):
    undeclared = [ev(104, "WMT", "Total revenues | 713,163 | 680,985")]
    declared = [ev(105, "WMT", "(Amounts in millions)\nTotal revenues | 713,163 | 680,985")]
    in_millions = single("Total revenues were $713,163 million [1].", [1])
    billions = single("Total revenues were $713,163 billion [1].", [1])  # 1,000 times off
    for evidence, cache in ((undeclared, "u"), (declared, "d")):
        result, _ = run_single(tmp_path / cache, billions, billions, evidence=evidence)
        assert result.unsupported_number and result.kind == "refusal"
    default, _ = run_single(tmp_path / "n", in_millions, evidence=undeclared)
    assert default.kind == "single"  # no unit stated: millions, the usual 10-K table unit
    in_thousands = [ev(106, "WMT", "(in thousands)\nTotal revenues | 713,163 | 680,985")]
    wrong, _ = run_single(tmp_path / "t", in_millions, in_millions, evidence=in_thousands)
    assert wrong.kind == "refusal"  # the table says thousands


def test_a_bracketed_year_is_not_a_citation(tmp_path):
    result, _ = run_single(tmp_path, single("Revenue grew 4.7% in fiscal [2026] [1].", [1]))
    assert result.kind == "single" and result.errors == [[]]
