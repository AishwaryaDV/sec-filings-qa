import numpy as np
import pytest

from secqa import store

pytestmark = pytest.mark.integration


def test_health_reports_pgvector(db_url):
    status = store.health(db_url)
    assert status["ok"] is True
    assert status["pgvector"]  # e.g. "0.8.7"


def test_health_never_raises_on_a_bad_url():
    status = store.health("postgresql://nobody:x@127.0.0.1:1/none")
    assert status["ok"] is False


def test_cosine_search_round_trip(db_url):
    # The search the retrieval layer will build on: nearest vector by cosine distance.
    with store.connect(db_url) as conn:
        conn.execute("CREATE TEMP TABLE t (id int, embedding vector(3))")
        rows = [(1, np.array([1.0, 0.0, 0.0])), (2, np.array([0.0, 1.0, 0.0]))]
        with conn.cursor() as cur:
            cur.executemany("INSERT INTO t VALUES (%s, %s)", rows)
        query = np.array([0.9, 0.1, 0.0])
        nearest = conn.execute(
            "SELECT id FROM t ORDER BY embedding <=> %s LIMIT 1", (query,)
        ).fetchone()
    assert nearest[0] == 1
