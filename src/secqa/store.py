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
