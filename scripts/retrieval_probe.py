"""Print what was understood and the top evidence for a question (brief: Probe).

    python scripts/retrieval_probe.py "What does Target say about supply chain risk?" [--ticker TGT]
    python scripts/retrieval_probe.py --file eval/probe_questions.txt \
        --write docs/retrieval-probe.md
    python scripts/retrieval_probe.py "..." --plain   # M4's single unfiltered search, top 5

--ticker acts like the UI's company filter chip and overrides the detected companies.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from secqa import retrieve, store
from secqa.config import Settings, load_config
from secqa.embed import Embedder
from secqa.understand import load_catalog, understand


def probe(conn, embedder: Embedder, question: str, ticker: str | None, plain: bool) -> list[str]:
    out = [f"### {question}" + (f"  (company: {ticker})" if ticker else ""), ""]
    qvec = embedder.embed_query(question)
    if plain:
        hits = retrieve.search(conn, qvec, question, ticker=ticker, k=5)
    else:
        query = understand(
            question, load_catalog(conn), chosen_companies=[ticker] if ticker else None
        )
        out += [f"_{query.understanding_line()}_", ""]
        if query.refuse:
            return [*out, f"Refused before retrieval: `{query.refuse}`", ""]
        result = retrieve.retrieve(conn, query, question, qvec, load_config().retrieval)
        hits = result.evidence
        out += [f"_{note}_" for note in result.notes] + ([""] if result.notes else [])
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
    parser.add_argument("--plain", action="store_true", help="M4 search: no understanding")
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
            lines += probe(conn, embedder, question, ticker, args.plain)
    text = "\n".join(lines)
    print(text)
    if args.write:
        Path(args.write).write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
