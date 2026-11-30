"""Build the index from SEC filings, one step at a time. Runs on the owner's machine only;
the deployed server never downloads from the SEC.

    python scripts/ingest.py --step download [--ticker TGT] [--force]

Steps: download (M2). parse, chunk and embed arrive in M3 and M4; --step all runs every step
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

RAW_DIR = Path("data/raw")
STEPS = ["download"]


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=[*STEPS, "all"], required=True)
    parser.add_argument("--ticker", help="run one company (default: all 10)")
    parser.add_argument("--force", action="store_true", help="redo the step, ignoring saved files")
    args = parser.parse_args(argv)
    settings = Settings()
    tickers = [args.ticker.upper()] if args.ticker else [c.ticker for c in load_companies()]
    for step in STEPS if args.step == "all" else [args.step]:
        {"download": step_download}[step](tickers, args.force, settings)
    return 0


if __name__ == "__main__":
    sys.exit(main())
