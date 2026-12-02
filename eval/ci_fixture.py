"""A small index for CI, so retrieval metrics run on every push (brief: CI).

    python -m eval.ci_fixture build   # from the full local index -> eval/ci_fixture.jsonl.gz
    python -m eval.ci_fixture load    # into $DATABASE_URL (CI's empty Postgres service)

The full index (2,900 chunks with embeddings) is too big to commit, and CI cannot rebuild it.
The fixture keeps every chunk that any tune-split search actually considers: each hybrid search
looks at its top ``k_vector`` chunks by meaning and top ``k_fulltext`` by keyword, so ``build``
runs the tune questions through the shipped pipeline and both experiments with those limits and
records each search's candidates. On the fixture those searches see exactly the same candidates in
the same order (anything left out ranked below all of them), so CI reproduces the full-index
numbers, and ``retrieval_baseline.json`` serves as the gate for both. Chunk and filing ids are kept,
because ties are broken by id. Every filing keeps at least one chunk, so the catalog of indexed
years is complete. A code change that makes a search reach chunks outside the fixture shows up as
a changed number, and the fixture is rebuilt with ``build``.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import json
import sys
from pathlib import Path

import numpy as np

from eval.questions import load_questions
from eval.run_retrieval import load_retrieval_settings

FIXTURE_PATH = Path(__file__).resolve().parent / "ci_fixture.jsonl.gz"
CONFIGS = [None, "eval/configs/filters_off.yaml", "eval/configs/combined.yaml"]


def _candidate_ids(conn, embedder) -> set[int]:
    from secqa import retrieve
    from secqa.understand import load_catalog, understand

    original = retrieve.search
    seen: set[int] = set()

    def recording_search(conn, qvec, question, **kw):
        cfg = kw.get("settings")
        wide = {**kw, "k": cfg.k_vector + cfg.k_fulltext}  # every candidate of this search
        seen.update(e.chunk_id for e in original(conn, qvec, question, **wide))
        return original(conn, qvec, question, **kw)

    catalog = load_catalog(conn)
    questions = [q for q in load_questions() if q.split == "tune" and q.type != "refuse"]
    retrieve.search = recording_search
    try:
        for config in CONFIGS:
            cfg = load_retrieval_settings(config)
            for q in questions:
                query = understand(q.question, catalog)
                if not query.refuse:
                    vector = embedder.embed_query(q.question)
                    retrieve.retrieve(conn, query, q.question, vector, cfg)
    finally:
        retrieve.search = original
    return seen


def build(conn, embedder, path: Path = FIXTURE_PATH) -> tuple[int, int]:
    ids = _candidate_ids(conn, embedder)
    ids |= {r[0] for r in conn.execute("SELECT min(id) FROM chunks GROUP BY filing_id")}
    filings = conn.execute(
        """SELECT id, company, ticker, cik, form, fiscal_year, period_end, filed_on, accession,
                  url, raw_path, sha256 FROM filings ORDER BY id"""
    ).fetchall()
    chunks = conn.execute(
        """SELECT id, filing_id, company, ticker, fiscal_year, item, item_title, position,
                  heading, text, token_count, content_hash, embedding
           FROM chunks WHERE id = ANY(%s) ORDER BY id""",
        (sorted(ids),),
    ).fetchall()
    with gzip.open(path, "wt", encoding="utf-8") as out:
        for f in filings:
            keys = ("id", "company", "ticker", "cik", "form", "fiscal_year", "period_end",
                    "filed_on", "accession", "url", "raw_path", "sha256")  # fmt: skip
            row = dict(zip(keys, f, strict=True))
            row["period_end"], row["filed_on"] = str(row["period_end"]), str(row["filed_on"])
            out.write(json.dumps({"filing": row}) + "\n")
        for c in chunks:
            *fields, embedding = c
            keys = ("id", "filing_id", "company", "ticker", "fiscal_year", "item", "item_title",
                    "position", "heading", "text", "token_count", "content_hash")  # fmt: skip
            row = dict(zip(keys, fields, strict=True))
            row["embedding"] = base64.b64encode(
                np.asarray(embedding.to_numpy(), "<f4").tobytes()
            ).decode()
            out.write(json.dumps({"chunk": row}) + "\n")
    return len(filings), len(chunks)


def load(conn, path: Path = FIXTURE_PATH) -> tuple[int, int]:
    from secqa import store

    store.ensure_chunks(conn)
    filings, chunks = [], []
    with gzip.open(path, "rt", encoding="utf-8") as src:
        for line in src:
            record = json.loads(line)
            if "filing" in record:
                filings.append(record["filing"])
            else:
                c = record["chunk"]
                c["embedding"] = np.frombuffer(base64.b64decode(c["embedding"]), "<f4")
                chunks.append(c)
    with conn.transaction():
        conn.execute("TRUNCATE chunks, filings RESTART IDENTITY CASCADE")
        for f in filings:
            conn.execute(
                """INSERT INTO filings (id, company, ticker, cik, form, fiscal_year, period_end,
                       filed_on, accession, url, raw_path, sha256, indexed_at)
                   VALUES (%(id)s, %(company)s, %(ticker)s, %(cik)s, %(form)s, %(fiscal_year)s,
                       %(period_end)s, %(filed_on)s, %(accession)s, %(url)s, %(raw_path)s,
                       %(sha256)s, now())""",
                f,
            )
        with conn.cursor() as cur:
            cur.executemany(
                """INSERT INTO chunks (id, filing_id, company, ticker, fiscal_year, item,
                       item_title, position, heading, text, token_count, content_hash, embedding)
                   VALUES (%(id)s, %(filing_id)s, %(company)s, %(ticker)s, %(fiscal_year)s,
                       %(item)s, %(item_title)s, %(position)s, %(heading)s, %(text)s,
                       %(token_count)s, %(content_hash)s, %(embedding)s)""",
                chunks,
            )
        for table in ("filings", "chunks"):
            conn.execute(
                f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), "
                f"(SELECT max(id) FROM {table}))"
            )
    return len(filings), len(chunks)


def main(argv: list[str] | None = None) -> int:
    from secqa import store
    from secqa.config import Settings

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["build", "load"])
    parser.add_argument("--force", action="store_true", help="load over an existing index")
    args = parser.parse_args(argv)
    with store.connect(Settings().database_url) as conn:
        if args.action == "build":
            from eval.query_vectors import SavedQueryEmbedder

            n_filings, n_chunks = build(conn, SavedQueryEmbedder())
            size = FIXTURE_PATH.stat().st_size / 1e6
            print(
                f"wrote {FIXTURE_PATH.name}: {n_filings} filings, {n_chunks} chunks, {size:.1f} MB"
            )
        else:
            store.ensure_chunks(conn)
            existing = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
            if existing and not args.force:
                raise SystemExit(f"{existing} chunks already here; load replaces them (--force)")
            n_filings, n_chunks = load(conn)
            print(f"loaded {n_filings} filings and {n_chunks} chunks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
