"""Print the top 5 chunks for a question, to eyeball retrieval while tuning (brief: Probe).

    python scripts/retrieval_probe.py "What does Target say about supply chain risk?" [--ticker TGT]
    python scripts/retrieval_probe.py --file eval/probe_questions.txt \
        --write docs/retrieval-probe.md

M4 searches all companies (or one with --ticker); M6 adds question understanding, so the probe
then also prints what was detected.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from secqa import retrieve, store
from secqa.config import Settings
from secqa.embed import Embedder


def probe(conn, embedder: Embedder, question: str, ticker: str | None) -> list[str]:
    out = [f"### {question}" + (f"  (company: {ticker})" if ticker else ""), ""]
    hits = retrieve.search(conn, embedder.embed_query(question), question, ticker=ticker, k=5)
    for rank, ev in enumerate(hits, 1):
        label, _, body = ev.text.partition("\n")
        snippet = " ".join(body.split())[:220]
        out.append(
            f"{rank}. `{ev.score:.4f}` **{label}**" + (f" - _{ev.heading}_" if ev.heading else "")
        )
        out.append(f"   > {snippet}...")
    return [*out, ""]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question", nargs="?")
    parser.add_argument("--ticker")
    parser.add_argument("--file", help="one question per line; 'TICKER | question' to filter")
    parser.add_argument("--write", help="also save the output as markdown")
    args = parser.parse_args(argv)
    if not args.question and not args.file:
        parser.error("give a question or --file")
    questions: list[tuple[str, str | None]] = []
    if args.file:
        for line in Path(args.file).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                ticker, _, q = line.rpartition("|")
                questions.append((q.strip(), ticker.strip() or None))
    else:
        questions.append((args.question, args.ticker))
    embedder = Embedder()
    lines: list[str] = []
    with store.connect(Settings().database_url) as conn:
        for question, ticker in questions:
            lines += probe(conn, embedder, question, ticker)
    text = "\n".join(lines)
    print(text)
    if args.write:
        Path(args.write).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
