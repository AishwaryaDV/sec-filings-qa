from datetime import date

import numpy as np
import pytest

from secqa import retrieve, store
from secqa.filings import Filing

pytestmark = pytest.mark.integration
PREFIX = "TESTSEARCH-"


@pytest.fixture
def conn(db_url):
    with store.connect(db_url) as conn:
        store.ensure_chunks(conn)
        conn.execute(f"DELETE FROM chunks WHERE content_hash LIKE '{PREFIX}%'")
        conn.execute("DELETE FROM filings WHERE accession = 'TEST-SEARCH'")
        filing = Filing(
            company="Test Co",
            ticker="ZZZ",
            cik="0000000001",
            form="10-K",
            accession="TEST-SEARCH",
            period_end=date(2025, 12, 31),
            filed_on=date(2026, 2, 1),
            primary_document="t.htm",
            raw_path="x",
            sha256="0" * 64,
        )
        fid = store.upsert_filing(conn, filing)
        yield conn, fid
        conn.execute(f"DELETE FROM chunks WHERE content_hash LIKE '{PREFIX}%'")
        conn.execute("DELETE FROM filings WHERE accession = 'TEST-SEARCH'")


def vec(i):
    v = np.zeros(384, dtype=np.float32)
    v[i] = 1.0
    return v


def row(fid, n, text, v):
    return (fid, "Test Co", "ZZZ", 2025, "1A", "Risk Factors", n, None, text, 10, f"{PREFIX}{n}", v)


def test_search_finds_by_meaning_and_by_keyword(conn):
    conn, fid = conn
    store.insert_chunks(
        conn,
        [
            row(fid, 1, "Test Co 10-K. Supply chain disruption could hurt results.", vec(0)),
            row(fid, 2, "Test Co 10-K. Cybersecurity incidents could expose data.", vec(1)),
        ],
    )
    by_meaning = retrieve.search(conn, vec(1), "zzzz", ticker="ZZZ", k=1)
    assert "Cybersecurity" in by_meaning[0].text
    by_keyword = retrieve.search(conn, vec(5), "supply chain", ticker="ZZZ", k=1)
    assert "Supply chain" in by_keyword[0].text
