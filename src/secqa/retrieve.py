"""Search over the chunks: the only module that queries them (brief: Module rules).

Hybrid search, following the brief's SQL sketch: the top 20 chunks by cosine distance and the top
20 by full-text rank, merged with reciprocal rank fusion (score = 1/(60 + rank) from each list).
M4 adds the plain search the retrieval probe needs, with an optional company filter; M6 adds the
year and item filters, the relax rule and per-company search for comparisons.
"""

from __future__ import annotations

import re

import numpy as np
import psycopg
from pydantic import BaseModel

from secqa.config import RetrievalConfig

# Filler that carries no meaning for keyword search (brief: "what", "does", "say").
STOP_WORDS = frozenset(
    """a about above after again against all also am an and any are as at be because been
    before being below between both but by can could did do does doing down during each few for
    from further had has have having he her here hers how i if in into is it its itself just me
    more most my no nor not now of off on once only or other our out over own same say says she
    should so some such than that the their them then there these they this those through to too
    under until up very was we were what when where which while who whom why will with would you
    your tell show list give describe explain""".split()
)


class Evidence(BaseModel):
    chunk_id: int
    ticker: str
    fiscal_year: int
    item: str
    heading: str | None
    text: str
    score: float


def keyword_query(question: str, drop: set[str] | None = None) -> str:
    """Content words joined with "or", for websearch_to_tsquery.

    websearch_to_tsquery joins plain words with AND, so a whole question would match almost
    nothing; OR keeps any chunk that shares a content word, and ts_rank_cd ranks the rest.
    """
    drop = {w.lower() for w in (drop or set())}
    words = re.findall(r"[a-z0-9][a-z0-9'-]*", question.lower())
    kept = [w for w in words if w not in STOP_WORDS and w not in drop and len(w) > 2]
    return " or ".join(dict.fromkeys(kept))  # de-duplicated, order kept


HYBRID_SQL = """
WITH vec AS (
  SELECT id, row_number() OVER (ORDER BY embedding <=> %(qvec)s) AS r
  FROM chunks
  WHERE (%(ticker)s::text IS NULL OR ticker = %(ticker)s)
  ORDER BY embedding <=> %(qvec)s
  LIMIT %(k_vector)s
), fts AS (
  SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q) DESC) AS r
  FROM chunks c, websearch_to_tsquery('english', %(qtext)s) q
  WHERE (%(ticker)s::text IS NULL OR c.ticker = %(ticker)s) AND c.tsv @@ q
  ORDER BY ts_rank_cd(c.tsv, q) DESC
  LIMIT %(k_fulltext)s
)
SELECT c.id, c.ticker, c.fiscal_year, c.item, c.heading, c.text,
       COALESCE(1.0 / (%(rrf)s + vec.r), 0) + COALESCE(1.0 / (%(rrf)s + fts.r), 0) AS score
FROM chunks c
LEFT JOIN vec ON vec.id = c.id
LEFT JOIN fts ON fts.id = c.id
WHERE vec.id IS NOT NULL OR fts.id IS NOT NULL
ORDER BY score DESC
LIMIT %(k)s
"""


def search(
    conn: psycopg.Connection,
    query_vector: np.ndarray,
    question: str,
    *,
    ticker: str | None = None,
    k: int = 5,
    settings: RetrievalConfig | None = None,
) -> list[Evidence]:
    cfg = settings or RetrievalConfig()
    rows = conn.execute(
        HYBRID_SQL,
        {
            "qvec": np.asarray(query_vector, dtype=np.float32),
            "qtext": keyword_query(question) or question,
            "ticker": ticker,
            "k_vector": cfg.k_vector,
            "k_fulltext": cfg.k_fulltext,
            "rrf": cfg.rrf_constant,
            "k": k,
        },
    ).fetchall()
    return [
        Evidence(
            chunk_id=r[0],
            ticker=r[1],
            fiscal_year=r[2],
            item=r[3],
            heading=r[4],
            text=r[5],
            score=float(r[6]),
        )
        for r in rows
    ]
