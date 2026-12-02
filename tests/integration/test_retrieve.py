from datetime import date

import numpy as np
import pytest

from secqa import retrieve, store
from secqa.config import RetrievalConfig
from secqa.filings import Filing
from secqa.understand import Query

pytestmark = pytest.mark.integration
PREFIX = "TESTRETRIEVE-"
ACCESSIONS = {"ZZA": "TEST-RA", "ZZB": "TEST-RB"}


def vec(i):
    v = np.zeros(384, dtype=np.float32)
    v[i] = 1.0
    return v


@pytest.fixture
def conn(db_url):
    with store.connect(db_url) as conn:
        store.ensure_chunks(conn)

        def clean():
            conn.execute(f"DELETE FROM chunks WHERE content_hash LIKE '{PREFIX}%'")
            conn.execute("DELETE FROM filings WHERE accession LIKE 'TEST-R_'")

        clean()
        rows = []
        n = 0
        # ZZA has many chunks close to the query (vector 0); ZZB has fewer, further away, so
        # a single combined search would return ZZA only.
        for ticker, closeness in (("ZZA", 0.9), ("ZZB", 0.5)):
            fid = store.upsert_filing(
                conn,
                Filing(
                    company=f"{ticker} Co",
                    ticker=ticker,
                    cik="0000000001",
                    form="10-K",
                    accession=ACCESSIONS[ticker],
                    period_end=date(2025, 12, 31),
                    filed_on=date(2026, 2, 1),
                    primary_document="t.htm",
                    raw_path="x",
                    sha256="0" * 64,
                ),
            )
            count = 8 if ticker == "ZZA" else 3
            for i in range(count):
                v = vec(1) * (1 - closeness) + vec(0) * closeness + vec(10 + n) * 0.01
                item = "1A" if i < 2 else "7"
                text = f"{ticker} Co 10-K label\nPassage {i} about widgets for {ticker}."
                rows.append(
                    (fid, f"{ticker} Co", ticker, 2025, item, "T", i, None, text, 100,
                     f"{PREFIX}{n}", v)
                )  # fmt: skip
                n += 1
        store.insert_chunks(conn, rows)
        yield conn
        clean()


def run(conn, query, **cfg):
    settings = RetrievalConfig(**{"k_single": 6, "k_per_company": 4, "relax_below": 3, **cfg})
    return retrieve.retrieve(
        conn, query, "zzzz", vec(0), settings, drop_words=set()
    )  # vectors only


def test_per_company_search_keeps_both_companies(conn):
    q = Query(companies=["ZZA", "ZZB"], targets=[("ZZA", 2025), ("ZZB", 2025)], intent="compare")
    per_company = run(conn, q).evidence
    assert {e.ticker for e in per_company} == {"ZZA", "ZZB"}
    assert sum(e.ticker == "ZZA" for e in per_company) == 4
    combined = run(conn, q, per_company=False, k_per_company=2).evidence
    assert {e.ticker for e in combined} == {"ZZA"}  # the crowding-out the brief warns about


def test_filters_limit_to_the_target_and_items(conn):
    q = Query(companies=["ZZB"], targets=[("ZZB", 2025)], items=["7"])
    found = run(conn, q, relax_below=1).evidence
    assert found and {(e.ticker, e.item) for e in found} == {("ZZB", "7")}
    assert found[0].label == "ZZB Co 10-K label" and found[0].url.startswith("https://www.sec.gov")


def test_item_filter_is_relaxed_when_it_finds_too_little(conn):
    q = Query(companies=["ZZB"], targets=[("ZZB", 2025)], items=["1A"])  # ZZB has 2 x 1A
    result = run(conn, q, relax_below=3)
    assert {e.item for e in result.evidence} == {"1A", "7"}
    assert result.notes == ["Item filter relaxed for ZZB FY2025"]


def test_evidence_fits_the_token_budget_and_keeps_each_targets_best(conn):
    q = Query(companies=["ZZA", "ZZB"], targets=[("ZZA", 2025), ("ZZB", 2025)], intent="compare")
    found = run(conn, q, max_evidence_tokens=250).evidence  # room for two 100-token chunks
    assert len(found) == 2 and {e.ticker for e in found} == {"ZZA", "ZZB"}
    scores = [e.score for e in found]
    assert scores == sorted(scores, reverse=True)
