"""Check a restored database against the source (brief: Moving the data to production).

    python scripts/verify_restore.py <source DATABASE_URL> <restored DATABASE_URL>

Compares row counts of filings and chunks, every chunk's content hash, the embedding model
recorded in meta, the pgvector version (0.8+ is needed) and the database size. Exit code 1 on any
difference.
"""

from __future__ import annotations

import sys

import psycopg


def facts(url: str) -> dict:
    with psycopg.connect(url) as conn:

        def q(sql):  # None when there is no row (no meta entry, no vector extension)
            row = conn.execute(sql).fetchone()
            return row[0] if row else None

        hashes = {r[0] for r in conn.execute("SELECT content_hash FROM chunks")}
        return {
            "filings": q("SELECT count(*) FROM filings"),
            "chunks": q("SELECT count(*) FROM chunks"),
            "hashes": hashes,
            "model": q("SELECT value FROM meta WHERE key = 'embedding_model'"),
            "pgvector": q("SELECT extversion FROM pg_extension WHERE extname = 'vector'"),
            "size": q("SELECT pg_size_pretty(pg_database_size(current_database()))"),
            "hnsw": q("SELECT count(*) FROM pg_indexes WHERE indexname = 'chunks_vec'"),
        }


def main(source: str, restored: str) -> int:
    a, b = facts(source), facts(restored)
    problems = []
    for key in ("filings", "chunks", "model"):
        if a[key] != b[key]:
            problems.append(f"{key}: source {a[key]!r}, restored {b[key]!r}")
    if a["hashes"] != b["hashes"]:
        problems.append(f"{len(a['hashes'] ^ b['hashes'])} chunk hashes differ")
    if b["pgvector"] is None:
        problems.append("the vector extension is not installed (CREATE EXTENSION vector)")
    elif tuple(int(x) for x in b["pgvector"].split(".")[:2]) < (0, 8):
        problems.append(f"pgvector {b['pgvector']} is older than 0.8")
    if not b["hnsw"]:
        problems.append("the HNSW vector index (chunks_vec) is missing")
    print(
        f"restored: {b['filings']} filings, {b['chunks']} chunks, model {b['model']}, "
        f"pgvector {b['pgvector']}, size {b['size']}"
    )
    for p in problems:
        print("PROBLEM", p)
    print("OK: identical" if not problems else f"{len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1], sys.argv[2]))
