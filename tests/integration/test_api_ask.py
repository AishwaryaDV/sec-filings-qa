"""API tests with a fake model (brief: API Tests): refusal path, single answer, comparison, 429
on the 21st call, validation failure falling back to not_in_filings, plus the cache and the
other endpoints. The database is real (caps, answers, feedback); search is faked."""

import json
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from secqa import api, store
from secqa import retrieve as retrieval
from secqa import understand as understanding
from secqa.config import Settings
from secqa.llm_client import LLMClient, Usage
from secqa.retrieve import Evidence, Retrieval
from secqa.understand import FilingInfo

pytestmark = pytest.mark.integration

CATALOG = {
    t: [
        FilingInfo(ticker=t, company=t, fiscal_year=y, period_end=date(y, 12, 31), url="u")
        for y in (2025, 2024)
    ]
    for t in ("WMT", "F", "GM")
}
CHUNKS = {
    9101: (
        "WMT",
        "Walmart 10-K, year ending Dec 31 2025, Item 7",
        "Revenues increased $32.2 billion.",
    ),
    9102: (
        "F",
        "Ford 10-K, year ending Dec 31 2025, Item 7",
        "Tariff costs were about $3 billion.",
    ),
    9103: ("GM", "GM 10-K, year ending Dec 31 2025, Item 7", "Tariff impacts were $3.1 billion."),
}


def evidence(ids):
    return [
        Evidence(
            chunk_id=i,
            label=CHUNKS[i][1],
            ticker=CHUNKS[i][0],
            fiscal_year=2025,
            item="7",
            heading=None,
            text=f"{CHUNKS[i][1]}\n{CHUNKS[i][2]}",
            url="https://www.sec.gov/x",
            score=0.03,
            token_count=20,
        )  # fmt: skip
        for i in ids
    ]


class Scripted:
    name = "fake"
    default_model = "fake-model"

    def __init__(self):
        self.replies = []
        self.calls = 0

    def generate(self, model, messages, tools, response_schema, temperature):
        self.calls += 1
        reply = self.replies.pop(0)
        return json.dumps(reply), [], Usage(input_tokens=10, output_tokens=5)


class FakeEmbedder:
    def embed_query(self, question):
        return [0.0] * 384


@pytest.fixture
def setup(db_url, tmp_path, monkeypatch):
    backend = Scripted()
    settings = Settings(
        _env_file=None,
        database_url=db_url,
        llm_mode="live",
        llm_calls_db=str(tmp_path / "calls.sqlite"),
        trusted_proxies="testclient",
        visitor_daily_cap=20,
        global_daily_cap=10_000,
        daily_llm_budget=10_000,
    )
    services = api.Services(settings)
    services._embedder = FakeEmbedder()
    services._llm = LLMClient(settings, cache_dir=tmp_path / "cache", backend=backend)
    monkeypatch.setattr(understanding, "load_catalog", lambda conn: CATALOG)

    def fake_retrieve(conn, query, question, qvec, cfg=None, drop_words=None):
        ids = [i for i in CHUNKS if CHUNKS[i][0] in query.companies]
        return Retrieval(evidence=evidence(ids), notes=[])

    monkeypatch.setattr(retrieval, "retrieve", fake_retrieve)
    monkeypatch.setattr(
        store,
        "get_chunks",
        lambda conn, ids: {
            i: {
                "chunk_id": i,
                "label": CHUNKS[i][1],
                "ticker": CHUNKS[i][0],
                "item": "7",
                "text": CHUNKS[i][2],
                "url": "https://www.sec.gov/x",
            }  # fmt: skip
            for i in ids
            if i in CHUNKS
        },
    )
    client = TestClient(api.create_app(settings, services))
    ip = f"10.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}.{uuid.uuid4().int % 250}"
    yield client, backend, {"x-forwarded-for": ip}
    with store.connect(db_url) as conn:
        conn.execute("DELETE FROM answers WHERE question LIKE 'TEST-API%'")


def ask(client, headers, question, **body):
    r = client.post("/api/ask", json={"question": question, **body}, headers=headers)
    if r.status_code != 200:
        return r.status_code, r.json()
    events = []
    for block in r.text.strip().split("\n\n"):
        name = block.split("\n")[0].removeprefix("event: ")
        events.append((name, json.loads(block.split("data: ", 1)[1])))
    return 200, events


def single(text, cites):
    return {"answerable": True, "answer": text, "citations": cites, "refusal_reason": None}


def test_refusal_is_free_and_needs_no_model(setup):
    client, backend, headers = setup
    status, events = ask(client, headers, "TEST-API Should I buy Ford stock?")
    assert status == 200 and [e for e, _ in events] == ["understanding", "final"]
    final = events[1][1]
    assert final["response"]["refusal_reason"] == "investment_advice"
    assert final["answer_id"] and backend.calls == 0


def test_single_answer_streams_understanding_evidence_final(setup):
    client, backend, headers = setup
    backend.replies = [single("Revenues increased $32.2 billion [1].", [1])]
    status, events = ask(client, headers, "TEST-API How did Walmart's revenue change?")
    assert [e for e, _ in events] == ["understanding", "evidence", "final"]
    understood, found, final = (d for _, d in events)
    assert (
        understood["companies"] == ["WMT"]
        and understood["periods"][0]["period_end"] == "2025-12-31"
    )
    assert found["items"][0] == {
        "n": 1,
        "chunk_id": 9101,
        "label": CHUNKS[9101][1],
        "ticker": "WMT",
        "item": "7",
    }
    assert final["response"]["citations"] == [{"n": 1, "chunk_id": 9101}]


def test_a_repeated_question_is_served_from_the_store_for_free(setup):
    client, backend, headers = setup
    backend.replies = [single("Revenues increased $32.2 billion [1].", [1])]
    _, first = ask(client, headers, "TEST-API What did Walmart's revenue do?")
    _, again = ask(client, headers, "test-api   what did walmart's revenue do")
    assert backend.calls == 1
    assert again[-1][1]["answer_id"] == first[-1][1]["answer_id"]


def test_comparison(setup):
    client, backend, headers = setup
    backend.replies = [{
        "answerable": True, "summary": "Both pay tariffs.", "refusal_reason": None,
        "rows": [{"topic": "Tariffs", "cells": {
            "F": {"text": "About $3 billion [1].", "evidence": [1]},
            "GM": {"text": "$3.1 billion [2].", "evidence": [2]}}}],
    }]  # fmt: skip
    _, events = ask(client, headers, "TEST-API Compare Ford and GM on tariffs")
    final = events[-1][1]["response"]
    assert final["rows"][0]["cells"]["GM"]["chunk_ids"] == [9103]
    assert events[0][1]["intent"] == "compare"


def test_validation_failure_falls_back_to_not_in_filings(setup):
    client, backend, headers = setup
    bad = single("Revenues increased $99 billion [1].", [1])
    backend.replies = [bad, bad]
    _, events = ask(client, headers, "TEST-API Did Walmart's revenue rise?")
    response = events[-1][1]["response"]
    assert response["refusal_reason"] == "not_in_filings" and backend.calls == 2

    # The failure may be a one-off: asking again calls the model again instead of serving
    # the stored refusal.
    backend.replies = [single("Revenues increased $32.2 billion [1].", [1])]
    _, again = ask(client, headers, "TEST-API Did Walmart's revenue rise?")
    assert backend.calls == 3 and again[-1][1]["response"]["citations"]


def test_the_21st_question_gets_429(setup):
    client, backend, headers = setup
    backend.replies = [single("Revenues increased $32.2 billion [1].", [1])] * 20
    for i in range(20):
        status, _ = ask(client, headers, f"TEST-API Walmart revenue question {i}?")
        assert status == 200
    assert client.get("/api/quota", headers=headers).json() == {"left": 0, "cap": 20}
    status, body = ask(client, headers, "TEST-API Walmart revenue question 21?")
    assert status == 429 and body == {"message": api.LIMIT_MESSAGE, "examples_url": "/api/examples"}
    status, _ = ask(client, headers, "TEST-API Should I buy Walmart stock?")
    assert status == 200  # refusals decided in code still work


def test_bad_requests(setup):
    client, _, headers = setup
    status, _ = ask(client, headers, "x" * 501)
    assert status == 422
    status, body = ask(client, headers, "TEST-API revenue?", companies=["TSLA"])
    assert status == 422 and "TSLA" in body["detail"]


def test_filter_chips_override_and_say_so(setup):
    client, backend, headers = setup
    backend.replies = [single("Tariff costs were about $3 billion [1].", [1])]
    _, events = ask(client, headers, "TEST-API What about tariffs at Walmart?", companies=["F"])
    assert events[0][1]["companies"] == ["F"] and "override" in events[0][1]["line"]


def test_feedback(setup):
    client, _, headers = setup
    _, events = ask(client, headers, "TEST-API Should I sell Ford stock?")
    answer_id = events[-1][1]["answer_id"]
    ok = client.post("/api/feedback", json={"answer_id": answer_id, "rating": "down", "note": "hm"})
    assert ok.status_code == 200 and ok.json()["ok"]
    missing = client.post("/api/feedback", json={"answer_id": 10**12, "rating": "up"})
    assert missing.status_code == 404
    bad = client.post("/api/feedback", json={"answer_id": answer_id, "rating": "meh"})
    assert bad.status_code == 422


def test_companies_examples_chunks_and_eval(setup):
    client, _, _ = setup
    companies = client.get("/api/companies").json()["companies"]
    walmart = next(c for c in companies if c["ticker"] == "WMT")
    assert walmart["years"][0] == {"fiscal_year": 2025, "period_end": "2025-12-31"}
    assert len(client.get("/api/examples").json()["examples"]) == len(api.EXAMPLES)
    assert client.get("/api/chunks/9101").json()["text"] == CHUNKS[9101][2]
    assert client.get("/api/chunks/1").status_code == 404
    latest = client.get("/api/eval/latest").json()
    assert latest["answers"]["metrics"]["answer_correctness"] > 0


def test_period_filter(setup):
    client, backend, headers = setup
    backend.replies = [single("Revenues increased $32.2 billion [1].", [1])]
    _, events = ask(client, headers, "TEST-API Walmart revenue", period="previous")
    assert events[0][1]["periods"][0]["fiscal_year"] == 2024
