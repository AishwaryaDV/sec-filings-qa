"""Build the index from SEC filings, one step at a time. Runs on the owner's machine only;
the deployed server never downloads from the SEC.

    python scripts/ingest.py --step download [--ticker TGT] [--force]

Steps: download (M2), parse (M3). chunk and embed arrive in M4; --step all runs every step
that exists. Re-running a step reuses saved files, so a second download makes zero requests.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from secqa import store
from secqa.companies import by_ticker, load_companies
from secqa.config import Settings
from secqa.edgar import EdgarClient, MissingUserAgent
from secqa.filings import download
from secqa.parse import load_overrides, parse_filing

RAW_DIR = Path("data/raw")
PARSED_DIR = Path("data/parsed")
STEPS = ["download", "parse"]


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=[*STEPS, "all"], required=True)
    parser.add_argument("--ticker", help="run one company (default: all 10)")
    parser.add_argument("--force", action="store_true", help="redo the step, ignoring saved files")
    args = parser.parse_args(argv)
    settings = Settings()
    tickers = [args.ticker.upper()] if args.ticker else [c.ticker for c in load_companies()]
    for step in STEPS if args.step == "all" else [args.step]:
        {"download": step_download, "parse": step_parse}[step](tickers, args.force, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
