import pytest

from secqa.edgar import (
    MAX_TRIES,
    EdgarClient,
    EdgarError,
    MissingUserAgent,
    RateLimiter,
)

pytestmark = pytest.mark.unit
UA = "Jane Doe jane@example.com"


class FakeClock:
    def __init__(self):
        self.now = 100.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds


class FakeTransport:
    """Replays queued (status, headers, body) responses and records every request."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers):
        self.calls.append((url, dict(headers)))
        return self.responses.pop(0)


def client(transport, clock=None):
    clock = clock or FakeClock()
    limiter = RateLimiter(rate=5, clock=clock.clock, sleep=clock.sleep)
    return EdgarClient(UA, transport=transport, limiter=limiter, sleep=clock.sleep), clock


def test_refuses_to_run_without_a_name_and_email():
    for bad in ("", "Jane Doe", "jane@example.com"):
        with pytest.raises(MissingUserAgent):
            EdgarClient(bad)


def test_sends_the_user_agent_and_gzip_header(tmp_path):
    transport = FakeTransport((200, {}, b"{}"))
    c, _ = client(transport)
    c.fetch("https://data.sec.gov/x.json", tmp_path / "x.json")
    headers = transport.calls[0][1]
    assert headers["User-Agent"] == UA and "gzip" in headers["Accept-Encoding"]


def test_rate_limiter_spaces_requests_five_per_second():
    clock = FakeClock()
    limiter = RateLimiter(rate=5, clock=clock.clock, sleep=clock.sleep)
    for _ in range(4):
        limiter.wait()
    assert clock.slept == pytest.approx([0.2, 0.2, 0.2])  # first call is immediate
    clock.now += 1.0  # after a pause, no waiting
    limiter.wait()
    assert len(clock.slept) == 3


def test_saved_files_are_never_fetched_again(tmp_path):
    transport = FakeTransport((200, {}, b"filing"))
    c, _ = client(transport)
    dest = tmp_path / "AAPL" / "x.htm"
    assert c.fetch("https://sec.gov/x.htm", dest) == b"filing"
    again, _ = client(FakeTransport())  # a second run with no responses queued
    assert again.fetch("https://sec.gov/x.htm", dest) == b"filing"
    assert again.requests_made == 0


def test_force_refetches(tmp_path):
    dest = tmp_path / "x"
    dest.write_bytes(b"old")
    c, _ = client(FakeTransport((200, {}, b"new")))
    assert c.fetch("u", dest, force=True) == b"new" and dest.read_bytes() == b"new"


def test_retries_429_honouring_retry_after_then_succeeds(tmp_path):
    transport = FakeTransport((429, {"Retry-After": "7"}, b""), (503, {}, b""), (200, {}, b"ok"))
    c, clock = client(transport)
    assert c.fetch("u", tmp_path / "x") == b"ok"
    assert 7.0 in clock.slept and 2.0 in clock.slept  # Retry-After, then backoff 2**1


def test_gives_up_after_five_tries(tmp_path):
    transport = FakeTransport(*[(500, {}, b"")] * MAX_TRIES)
    c, _ = client(transport)
    with pytest.raises(EdgarError, match="5 tries"):
        c.fetch("u", tmp_path / "x")
    assert len(transport.calls) == MAX_TRIES
    assert not (tmp_path / "x").exists()


def test_other_errors_fail_at_once(tmp_path):
    transport = FakeTransport((404, {}, b""))
    c, _ = client(transport)
    with pytest.raises(EdgarError, match="404"):
        c.fetch("u", tmp_path / "x")
    assert len(transport.calls) == 1
