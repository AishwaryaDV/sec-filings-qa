"""Build the index from SEC filings, one step at a time. Runs on the owner's machine only;
the deployed server never downloads from the SEC.

    python scripts/ingest.py --step download [--ticker TGT] [--force]

Steps: download (M2), parse (M3), chunk and embed (M4); --step all runs them in order.
Re-running a step reuses saved files and stored chunks: a second run makes zero SEC requests and
adds zero rows.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from secqa import store
from secqa.chunk import Chunk, chunk_item
from secqa.companies import by_ticker, load_companies
from secqa.config import Settings
from secqa.edgar import EdgarClient, MissingUserAgent
from secqa.filings import download
from secqa.parse import load_overrides, parse_filing

RAW_DIR = Path("data/raw")
PARSED_DIR = Path("data/parsed")
CHUNKS_DIR = Path("data/chunks")
STEPS = ["download", "parse", "chunk", "embed"]


def step_download(tickers: list[str], force: bool, settings: Settings) -> None:
    try:
        client = EdgarClient(settings.sec_user_agent)
    except MissingUserAgent as exc:
        raise SystemExit(f"refusing to download: {exc}") from None
    started = time.monotonic()
    with store.connect(settings.database_url) as conn:
        store.ensure_filings(conn)
        for ticker in tickers:
            for f in download(by_ticker(ticker), client, RAW_DIR, force=force):
                store.upsert_filing(conn, f)
                print(f"  {f.ticker:<4} FY{f.fiscal_year} period ending {f.period_end}  {f.url}")
        (count,) = conn.execute("SELECT count(*) FROM filings").fetchone()
    took = time.monotonic() - started
    print(
        f"download: {count} filings in the table; {client.requests_made} SEC requests; {took:.1f}s"
    )


def step_parse(tickers: list[str], force: bool, settings: Settings) -> None:
    """Parse each downloaded filing into data/parsed/<ticker>/<accession>.json."""
    overrides = load_overrides()
    started = time.monotonic()
    with store.connect(settings.database_url) as conn:
        rows = conn.execute(
            "SELECT ticker, accession, fiscal_year, raw_path FROM filings "
            "WHERE ticker = ANY(%s) ORDER BY ticker, fiscal_year DESC",
            (tickers,),
        ).fetchall()
    attention = 0
    for ticker, accession, fiscal_year, raw_path in rows:
        dest = PARSED_DIR / ticker / f"{accession}.json"
        if dest.exists() and not force:
            continue
        html = Path(raw_path).read_text(encoding="utf-8", errors="replace")
        parsed = parse_filing(
            html, ticker=ticker, accession=accession, fiscal_year=fiscal_year, overrides=overrides
        )
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(parsed.model_dump_json(indent=1), encoding="utf-8")
        attention += parsed.needs_attention
        flag = "  NEEDS ATTENTION: " + "; ".join(parsed.warnings) if parsed.needs_attention else ""
        print(f"  {ticker:<4} FY{fiscal_year} items {', '.join(parsed.items)}{flag}")
    took = time.monotonic() - started
    print(f"parse: {len(rows)} filings, {attention} need attention; {took:.1f}s")


def step_chunk(tickers: list[str], force: bool, settings: Settings) -> None:
    """Cut every parsed item into labelled chunks: data/chunks/<ticker>/<accession>.jsonl."""
    from secqa.embed import Embedder

    count = Embedder().count_tokens  # the embedding model's own tokenizer
    with store.connect(settings.database_url) as conn:
        filings = conn.execute(
            "SELECT ticker, accession, company, period_end FROM filings WHERE ticker = ANY(%s)",
            (tickers,),
        ).fetchall()
    written = 0
    for ticker, accession, company, period_end in filings:
        src, dest = (
            PARSED_DIR / ticker / f"{accession}.json",
            CHUNKS_DIR / ticker / f"{accession}.jsonl",
        )
        if dest.exists() and not force:
            continue
        parsed = json.loads(src.read_text(encoding="utf-8"))
        chunks = [
            c
            for item, found in parsed["items"].items()
            for c in chunk_item(
                company=company,
                ticker=ticker,
                fiscal_year=parsed["fiscal_year"],
                period_end=period_end,
                accession=accession,
                item=item,
                item_title=found["title"],
                text=found["text"],
                count=count,
            )
        ]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text("".join(c.model_dump_json() + "\n" for c in chunks), encoding="utf-8")
        written += 1
    print(f"chunk: {written} filings chunked ({len(filings) - written} already done)")


def step_embed(tickers: list[str], force: bool, settings: Settings) -> None:
    """Embed chunks not yet in the database, insert them, then build the vector index."""
    from secqa.embed import Embedder, model_version

    started = time.monotonic()
    with store.connect(settings.database_url) as conn:
        store.ensure_chunks(conn)
        recorded = store.get_meta(conn, "embedding_model")
        if recorded and recorded != model_version():
            if not force:
                raise SystemExit(
                    f"the index was built with {recorded!r}, not {model_version()!r}; "
                    "re-embed everything with --force"
                )
            conn.execute("TRUNCATE chunks")
        if force:  # redo the chosen companies (all 10 unless --ticker)
            conn.execute("DELETE FROM chunks WHERE ticker = ANY(%s)", (tickers,))
        filing_ids = dict(conn.execute("SELECT accession, id FROM filings").fetchall())
        known = store.existing_hashes(conn)
        pending = [
            Chunk.model_validate_json(line)
            for ticker in tickers
            for path in sorted((CHUNKS_DIR / ticker).glob("*.jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        # Chunks of these filings that are no longer produced (the parser or chunker changed)
        # are removed, so the index always matches the current chunk files.
        current = {c.content_hash for c in pending}
        stale = conn.execute(
            "DELETE FROM chunks WHERE ticker = ANY(%s) AND NOT (content_hash = ANY(%s)) "
            "RETURNING id",
            (tickers, list(current)),
        ).fetchall()
        known -= {h for h in known if h not in current}
        new = [c for c in pending if c.content_hash not in known]
        if new:
            embedder = Embedder()
            vectors = embedder.embed_passages(c.text for c in new)
            rows = [
                (
                    filing_ids[c.accession],
                    c.company,
                    c.ticker,
                    c.fiscal_year,
                    c.item,
                    c.item_title,
                    c.position,
                    c.heading,
                    c.text,
                    c.token_count,
                    c.content_hash,
                    vector,
                )
                for c, vector in zip(new, vectors, strict=True)
            ]
            store.insert_chunks(conn, rows)
        store.set_meta(conn, "embedding_model", model_version())
        store.create_vector_index(conn)
        conn.execute(
            "UPDATE filings SET indexed_at = now() WHERE accession IN "
            "(SELECT DISTINCT f.accession FROM filings f JOIN chunks c ON c.filing_id = f.id)"
        )
        stats = conn.execute(
            "SELECT count(DISTINCT filing_id), count(*), round(avg(token_count)), max(token_count) "
            "FROM chunks"
        ).fetchone()
        per_item = conn.execute(
            "SELECT item, count(*) FROM chunks GROUP BY item ORDER BY item"
        ).fetchall()
    took = time.monotonic() - started
    print(
        f"embed: {len(new)} new chunks ({len(pending) - len(new)} already stored, "
        f"{len(stale)} stale removed); "
        f"index: {stats[0]} filings, {stats[1]} chunks, mean {stats[2]} tokens, max {stats[3]}; "
        f"{took:.1f}s"
    )
    print("chunks per item: " + ", ".join(f"Item {item} {n}" for item, n in per_item))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=[*STEPS, "all"], required=True)
    parser.add_argument("--ticker", help="run one company (default: all 10)")
    parser.add_argument("--force", action="store_true", help="redo the step, ignoring saved files")
    args = parser.parse_args(argv)
    settings = Settings()
    tickers = [args.ticker.upper()] if args.ticker else [c.ticker for c in load_companies()]
    for step in STEPS if args.step == "all" else [args.step]:
        steps = {
            "download": step_download,
            "parse": step_parse,
            "chunk": step_chunk,
            "embed": step_embed,
        }
        steps[step](tickers, args.force, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
