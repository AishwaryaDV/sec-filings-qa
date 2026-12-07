"""Answer the eval questions and score them (brief: Eval). Reuses Project A's layout.

    python -m eval.run_answers --split tune --mode record     # real model calls, cached
    python -m eval.run_answers --split tune                   # replay from eval/llm_cache/
    python -m eval.run_answers --split tune --write-baseline  # save eval/baseline.json
    python -m eval.run_answers --split tune --gate            # fail on a >3-point drop

Modes: ``record`` / ``live`` call the model (and cache every reply in eval/llm_cache/);
``replay`` reads only the cache and fails on a miss, saying to re-record. Before a model run it
prints the most calls it can make and refuses if that exceeds what is left of today's budget,
unless --force. Verified questions only. Each run writes results/<run_id>/run.json (settings,
prompt hash, git SHA, model, date, metrics) and questions.jsonl (per question: understanding,
evidence ids, response, validation, scores).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from eval.questions import load_questions
from eval.run_retrieval import load_retrieval_settings
from eval.score import aggregate, score_answer

EVAL_DIR = Path(__file__).resolve().parent
RESULTS_DIR = EVAL_DIR / "results"
CACHE_DIR = EVAL_DIR / "llm_cache"
TRIALS_DIR = EVAL_DIR / "llm_cache_trials"  # repeat recordings, to measure run-to-run variation


def cache_dir(trial: int) -> Path:
    """Trial 1 is the gated baseline cache; trials 2+ each get their own, so each is a fresh
    model reply rather than a cache hit."""
    return CACHE_DIR if trial == 1 else TRIALS_DIR / f"trial{trial}"


BASELINE_PATH = EVAL_DIR / "baseline.json"
REGRESSION_TOLERANCE = 0.03
GATED = ("answer_correctness", "refusal_accuracy")


def _git_sha() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    except Exception:
        return "unknown"


def run(
    split: str, mode: str, backend: str | None, force: bool, run_id: str, trial: int = 1
) -> dict[str, Any]:
    from eval.query_vectors import SavedQueryEmbedder
    from secqa import answer, store
    from secqa.config import Settings
    from secqa.embed import model_version
    from secqa.llm_client import LLMClient
    from secqa.understand import load_catalog

    overrides: dict[str, Any] = {"llm_mode": mode}
    if backend:
        overrides["llm_backend"] = backend
    settings = Settings(**overrides)
    llm = LLMClient(settings, cache_dir=cache_dir(trial), run_id=run_id)
    cfg = load_retrieval_settings(None)
    questions = [q for q in load_questions() if q.split == split and q.verified]
    if mode != "replay":
        most = 2 * sum(q.type != "refuse" for q in questions)
        left = settings.daily_llm_budget - llm.calls_today()
        print(f"at most {most} answer calls (plus calculate rounds); {left} left today")
        if most > left and not force:
            raise SystemExit("over today's model budget; wait, raise DAILY_LLM_BUDGET or --force")

    records = []
    with store.connect(settings.database_url) as conn:
        catalog, embedder = load_catalog(conn), SavedQueryEmbedder()
        for q in questions:
            result = answer.answer_question(q.question, conn, embedder, llm, catalog, cfg)
            record = {
                "id": q.id,
                "type": q.type,
                "question": q.question,
                "query": result.query.model_dump(mode="json"),
                "evidence_ids": [e.chunk_id for e in result.evidence],
                "kind": result.kind,
                "response": result.response,
                "errors": result.errors,
                "unsupported_number": result.unsupported_number,
                "attempts": result.attempts,
                "model_calls": result.model_calls,
                "latency_ms": result.latency_ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "backend": result.backend,
                "model": result.model,
            }
            record.update(score_answer(q, record))
            records.append(record)
            mark = "ok " if record.get("correct", record["refusal_ok"]) else "MISS"
            print(
                f"  {mark} {q.id}: {result.kind}"
                + (f" ({result.refusal_reason})" if result.refusal_reason else "")
            )
    models = sorted({f"{r['backend']}/{r['model']}" for r in records if r["model"]})
    return {
        "kind": "answers",
        "run_id": run_id,
        "split": split,
        "mode": mode,
        "trial": trial,
        "models": models,
        "prompt_hash": answer.prompt_hash(),
        "retrieval_settings": cfg.model_dump(),
        "embedding_model": model_version(),
        "git_sha": _git_sha(),
        "date": datetime.now(UTC).isoformat(),
        "metrics": aggregate(records),
        "records": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["tune", "holdout"], default="tune")
    parser.add_argument("--mode", choices=["live", "record", "replay"], default="replay")
    parser.add_argument("--backend", choices=["claude_sdk", "anthropic_api", "gemini"])
    parser.add_argument("--force", action="store_true", help="run even if over today's budget")
    parser.add_argument("--trial", type=int, default=1, help="repeat recording number (1 = gated)")
    parser.add_argument("--write-baseline", action="store_true")
    parser.add_argument("--gate", action="store_true")
    args = parser.parse_args(argv)

    if args.trial > 1 and (args.write_baseline or args.gate):
        raise SystemExit("the baseline and gate use trial 1")
    trial_tag = f"-t{args.trial}" if args.trial > 1 else ""
    run_id = f"answers-{args.split}-{args.mode}{trial_tag}-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    result = run(args.split, args.mode, args.backend, args.force, run_id, args.trial)
    m = result["metrics"]
    print(f"answers {args.split} ({args.mode}), {m['questions']} verified questions:")
    print(
        f"  correctness {m['answer_correctness']}  numeric {m['numeric_exact_match']}  "
        f"refusals {m['refusal_accuracy']}  unsupported-number rate "
        f"{m['unsupported_number_rate']}  retried {m['retried']}  model calls {m['model_calls']}"
    )
    for qtype, t in m["by_type"].items():
        print(f"  {qtype}: {t}")
    out = RESULTS_DIR / run_id
    out.mkdir(parents=True, exist_ok=True)
    records = result.pop("records")
    (out / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    with (out / "questions.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(f"  -> {out}")

    if args.write_baseline:
        keep = ("split", "models", "prompt_hash", "embedding_model", "git_sha", "run_id")
        baseline = {k: result[k] for k in keep}
        baseline["metrics"] = {k: m[k] for k in (*GATED, "numeric_exact_match")}
        BASELINE_PATH.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {BASELINE_PATH.name}")
    if args.gate:
        base = json.loads(BASELINE_PATH.read_text())["metrics"]
        drops = [
            f"{k} {m[k]} is more than 3 points below {base[k]}"
            for k in GATED
            if m[k] < base[k] - REGRESSION_TOLERANCE
        ]
        if drops:
            raise SystemExit("REGRESSION: " + "; ".join(drops))
        print("gate: " + ", ".join(f"{k} {m[k]} vs {base[k]}" for k in GATED) + ": OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
