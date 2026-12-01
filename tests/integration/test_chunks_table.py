from datetime import date

import numpy as np
import pytest

from secqa import store
from secqa.filings import Filing

pytestmark = pytest.mark.integration
PREFIX = "TESTCHUNK-"


@pytest.fixture
def conn(db_url):
    with store.connect(db_url) as conn:
        store.ensure_chunks(conn)
        conn.execute(f"DELETE FROM chunks WHERE content_hash LIKE '{PREFIX}%'")
        conn.execute("DELETE FROM filings WHERE accession = 'TEST-CHUNKS'")
        filing = Filing(
            company="Test Co",
            ticker="ZZZ",
            cik="0000000001",
            form="10-K",
            accession="TEST-CHUNKS",
            period_end=date(2025, 12, 31),
            filed_on=date(2026, 2, 1),
            primary_document="t.htm",
            raw_path="x",
            sha256="0" * 64,
        )
        fid = store.upsert_filing(conn, filing)
        yield conn, fid
        conn.execute(f"DELETE FROM chunks WHERE content_hash LIKE '{PREFIX}%'")
        conn.execute("DELETE FROM filings WHERE accession = 'TEST-CHUNKS'")


def vec(i):
    v = np.zeros(384, dtype=np.float32)
    v[i] = 1.0
    return v


def row(fid, n, text, v):
    return (fid, "Test Co", "ZZZ", 2025, "1A", "Risk Factors", n, None, text, 10, f"{PREFIX}{n}", v)


def test_insert_is_idempotent(conn):
    conn, fid = conn
    rows = [
        row(fid, 1, "Test Co 10-K. Supply chain disruption could hurt results.", vec(0)),
        row(fid, 2, "Test Co 10-K. Cybersecurity incidents could expose data.", vec(1)),
    ]
    store.insert_chunks(conn, rows)
    store.insert_chunks(conn, rows)  # second run: no new rows
    (n,) = conn.execute(
        f"SELECT count(*) FROM chunks WHERE content_hash LIKE '{PREFIX}%'"
    ).fetchone()
    assert n == 2
    store.create_vector_index(conn)  # safe to call again


def test_meta_round_trip(conn):
    conn, _ = conn
    store.set_meta(conn, "test_key", "one")
    store.set_meta(conn, "test_key", "two")
    assert store.get_meta(conn, "test_key") == "two"
    conn.execute("DELETE FROM meta WHERE key = 'test_key'")
