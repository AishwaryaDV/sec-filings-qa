"""Retrieval metrics, no model needed (brief: Eval, Metrics).

    python -m eval.run_retrieval --split tune                  # verified questions only
    python -m eval.run_retrieval --split tune --draft          # also unverified; never a baseline
    python -m eval.run_retrieval --split tune --write-baseline # save eval/retrieval_baseline.json
    python -m eval.run_retrieval --split tune --gate           # fail on a >3-point Hit@5 drop

Metrics over the non-refusal questions:
- Hit@5: share whose top 5 chunks include one from a gold (company, year, item).
- MRR: mean of 1 / rank of the first gold chunk in the top 10 (0 if none).
- Right-filing rate: share of top-5 chunks from a gold (company, year).
- Comparison balance: share of compare questions whose top 8 chunks cover every company.

The ``plain`` searcher is M4's single search with no filters; M6 adds question understanding,
filters and per-company search as further searchers, so the gain is measured against this.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.questions import Question, load_questions

RESULTS_DIR = Path(__file__).resolve().parent / "results"
BASELINE_PATH = Path(__file__).resolve().parent / "retrieval_baseline.json"
TOP_K = 10
COMPARE_K = 8  # k_per_company (4) x 2 companies
REGRESSION_TOLERANCE = 0.03


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def score_question(q: Question, hits: list[tuple[str, int, str]]) -> dict[str, Any]:
    """Per-question metrics from the ranked (ticker, fiscal_year, item) of retrieved chunks."""
    gold, filings = q.gold_targets(), q.gold_filings()
    first = next((rank for rank, h in enumerate(hits[:TOP_K], 1) if h in gold), None)
    top5 = hits[:5]
    record = {
        "hit5": any(h in gold for h in top5),
        "rr": 1.0 / first if first else 0.0,
        "right_filing": (sum((t, y) in filings for t, y, _ in top5) / len(top5)) if top5 else 0.0,
    }
    if q.type == "compare":
        covered = {t for t, _, _ in hits[:COMPARE_K]}
        record["balanced"] = set(q.companies) <= covered
    return record


def aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    def mean(values: list[float]) -> float:
        return round(sum(values) / len(values), 4) if values else 0.0

    compares = [r for r in records if "balanced" in r]
    by_type: dict[str, Any] = {}
    for qtype in sorted({r["type"] for r in records}):
        group = [r for r in records if r["type"] == qtype]
        by_type[qtype] = {"n": len(group), "hit5": mean([r["hit5"] for r in group])}
    return {
        "questions": len(records),
        "hit5": mean([r["hit5"] for r in records]),
        "mrr": mean([r["rr"] for r in records]),
        "right_filing_rate": mean([r["right_filing"] for r in records]),
        "comparison_balance": mean([r["balanced"] for r in compares]),
        "by_type": by_type,
    }


def plain_searcher(conn, embedder):
    """M4 baseline: one search over all companies, no filters."""
    from secqa import retrieve

    def search(q: Question) -> list[tuple[str, int, str]]:
        found = retrieve.search(conn, embedder.embed_query(q.question), q.question, k=TOP_K)
        return [(e.ticker, e.fiscal_year, e.item) for e in found]

    return search


SEARCHERS = {"plain": plain_searcher}


def run(split: str, searcher_name: str, draft: bool) -> dict[str, Any]:
    from secqa import store
    from secqa.config import Settings
    from secqa.embed import Embedder, model_version

    questions = [
        q
        for q in load_questions()
        if q.split == split and q.type != "refuse" and (draft or q.verified)
    ]
    if not questions:
        raise SystemExit(
            f"no {'' if draft else 'verified '}questions in the {split} split"
            + ("" if draft else "; verify some first, or pass --draft to look at drafts")
        )
    records = []
    with store.connect(Settings().database_url) as conn:
        search = SEARCHERS[searcher_name](conn, Embedder())
        for q in questions:
            hits = search(q)
            records.append(
                {
                    "id": q.id,
                    "type": q.type,
                    "hits": [list(h) for h in hits],
                    **score_question(q, hits),
                }
            )
    return {
        "kind": "retrieval",
        "split": split,
        "searcher": searcher_name,
        "draft": draft,
        "verified_only": not draft,
        "embedding_model": model_version(),
        "git_sha": _git_sha(),
        "date": datetime.now(UTC).isoformat(),
        "metrics": aggregate(records),
        "records": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["tune", "holdout"], default="tune")
    parser.add_argument("--searcher", choices=sorted(SEARCHERS), default="plain")
    parser.add_argument("--draft", action="store_true", help="include unverified questions")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args(argv)
    if args.write_baseline and args.draft:
        raise SystemExit("a baseline is built from verified questions only; drop --draft")

    result = run(args.split, args.searcher, args.draft)
    m = result["metrics"]
    label = "DRAFT (includes unverified questions)" if args.draft else "verified questions"
    print(f"retrieval [{args.searcher}] {args.split}, {m['questions']} {label}:")
    print(
        f"  Hit@5 {m['hit5']}  MRR {m['mrr']}  right-filing {m['right_filing_rate']}  "
        f"comparison balance {m['comparison_balance']}"
    )
    for qtype, t in m["by_type"].items():
        print(f"  {qtype}: Hit@5 {t['hit5']} over {t['n']}")

    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%S}"
    run_id = f"retrieval-{args.split}-{args.searcher}{'-draft' if args.draft else ''}-{stamp}"
    out = RESULTS_DIR / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"  -> {out}")

    if args.write_baseline:
        baseline = {k: result[k] for k in ("split", "searcher", "embedding_model", "git_sha")}
        BASELINE_PATH.write_text(
            json.dumps({**baseline, "source_run": run_id, "metrics": m}, indent=2) + "\n"
        )
        print(f"wrote {BASELINE_PATH.name}")
    if args.gate:
        base = json.loads(BASELINE_PATH.read_text())["metrics"]["hit5"]
        if m["hit5"] < base - REGRESSION_TOLERANCE:
            raise SystemExit(f"REGRESSION: Hit@5 {m['hit5']} is more than 3 points below {base}")
        print(f"gate: Hit@5 {m['hit5']} vs baseline {base}: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
