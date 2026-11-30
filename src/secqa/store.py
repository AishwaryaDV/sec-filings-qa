"""Postgres access. retrieve.py is the only module that queries chunks; everything else that
needs the database goes through here.

Milestone 1 only connects, enables pgvector and checks health; the filings and chunks tables
arrive with the milestones that fill them.
"""

from __future__ import annotations

import psycopg
from pgvector.psycopg import register_vector

from secqa.config import Settings


def connect(database_url: str | None = None) -> psycopg.Connection:
    """Open a connection with pgvector enabled and its vector type registered."""
    conn = psycopg.connect(database_url or Settings().database_url, autocommit=True)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    return conn


def health(database_url: str | None = None) -> dict[str, str | bool]:
    """Whether the database answers and has pgvector, for /api/health. Never raises."""
    try:
        with connect(database_url) as conn:
            row = conn.execute(
                "SELECT extversion FROM pg_extension WHERE extname = 'vector'"
            ).fetchone()
        return {"ok": True, "pgvector": row[0] if row else ""}
    except psycopg.Error as exc:
        return {"ok": False, "error": type(exc).__name__}


# --- daily request caps (copied from Project A's /api/ask limiter, now on Postgres) ---

API_REQUESTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS api_requests (
  id BIGSERIAL PRIMARY KEY,
  ts TIMESTAMPTZ NOT NULL DEFAULT now(),
  ip_hash TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS api_requests_ts ON api_requests (ts);
"""
API_REQUESTS_RETENTION = "2 days"  # only today's rows matter; older ones are pruned


def ensure_api_requests(conn: psycopg.Connection) -> None:
    conn.execute(API_REQUESTS_SCHEMA)


def try_record_request(
    conn: psycopg.Connection, ip_hash: str, visitor_cap: int, global_cap: int
) -> bool:
    """Atomically check both daily caps and record one request. False means capped.

    The table lock serializes concurrent requests, so two of them cannot both read "under the
    cap" and overshoot it (Project A hardening finding H2). Days are UTC days.
    """
    with conn.transaction():
        conn.execute("LOCK TABLE api_requests IN SHARE ROW EXCLUSIVE MODE")
        today = "ts >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'"
        visitor, total = conn.execute(
            "SELECT count(*) FILTER (WHERE ip_hash = %s), count(*) "
            f"FROM api_requests WHERE {today}",
            (ip_hash,),
        ).fetchone()
        if visitor >= visitor_cap or total >= global_cap:
            return False
        conn.execute("INSERT INTO api_requests (ip_hash) VALUES (%s)", (ip_hash,))
        conn.execute(
            f"DELETE FROM api_requests WHERE ts < now() - interval '{API_REQUESTS_RETENTION}'"
        )
    return True


# --- filings (brief: EDGAR download and filings table) ---

FILINGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS filings (
  id SERIAL PRIMARY KEY,
  company TEXT NOT NULL,
  ticker TEXT NOT NULL,
  cik TEXT NOT NULL,
  form TEXT NOT NULL,
  fiscal_year INT NOT NULL,          -- year of period_end (see filings.py)
  period_end DATE NOT NULL,
  filed_on DATE NOT NULL,
  accession TEXT UNIQUE NOT NULL,
  url TEXT NOT NULL,                 -- canonical sec.gov link to the document
  raw_path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  indexed_at TIMESTAMPTZ
);
"""


def ensure_filings(conn: psycopg.Connection) -> None:
    conn.execute(FILINGS_SCHEMA)


def upsert_filing(conn: psycopg.Connection, filing) -> int:
    """Insert a filing row, or refresh it if the accession is already known; returns its id."""
    row = conn.execute(
        """
        INSERT INTO filings (company, ticker, cik, form, fiscal_year, period_end, filed_on,
                             accession, url, raw_path, sha256)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (accession) DO UPDATE SET
          url = EXCLUDED.url, raw_path = EXCLUDED.raw_path, sha256 = EXCLUDED.sha256
        RETURNING id
        """,
        (
            filing.company,
            filing.ticker,
            filing.cik,
            filing.form,
            filing.fiscal_year,
            filing.period_end,
            filing.filed_on,
            filing.accession,
            filing.url,
            filing.raw_path,
            filing.sha256,
        ),
    ).fetchone()
    return row[0]
