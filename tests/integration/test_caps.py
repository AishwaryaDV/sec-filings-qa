import threading

import pytest

from secqa import store

pytestmark = pytest.mark.integration


@pytest.fixture
def conn(db_url):
    with store.connect(db_url) as conn:
        store.ensure_api_requests(conn)
        conn.execute("TRUNCATE api_requests")
        yield conn
        conn.execute("TRUNCATE api_requests")


def test_visitor_cap(conn):
    results = [store.try_record_request(conn, "visitor-a", 2, 100) for _ in range(3)]
    assert results == [True, True, False]
    assert store.try_record_request(conn, "visitor-b", 2, 100) is True  # separate bucket


def test_global_cap(conn):
    assert store.try_record_request(conn, "a", 10, 2) is True
    assert store.try_record_request(conn, "b", 10, 2) is True
    assert store.try_record_request(conn, "c", 10, 2) is False


def test_old_rows_do_not_count_and_are_pruned(conn):
    conn.execute("INSERT INTO api_requests (ts, ip_hash) VALUES (now() - interval '3 days', 'a')")
    assert store.try_record_request(conn, "a", 1, 10) is True  # yesterday's row is not today's
    (left,) = conn.execute("SELECT count(*) FROM api_requests").fetchone()
    assert left == 1  # the 3-day-old row was pruned


def test_concurrent_requests_never_overshoot(db_url, conn):
    # 20 requests at once against a global cap of 5: exactly 5 may pass.
    outcomes = []

    def hit(i):
        with store.connect(db_url) as c:
            outcomes.append(store.try_record_request(c, f"ip{i}", 10, 5))

    threads = [threading.Thread(target=hit, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert outcomes.count(True) == 5
