from datetime import date

import pytest

from secqa import store
from secqa.filings import Filing

pytestmark = pytest.mark.integration


def filing(**over):
    base = dict(
        company="Target Corporation",
        ticker="TGT",
        cik="0000027419",
        form="10-K",
        accession="TEST-0000027419-26-000016",
        period_end=date(2026, 1, 31),
        filed_on=date(2026, 3, 11),
        primary_document="tgt-20260131.htm",
        raw_path="data/raw/TGT/x.htm",
        sha256="a" * 64,
    )
    return Filing(**{**base, **over})


def test_upsert_is_idempotent_by_accession(db_url):
    with store.connect(db_url) as conn:
        store.ensure_filings(conn)
        conn.execute("DELETE FROM filings WHERE accession LIKE 'TEST-%'")
        first = store.upsert_filing(conn, filing())
        again = store.upsert_filing(conn, filing(sha256="b" * 64))
        rows = conn.execute(
            "SELECT fiscal_year, period_end, sha256, url FROM filings WHERE accession LIKE 'TEST-%'"
        ).fetchall()
        conn.execute("DELETE FROM filings WHERE accession LIKE 'TEST-%'")
    assert first == again and len(rows) == 1
    fiscal_year, period_end, sha, url = rows[0]
    assert fiscal_year == 2026 and period_end == date(2026, 1, 31)  # year of the period end
    assert sha == "b" * 64 and url.endswith("/tgt-20260131.htm")
