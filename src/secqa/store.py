"""Postgres access: connection, filings, chunks, answers, feedback and the daily caps.

retrieve.py is the only module that searches chunks; this one only stores them and reads them
back by id (for the evidence event and the source panel).
"""

from __future__ import annotations

import logging
from typing import Any

import psycopg
from pgvector.psycopg import register_vector

from secqa.config import Settings

logger = logging.getLogger("secqa.store")


def connect(database_url: str | None = None) -> psycopg.Connection:
    """Open a connection with pgvector enabled and its vector type registered."""
    conn = psycopg.connect(database_url or Settings().database_url, autocommit=True)
    conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
    register_vector(conn)
    # A filtered search through the HNSW index would otherwise stop after ef_search candidates
    # and could return fewer rows than asked for; strict_order keeps scanning, in exact order.
    try:
        conn.execute("SET hnsw.iterative_scan = strict_order")
    except psycopg.errors.UndefinedObject:  # pgvector older than 0.8: no iterative scans
        logger.warning("pgvector is older than 0.8; filtered vector search may return too few rows")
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


def requests_today(conn: psycopg.Connection, ip_hash: str) -> int:
    """How many counted questions this visitor asked today (UTC)."""
    (count,) = conn.execute(
        "SELECT count(*) FROM api_requests WHERE ip_hash = %s "
        "AND ts >= date_trunc('day', now() AT TIME ZONE 'UTC') AT TIME ZONE 'UTC'",
        (ip_hash,),
    ).fetchone()
    return count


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


# --- chunks and meta (brief: Storage). Syntax checked against the pgvector README 2026-11-30. ---

CHUNKS_SCHEMA = """
CREATE TABLE IF NOT EXISTS chunks (
  id SERIAL PRIMARY KEY,
  filing_id INT NOT NULL REFERENCES filings(id),
  company TEXT NOT NULL,
  ticker TEXT NOT NULL,
  fiscal_year INT NOT NULL,
  item TEXT NOT NULL,              -- '1', '1A', '1C', '3', '7', '7A'
  item_title TEXT NOT NULL,
  position INT NOT NULL,           -- order within the item
  heading TEXT,
  text TEXT NOT NULL,              -- includes the label line
  token_count INT NOT NULL,
  content_hash TEXT UNIQUE NOT NULL,
  embedding vector(384) NOT NULL,
  tsv tsvector GENERATED ALWAYS AS (to_tsvector('english', text)) STORED
);
CREATE INDEX IF NOT EXISTS chunks_filter ON chunks (ticker, fiscal_year, item);
CREATE INDEX IF NOT EXISTS chunks_tsv ON chunks USING gin (tsv);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""
# Built after the bulk insert, which pgvector's README recommends for speed.
VECTOR_INDEX = (
    "CREATE INDEX IF NOT EXISTS chunks_vec ON chunks USING hnsw (embedding vector_cosine_ops)"
)


def ensure_chunks(conn: psycopg.Connection) -> None:
    ensure_filings(conn)
    conn.execute(CHUNKS_SCHEMA)


def create_vector_index(conn: psycopg.Connection) -> None:
    conn.execute(VECTOR_INDEX)


def get_meta(conn: psycopg.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM meta WHERE key = %s", (key,)).fetchone()
    return row[0] if row else None


def set_meta(conn: psycopg.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO meta (key, value) VALUES (%s, %s) "
        "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        (key, value),
    )


def existing_hashes(conn: psycopg.Connection) -> set[str]:
    return {row[0] for row in conn.execute("SELECT content_hash FROM chunks")}


def insert_chunks(conn: psycopg.Connection, rows: list[tuple]) -> int:
    """Insert (filing_id, company, ticker, fiscal_year, item, item_title, position, heading, text,
    token_count, content_hash, embedding) rows; a hash already present is skipped."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (filing_id, company, ticker, fiscal_year, item, item_title,
                                position, heading, text, token_count, content_hash, embedding)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (content_hash) DO NOTHING
            """,
            rows,
        )
    return len(rows)


# --- answers and feedback (brief: Persistence) ----------------------------------------------

ANSWERS_SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
  id BIGSERIAL PRIMARY KEY,
  asked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  question TEXT NOT NULL,
  query JSONB NOT NULL,              -- what understand() detected
  evidence_ids INT[] NOT NULL,       -- the chunks sent to the model, in order
  response JSONB NOT NULL,           -- the validated answer, comparison or refusal
  backend TEXT,
  model TEXT,
  prompt_hash TEXT NOT NULL,
  latency_ms INT NOT NULL,
  input_tokens INT NOT NULL,
  output_tokens INT NOT NULL,
  cache_key TEXT                     -- normalised question + filters + prompt, for reuse
);
ALTER TABLE answers ADD COLUMN IF NOT EXISTS cache_key TEXT;
CREATE INDEX IF NOT EXISTS answers_cache_key ON answers (cache_key, id DESC);
CREATE TABLE IF NOT EXISTS feedback (
  id BIGSERIAL PRIMARY KEY,
  answer_id BIGINT NOT NULL REFERENCES answers(id) ON DELETE CASCADE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  helpful BOOLEAN NOT NULL,
  comment TEXT
);
"""


def ensure_answers(conn: psycopg.Connection) -> None:
    conn.execute(ANSWERS_SCHEMA)


def save_answer(conn: psycopg.Connection, result, cache_key: str | None = None) -> int:
    """Store an answer.AnswerResult; returns its id (the API hands it out for feedback)."""
    from psycopg.types.json import Jsonb

    row = conn.execute(
        """INSERT INTO answers (question, query, evidence_ids, response, backend, model,
               prompt_hash, latency_ms, input_tokens, output_tokens, cache_key)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
        (
            result.question,
            Jsonb(result.query.model_dump(mode="json")),
            [e.chunk_id for e in result.evidence],
            Jsonb(result.response),
            result.backend,
            result.model,
            result.prompt_hash,
            result.latency_ms,
            result.input_tokens,
            result.output_tokens,
            cache_key,
        ),
    ).fetchone()
    return row[0]


def cached_answer(conn: psycopg.Connection, cache_key: str) -> dict[str, Any] | None:
    """The newest stored answer for a cache key: id, query, evidence ids and response."""
    row = conn.execute(
        """SELECT id, query, evidence_ids, response FROM answers
           WHERE cache_key = %s ORDER BY id DESC LIMIT 1""",
        (cache_key,),
    ).fetchone()
    if not row:
        return None
    return {"id": row[0], "query": row[1], "evidence_ids": row[2], "response": row[3]}


def answer_exists(conn: psycopg.Connection, answer_id: int) -> bool:
    return conn.execute("SELECT 1 FROM answers WHERE id = %s", (answer_id,)).fetchone() is not None


def get_chunks(conn: psycopg.Connection, ids: list[int]) -> dict[int, dict[str, Any]]:
    """Chunks with their filing details, for the evidence event and the source panel."""
    rows = conn.execute(
        """SELECT c.id, c.ticker, c.company, c.fiscal_year, c.item, c.item_title, c.text,
                  f.period_end, f.url
           FROM chunks c JOIN filings f ON f.id = c.filing_id WHERE c.id = ANY(%s)""",
        (ids,),
    ).fetchall()
    out = {}
    for cid, ticker, company, year, item, title, text, period_end, url in rows:
        label, _, body = text.partition("\n")
        out[cid] = {
            "chunk_id": cid,
            "label": label,
            "ticker": ticker,
            "company": company,
            "fiscal_year": year,
            "item": item,
            "item_title": title,
            "period_end": period_end.isoformat(),
            "url": url,
            "text": body,
        }
    return out


def save_feedback(
    conn: psycopg.Connection, answer_id: int, helpful: bool, comment: str | None = None
) -> int:
    row = conn.execute(
        "INSERT INTO feedback (answer_id, helpful, comment) VALUES (%s, %s, %s) RETURNING id",
        (answer_id, helpful, comment),
    ).fetchone()
    return row[0]


def section_chunks(
    conn: psycopg.Connection, ticker: str, fiscal_year: int, item: str
) -> list[dict[str, Any]]:
    """One filing's item, chunk by chunk in order (for the MCP server's get_section)."""
    rows = conn.execute(
        """SELECT c.id, c.position, c.heading, c.text, c.token_count, f.url, f.period_end,
                  c.item_title
           FROM chunks c JOIN filings f ON f.id = c.filing_id
           WHERE c.ticker = %s AND c.fiscal_year = %s AND c.item = %s ORDER BY c.position""",
        (ticker, fiscal_year, item),
    ).fetchall()
    return [
        {
            "chunk_id": r[0],
            "position": r[1],
            "heading": r[2],
            "label": r[3].split("\n", 1)[0],
            "text": r[3].split("\n", 1)[1] if "\n" in r[3] else "",
            "url": r[5],
            "period_end": r[6].isoformat(),
            "item_title": r[7],
        }
        for r in rows
    ]
