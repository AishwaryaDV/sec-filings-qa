"""Search over the chunks: the only module that queries them (brief: Retrieval).

Hybrid search, following the brief's SQL sketch: the top 20 chunks by cosine distance and the top
20 by full-text rank, merged with reciprocal rank fusion (score = 1/(60 + rank) from each list).

``retrieve`` runs it for an understood question (secqa.understand.Query):
- Filters: each search is limited to its (company, fiscal year) and to the hinted items, if any.
  If the item filter leaves fewer than ``relax_below`` chunks, the search is repeated without it.
- Per-company search: a question with several targets (a comparison, or one company over both
  years) runs one search per target and keeps the top ``k_per_company`` of each, so a company
  with more matching text cannot crowd out the other. A single target keeps the top ``k_single``.
- Budget: the evidence is cut to ``max_evidence_tokens``, dropping the lowest-scoring chunks
  first but keeping every target's best chunk.
The experiment switches turn these off: ``use_filters: false`` is one search over everything (the
M4 baseline); ``per_company: false`` is one search over all targets together.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import numpy as np
import psycopg
import yaml
from pydantic import BaseModel

from secqa.companies import load_companies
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
    label: str  # "Target Corporation 10-K, year ending Feb 1 2025, Item 1A Risk Factors"
    ticker: str
    fiscal_year: int
    item: str
    heading: str | None
    text: str
    url: str  # sec.gov link to the filing
    score: float
    token_count: int


GLOSSARY_PATH = Path(__file__).resolve().parents[2] / "config" / "glossary.yaml"


@lru_cache(maxsize=1)
def load_glossary(path: Path = GLOSSARY_PATH) -> dict[str, list[str]]:
    """Everyday word -> filing terms (config/glossary.yaml)."""
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return {k.lower(): list(v) for k, v in (data.get("terms") or {}).items()}


def keyword_query(
    question: str, drop: set[str] | None = None, glossary: dict[str, list[str]] | None = None
) -> str:
    """Content words joined with "or", for websearch_to_tsquery.

    websearch_to_tsquery joins plain words with AND, so a whole question would match almost
    nothing; OR keeps any chunk that shares a content word, and ts_rank_cd ranks the rest.
    ``drop`` removes more words, such as the company names (every chunk of a filing names its
    company, so they rank nothing). ``glossary`` adds the filing's terms for everyday words
    ("shoplifting" -> "theft", "shrink"); a multi-word term is searched as a phrase.
    """
    drop = {w.lower() for phrase in (drop or set()) for w in re.findall(r"[\w'-]+", phrase)}
    words = re.findall(r"[a-z0-9][a-z0-9'-]*", question.lower())
    words = [w.removesuffix("'s").rstrip("'") for w in words]  # "target's", "motors'"
    kept = [w for w in words if w not in STOP_WORDS and w not in drop and len(w) > 2]
    for w in list(kept):
        for term in (glossary or {}).get(w, []):
            kept.append(f'"{term}"' if " " in term else term)
    return " or ".join(dict.fromkeys(kept))  # de-duplicated, order kept


# tickers/years are parallel arrays of (company, fiscal year) targets, or NULL for no filter.
HYBRID_SQL = """
WITH scope AS (
  SELECT c.id FROM chunks c
  WHERE (%(tickers)s::text[] IS NULL
         OR (c.ticker, c.fiscal_year) IN
            (SELECT * FROM unnest(%(tickers)s::text[], %(years)s::int[])))
    AND (%(items)s::text[] IS NULL OR c.item = ANY(%(items)s::text[]))
), vec AS (
  SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> %(qvec)s, c.id) AS r
  FROM chunks c JOIN scope USING (id)
  ORDER BY c.embedding <=> %(qvec)s, c.id
  LIMIT %(k_vector)s
), fts AS (
  SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q) DESC, c.id) AS r
  FROM chunks c JOIN scope USING (id), websearch_to_tsquery('english', %(qtext)s) q
  WHERE c.tsv @@ q
  ORDER BY ts_rank_cd(c.tsv, q) DESC, c.id
  LIMIT %(k_fulltext)s
)
SELECT c.id, c.ticker, c.fiscal_year, c.item, c.heading, c.text, f.url, c.token_count,
       COALESCE(1.0 / (%(rrf)s + vec.r), 0) + COALESCE(1.0 / (%(rrf)s + fts.r), 0) AS score
FROM chunks c
JOIN filings f ON f.id = c.filing_id
LEFT JOIN vec ON vec.id = c.id
LEFT JOIN fts ON fts.id = c.id
WHERE vec.id IS NOT NULL OR fts.id IS NOT NULL
ORDER BY score DESC, c.id
LIMIT %(k)s
"""


def search(
    conn: psycopg.Connection,
    query_vector: np.ndarray,
    question: str,
    *,
    targets: list[tuple[str, int]] | None = None,
    items: list[str] | None = None,
    ticker: str | None = None,
    k: int = 5,
    settings: RetrievalConfig | None = None,
    drop_words: set[str] | None = None,
) -> list[Evidence]:
    """One hybrid search. ``targets`` limits it to those (ticker, fiscal_year) filings and
    ``items`` to those items; ``ticker`` alone limits it to both of a company's filings."""
    cfg = settings or RetrievalConfig()
    if ticker and not targets:
        years = conn.execute(
            "SELECT DISTINCT fiscal_year FROM chunks WHERE ticker = %s", (ticker,)
        ).fetchall()
        targets = [(ticker, y) for (y,) in years]
    rows = conn.execute(
        HYBRID_SQL,
        {
            "qvec": np.asarray(query_vector, dtype=np.float32),
            "qtext": keyword_query(
                question, drop_words, load_glossary() if cfg.use_glossary else None
            )
            or question,
            "tickers": [t for t, _ in targets] if targets else None,
            "years": [y for _, y in targets] if targets else None,
            "items": items or None,
            "k_vector": cfg.k_vector,
            "k_fulltext": cfg.k_fulltext,
            "rrf": cfg.rrf_constant,
            "k": k,
        },
    ).fetchall()
    return [
        Evidence(
            chunk_id=r[0],
            label=r[5].split("\n", 1)[0],
            ticker=r[1],
            fiscal_year=r[2],
            item=r[3],
            heading=r[4],
            text=r[5],
            url=r[6],
            token_count=r[7],
            score=float(r[8]),
        )
        for r in rows
    ]


class Retrieval(BaseModel):
    evidence: list[Evidence]
    notes: list[str]  # e.g. "Item filter relaxed for Ford FY2025"


def retrieve(
    conn: psycopg.Connection,
    query,  # secqa.understand.Query
    question: str,
    query_vector: np.ndarray,
    settings: RetrievalConfig | None = None,
    drop_words: set[str] | None = None,
) -> Retrieval:
    cfg = settings or RetrievalConfig()
    notes: list[str] = []
    targets = list(query.targets)
    if drop_words is None:  # company names match every chunk of their filing; drop them
        named = [c for c in load_companies() if c.ticker in query.companies]
        drop_words = {n for c in named for n in [c.ticker, *c.aliases]}
    common = dict(settings=cfg, drop_words=drop_words)
    fetch = (lambda k: max(k, cfg.rerank_candidates)) if cfg.rerank else (lambda k: k)

    def top(hits: list[Evidence], k: int) -> list[Evidence]:
        return rerank(question, hits, cfg.rerank_model)[:k] if cfg.rerank else hits[:k]

    if not cfg.use_filters or not targets:
        k = cfg.k_per_company * max(len(targets), 2) if len(targets) > 1 else cfg.k_single
        found = top(search(conn, query_vector, question, k=fetch(k), **common), k)
        return Retrieval(evidence=_fit(found, [], cfg.max_evidence_tokens), notes=notes)

    def filtered(scope: list[tuple[str, int]], k: int) -> list[Evidence]:
        if query.items:
            hits = search(
                conn, query_vector, question, targets=scope, items=query.items, k=fetch(k),
                **common,
            )  # fmt: skip
            if len(hits) >= cfg.relax_below:
                return top(hits, k)
            notes.append(f"Item filter relaxed for {', '.join(f'{t} FY{y}' for t, y in scope)}")
        return top(search(conn, query_vector, question, targets=scope, k=fetch(k), **common), k)

    if len(targets) == 1:
        found = filtered(targets, cfg.k_single)
    elif cfg.per_company:
        found = [e for target in targets for e in filtered([target], cfg.k_per_company)]
    else:
        found = filtered(targets, cfg.k_per_company * len(targets))
    found.sort(key=lambda e: (-e.score, e.chunk_id))
    return Retrieval(evidence=_fit(found, targets, cfg.max_evidence_tokens), notes=notes)


@lru_cache(maxsize=2)
def _cross_encoder(model: str):
    from fastembed.rerank.cross_encoder import TextCrossEncoder  # lazy: slow import

    from secqa.embed import CACHE_DIR

    return TextCrossEncoder(model, cache_dir=str(CACHE_DIR))


def rerank(question: str, hits: list[Evidence], model: str) -> list[Evidence]:
    """Re-order search results with a cross-encoder, which reads the question and each passage
    together (better at "shoplifting" vs "theft" than comparing two separate embeddings). Each
    result's score becomes the cross-encoder's, so results from several searches stay comparable.
    """
    if not hits:
        return hits
    scores = list(_cross_encoder(model).rerank(question, [h.text for h in hits]))
    rescored = [h.model_copy(update={"score": float(s)}) for h, s in zip(hits, scores, strict=True)]
    return sorted(rescored, key=lambda e: (-e.score, e.chunk_id))


def _fit(found: list[Evidence], targets: list[tuple[str, int]], budget: int) -> list[Evidence]:
    """Keep the evidence within ``budget`` tokens: every target's best chunk first, then the rest
    by score. The result stays in score order."""
    keep: list[Evidence] = []
    used = 0
    firsts = [next((e for e in found if (e.ticker, e.fiscal_year) == t), None) for t in targets]
    for e in [e for e in firsts if e] + found:
        if e in keep or used + e.token_count > budget:
            continue
        keep.append(e)
        used += e.token_count
    return sorted(keep, key=lambda e: (-e.score, e.chunk_id))
