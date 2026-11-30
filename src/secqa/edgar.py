"""A polite SEC EDGAR client, following https://www.sec.gov/search-filings/edgar-search-assistance/
accessing-edgar-data (read 2026-11-30): declare who you are in the User-Agent, stay under the
10 requests/second maximum, and accept gzip.

- Every request carries ``SEC_USER_AGENT`` ("Name email"); the client refuses to start without it.
- One rate limiter (5 requests/second, half the SEC maximum) is shared by the whole process.
- 429 and 5xx responses are retried with exponential backoff, honouring ``Retry-After``, at most
  5 tries in total. Other errors fail at once.
- Every response is saved to disk and a saved file is never fetched again, so re-running a
  download makes zero requests. Never run downloads from the deployed server.
"""

from __future__ import annotations

import gzip
import threading
import time
import urllib.error
import urllib.request
import zlib
from collections.abc import Callable
from pathlib import Path

REQUESTS_PER_SECOND = 5
MAX_TRIES = 5

# transport(url, headers) -> (status, response headers, body)
Transport = Callable[[str, dict[str, str]], tuple[int, dict[str, str], bytes]]


class EdgarError(RuntimeError):
    """A request to the SEC failed (non-retryable status, or retries exhausted)."""


class MissingUserAgent(ValueError):
    """SEC_USER_AGENT is not set to "Name email"."""


class RateLimiter:
    """Spaces calls at least ``1 / rate`` seconds apart, across threads."""

    def __init__(
        self,
        rate: float = REQUESTS_PER_SECOND,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.interval = 1.0 / rate
        self._clock, self._sleep = clock, sleep
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            if now < self._next:
                self._sleep(self._next - now)
                now = self._next
            self._next = now + self.interval


SHARED_LIMITER = RateLimiter()  # one per process, used by every client unless a test injects one


def urllib_transport(url: str, headers: dict[str, str]) -> tuple[int, dict[str, str], bytes]:
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=60) as resp:  # noqa: S310 (sec.gov only)
            status, resp_headers, body = resp.status, dict(resp.headers), resp.read()
    except urllib.error.HTTPError as exc:
        status, resp_headers, body = exc.code, dict(exc.headers or {}), exc.read()
    encoding = {k.lower(): v for k, v in resp_headers.items()}.get("content-encoding", "")
    if "gzip" in encoding:
        body = gzip.decompress(body)
    elif "deflate" in encoding:
        body = zlib.decompress(body)
    return status, resp_headers, body


def _retry_after(headers: dict[str, str], attempt: int) -> float:
    value = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
    return float(value) if value.strip().isdigit() else float(2**attempt)


class EdgarClient:
    def __init__(
        self,
        user_agent: str,
        *,
        transport: Transport = urllib_transport,
        limiter: RateLimiter = SHARED_LIMITER,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if "@" not in (user_agent or "") or len(user_agent.split()) < 2:
            raise MissingUserAgent(
                'SEC_USER_AGENT must be your name and email, e.g. "Jane Doe jane@example.com"; '
                "the SEC requires it on every request"
            )
        self.headers = {"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"}
        self._transport, self._limiter, self._sleep = transport, limiter, sleep
        self.requests_made = 0

    def fetch(self, url: str, dest: Path, *, force: bool = False) -> bytes:
        """Return ``url``'s body, from ``dest`` if already saved, else from the SEC (then saved)."""
        if dest.exists() and not force:
            return dest.read_bytes()
        for attempt in range(MAX_TRIES):
            self._limiter.wait()
            self.requests_made += 1
            status, headers, body = self._transport(url, self.headers)
            if status == 200:
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(dest.suffix + ".part")
                tmp.write_bytes(body)
                tmp.replace(dest)  # never leave a half-written file that looks complete
                return body
            if status == 429 or status >= 500:
                if attempt < MAX_TRIES - 1:
                    self._sleep(_retry_after(headers, attempt))
                continue
            raise EdgarError(f"{url} -> HTTP {status}")
        raise EdgarError(f"{url} -> still failing after {MAX_TRIES} tries")
