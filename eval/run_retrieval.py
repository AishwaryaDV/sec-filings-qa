"""Retrieval metrics, no model needed (brief: Eval, Metrics).

    python -m eval.run_retrieval --split tune                  # verified questions only
    python -m eval.run_retrieval --split tune --draft          # also unverified; never a baseline
    python -m eval.run_retrieval --split tune --write-baseline # save eval/retrieval_baseline.json
    python -m eval.run_retrieval --split tune --gate           # fail on a >3-point Hit@5 drop
    python -m eval.run_retrieval --split tune --config eval/configs/filters_off.yaml  # experiment

Metrics over the non-refusal questions:
- Hit@5: share whose top 5 chunks include one from a gold (company, year, item).
- MRR: mean of 1 / rank of the first gold chunk in the top 10 (0 if none).
- Right-filing rate: share of top-5 chunks from a gold (company, year).
- Comparison balance: share of compare questions whose top 8 chunks cover every company.
- Passage hit: share whose retrieved evidence contains the start of a gold quote, the actual
  passage that answers the question (stricter than Hit@5, which only needs the right section).
- Comparison evenness: for compare questions, the fewest chunks any compared company got
  divided by the most (1.0 = an even split), averaged.

Searchers:
- ``pipeline`` (default): what the app does, understand() then retrieve() with config.yaml's
  retrieval settings, overridden by ``--config`` (the experiments in eval/configs/).
- ``plain``: M4's single search over everything, no understanding; the first baseline.

The pipeline run also scores understanding, which needs no model either: refusal accuracy (every
question, including the refusals, gets the refusal it should, or none), and the share of
answerable questions whose companies and filings were detected correctly.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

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


def _squash(text: str) -> str:
    return " ".join(text.split()).lower()


def score_question(
    q: Question, hits: list[tuple[str, int, str]], texts: list[str] | None = None
) -> dict[str, Any]:
    """Per-question metrics from the ranked (ticker, fiscal_year, item) of retrieved chunks
    and, when given, their texts."""
    gold, filings = q.gold_targets(), q.gold_filings()
    first = next((rank for rank, h in enumerate(hits[:TOP_K], 1) if h in gold), None)
    top5 = hits[:5]
    record = {
        "hit5": any(h in gold for h in top5),
        "rr": 1.0 / first if first else 0.0,
        "right_filing": (sum((t, y) in filings for t, y, _ in top5) / len(top5)) if top5 else 0.0,
    }
    if texts is not None:
        pool = [_squash(t) for t in texts[:TOP_K]]
        starts = [_squash(e.quote)[:60] for e in q.evidence]
        record["passage_hit"] = any(s in t for s in starts for t in pool)
    if q.type == "compare":
        covered = [t for t, _, _ in hits[:COMPARE_K]]
        record["balanced"] = set(q.companies) <= set(covered)
        counts = [covered.count(t) for t in set(q.companies)]
        record["evenness"] = round(min(counts) / max(counts), 4) if max(counts) else 0.0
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
        "comparison_evenness": mean([r["evenness"] for r in compares]),
        "passage_hit": mean([r["passage_hit"] for r in records if "passage_hit" in r]),
        "by_type": by_type,
    }


def plain_searcher(conn, embedder, cfg):
    """M4 baseline: one search over all companies, no filters."""
    from secqa import retrieve
    from secqa.config import RetrievalConfig

    def search(q: Question) -> tuple[list[tuple[str, int, str]], dict[str, Any]]:
        m4 = RetrievalConfig(use_glossary=False)  # as built in M4, before the glossary
        found = retrieve.search(
            conn, embedder.embed_query(q.question), q.question, k=TOP_K, settings=m4
        )
        return [(e.ticker, e.fiscal_year, e.item) for e in found], {
            "texts": [e.text for e in found]
        }

    return search


def pipeline_searcher(conn, embedder, cfg):
    """What the app does: understand the question, then filtered / per-company retrieval."""
    from secqa import retrieve
    from secqa.understand import load_catalog, understand

    catalog = load_catalog(conn)

    def search(q: Question) -> tuple[list[tuple[str, int, str]], dict[str, Any]]:
        query = understand(q.question, catalog)
        info = {
            "refuse": query.refuse,
            "companies": query.companies,
            "targets": [list(t) for t in query.targets],
            "items": query.items,
            "intent": query.intent,
        }
        if query.refuse:
            return [], info
        found = retrieve.retrieve(conn, query, q.question, embedder.embed_query(q.question), cfg)
        info["notes"] = found.notes
        info["texts"] = [e.text for e in found.evidence]
        return [(e.ticker, e.fiscal_year, e.item) for e in found.evidence], info

    return search


SEARCHERS = {"pipeline": pipeline_searcher, "plain": plain_searcher}


def score_understanding(q: Question, info: dict[str, Any]) -> dict[str, Any]:
    """Refusal correct for every question; companies and filings for answerable ones."""
    record = {"refusal_ok": info.get("refuse") == q.expected_refusal}
    if q.type != "refuse":
        targets = {tuple(t) for t in info.get("targets", [])}
        record["companies_ok"] = set(info.get("companies", [])) == set(q.companies)
        record["filings_ok"] = bool(targets) and targets <= q.gold_filings() | {
            (t, y) for t in q.companies for y in q.years
        }
    return record


def understanding_metrics(records: list[dict[str, Any]]) -> dict[str, Any]:
    def share(key: str) -> float:
        values = [r[key] for r in records if key in r]
        return round(sum(values) / len(values), 4) if values else 0.0

    return {
        "questions": len(records),
        "refusal_accuracy": share("refusal_ok"),
        "companies_correct": share("companies_ok"),
        "filings_correct": share("filings_ok"),
    }


def load_retrieval_settings(config_path: str | None):
    """config.yaml's retrieval settings, with an experiment file's overrides on top."""
    from secqa.config import RetrievalConfig, load_config

    base = load_config().retrieval.model_dump()
    if config_path:
        overrides = yaml.safe_load(Path(config_path).read_text(encoding="utf-8")) or {}
        base.update(overrides.get("retrieval", {}))
    return RetrievalConfig(**base)


def run(
    split: str, searcher_name: str, draft: bool, config_path: str | None = None
) -> dict[str, Any]:
    from eval.query_vectors import SavedQueryEmbedder
    from secqa import store
    from secqa.config import Settings
    from secqa.embed import model_version

    cfg = load_retrieval_settings(config_path)
    pool = [q for q in load_questions() if q.split == split and (draft or q.verified)]
    questions = [q for q in pool if q.type != "refuse"]
    if not questions:
        raise SystemExit(
            f"no {'' if draft else 'verified '}questions in the {split} split"
            + ("" if draft else "; verify some first, or pass --draft to look at drafts")
        )
    records, understood = [], []
    with store.connect(Settings().database_url) as conn:
        search = SEARCHERS[searcher_name](conn, SavedQueryEmbedder(), cfg)
        for q in pool:
            hits, info = search(q)
            texts = info.pop("texts", None)
            if searcher_name == "pipeline":
                understood.append({"id": q.id, **info, **score_understanding(q, info)})
            if q.type == "refuse":
                continue
            records.append(
                {
                    "id": q.id,
                    "type": q.type,
                    "hits": [list(h) for h in hits],
                    **score_question(q, hits, texts),
                }
            )
    result = {
        "kind": "retrieval",
        "split": split,
        "searcher": searcher_name,
        "config": config_path or "config.yaml",
        "retrieval_settings": cfg.model_dump(),
        "draft": draft,
        "verified_only": not draft,
        "embedding_model": model_version(),
        "git_sha": _git_sha(),
        "date": datetime.now(UTC).isoformat(),
        "metrics": aggregate(records),
        "records": records,
    }
    if understood:
        result["understanding"] = understanding_metrics(understood)
        result["understanding_records"] = understood
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["tune", "holdout"], default="tune")
    parser.add_argument("--searcher", choices=sorted(SEARCHERS), default="pipeline")
    parser.add_argument("--config", help="experiment file overriding config.yaml's retrieval")
    parser.add_argument("--draft", action="store_true", help="include unverified questions")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args(argv)
    if args.write_baseline and args.draft:
        raise SystemExit("a baseline is built from verified questions only; drop --draft")

    result = run(args.split, args.searcher, args.draft, args.config)
    m = result["metrics"]
    label = "DRAFT (includes unverified questions)" if args.draft else "verified questions"
    name = args.searcher + (f" + {Path(args.config).stem}" if args.config else "")
    print(f"retrieval [{name}] {args.split}, {m['questions']} {label}:")
    print(
        f"  Hit@5 {m['hit5']}  MRR {m['mrr']}  right-filing {m['right_filing_rate']}  "
        f"comparison balance {m['comparison_balance']}  evenness {m['comparison_evenness']}  "
        f"passage hit {m['passage_hit']}"
    )
    for qtype, t in m["by_type"].items():
        print(f"  {qtype}: Hit@5 {t['hit5']} over {t['n']}")
    if "understanding" in result:
        u = result["understanding"]
        print(
            f"  understanding over {u['questions']}: refusal accuracy {u['refusal_accuracy']}  "
            f"companies {u['companies_correct']}  filings {u['filings_correct']}"
        )

    stamp = f"{datetime.now(UTC):%Y%m%dT%H%M%S}"
    tag = name.replace(" + ", "-")
    run_id = f"retrieval-{args.split}-{tag}{'-draft' if args.draft else ''}-{stamp}"
    out = RESULTS_DIR / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(f"  -> {out}")

    if args.write_baseline:
        keys = ("split", "searcher", "config", "retrieval_settings", "embedding_model", "git_sha")
        baseline = {k: result[k] for k in keys}
        BASELINE_PATH.write_text(
            json.dumps({**baseline, "source_run": run_id, "metrics": m}, indent=2) + "\n"
        )
        print(f"wrote {BASELINE_PATH.name}")
    if args.gate:
        saved = json.loads(BASELINE_PATH.read_text())
        if (saved["searcher"], saved.get("config")) != (result["searcher"], result["config"]):
            raise SystemExit(
                f"the baseline is for {saved['searcher']} / {saved.get('config')}; "
                f"this run is {result['searcher']} / {result['config']}"
            )
        base = saved["metrics"]["hit5"]
        if m["hit5"] < base - REGRESSION_TOLERANCE:
            raise SystemExit(f"REGRESSION: Hit@5 {m['hit5']} is more than 3 points below {base}")
        print(f"gate: Hit@5 {m['hit5']} vs baseline {base}: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
