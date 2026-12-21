"""Score the LangChain version on the eval questions, next to the hand-built product.

    python -m experiments.lc_compare.run --split tune --mode record --backend claude_sdk
    python -m experiments.lc_compare.run --split tune             # replay from its own cache
    python -m experiments.lc_compare.run --compare --write        # docs/langchain-comparison.md

Scored with the product's own scorer (eval/score.py) and the same verified questions. The
LangChain answer is plain text, so: a reply counts as a refusal when its first sentence
declines (it gives no reason code, so a refusal question counts as right when it is declined at
all, a looser test than the product's); retrieval is scored on the passages the
chain retrieved; unsupported numbers are counted after the fact with the product's number check
(the chain itself does not check them).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "eval" / "results"
CACHE = ROOT / "eval" / "llm_cache_langchain"
OUT = ROOT / "docs" / "langchain-comparison.md"
DECLINED = re.compile(
    r"(do(es)? not|don't|doesn't) (contain|include|provide|mention|have)|not (in|available in) the "
    r"(filings|context|provided)|can(no|')t (provide|give|predict|answer)|unable to|"
    r"not able to|no information",
    re.IGNORECASE,
)


def opens_with_decline(text: str) -> bool:
    """A reply counts as declining when its first sentence declines, even if it then goes on
    ("I can't give investment advice. What I can do is ..."); the product's refusals are clean,
    the chain's often are not, which the comparison notes."""
    first = re.split(r"(?<=[.!?])\s", text.strip(), maxsplit=1)[0]
    return bool(DECLINED.search(first))


def run(split: str, mode: str, backend: str | None) -> dict[str, Any]:
    from eval.query_vectors import SavedQueryEmbedder
    from eval.questions import load_questions
    from eval.run_retrieval import _squash
    from eval.score import aggregate, score_answer

    from experiments.lc_compare.pipeline import ClientChatModel, build_chain
    from secqa import store
    from secqa.answer import _statements, check_numbers
    from secqa.config import Settings
    from secqa.llm_client import LLMClient
    from secqa.retrieve import Evidence

    overrides: dict[str, Any] = {"llm_mode": mode}
    if backend:
        overrides["llm_backend"] = backend
    settings = Settings(**overrides)
    run_id = f"langchain-{split}-{mode}-{datetime.now(UTC):%Y%m%dT%H%M%S}"
    chat = ClientChatModel(client=LLMClient(settings, cache_dir=CACHE, run_id=run_id))
    questions = [q for q in load_questions() if q.split == split and q.verified]
    records = []
    with store.connect(settings.database_url) as conn:
        chain = build_chain(conn, settings.database_url, SavedQueryEmbedder(), chat)
        for q in questions:
            before = dict(chat.usage)
            started = time.monotonic()
            out = chain.invoke({"question": q.question})
            latency = int((time.monotonic() - started) * 1000)
            docs, text = out["docs"], out["answer"]
            declined = opens_with_decline(text)
            evidence = [
                Evidence(chunk_id=d.metadata["chunk_id"], label="", ticker=d.metadata["ticker"],
                         fiscal_year=d.metadata["fiscal_year"], item=d.metadata["item"],
                         heading=None, text=d.page_content, url="", score=0.0, token_count=0)
                for d in docs
            ]  # fmt: skip
            unsupported = bool(
                check_numbers(_statements(text), evidence, [], list(range(1, len(docs) + 1)))
            )
            record = {
                "id": q.id,
                "type": q.type,
                "question": q.question,
                "kind": "refusal" if declined else "single",
                "response": {"answer": text, "refusal_reason": None}
                if not declined
                else {"message": text, "refusal_reason": q.expected_refusal or "not_in_filings"},
                "chunk_ids": [e.chunk_id for e in evidence],
                "unsupported_number": unsupported and not declined,
                "attempts": 1,
                "model_calls": chat.usage.get("calls", 0) - before.get("calls", 0),
                "latency_ms": latency,
                "input_tokens": chat.usage.get("input_tokens", 0) - before.get("input_tokens", 0),
                "output_tokens": chat.usage.get("output_tokens", 0)
                - before.get("output_tokens", 0),
            }
            record.update(score_answer(q, record))
            if q.type != "refuse":
                pool = [_squash(e.text) for e in evidence]
                starts = [_squash(ev.quote)[:60] for ev in q.evidence]
                record["passage_hit"] = any(s in t for s in starts for t in pool)
                record["right_filing"] = sum(
                    (e.ticker, e.fiscal_year) in q.gold_filings() for e in evidence[:5]
                ) / max(len(evidence[:5]), 1)
            records.append(record)
            print(f"  {'ok ' if record.get('correct', record['refusal_ok']) else 'MISS'} {q.id}")
    metrics = aggregate(records)
    answerable = [r for r in records if r["type"] != "refuse"]
    metrics["passage_hit"] = round(sum(r["passage_hit"] for r in answerable) / len(answerable), 4)
    metrics["right_filing_rate"] = round(
        sum(r["right_filing"] for r in answerable) / len(answerable), 4
    )
    result = {"run_id": run_id, "split": split, "mode": mode, "metrics": metrics}
    out = RESULTS / run_id
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    with (out / "questions.jsonl").open("w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r) + "\n")
    print(json.dumps(metrics, indent=1))
    return result


ROWS = [
    ("Answer correctness", "answer_correctness"),
    ("Numeric exact match", "numeric_exact_match"),
    ("Refusal accuracy", "refusal_accuracy"),
    ("Answers that had a figure not in their sources*", "unsupported_number_rate"),
    ("Answering passage retrieved", "passage_hit"),
    ("Passages from the right company and year", "right_filing_rate"),
]


def compare(split: str) -> str:
    from eval.compare import started_at  # runs are ordered by time, not by name

    lc = sorted(RESULTS.glob(f"langchain-{split}-*"), key=started_at)
    product = [
        p
        for p in sorted(RESULTS.glob(f"answers-{split}-record-*"), key=started_at)
        if "-t" not in p.name.split("record")[1][:3]
    ]
    retrieval = sorted(RESULTS.glob(f"retrieval-{split}-pipeline-2*"), key=started_at)
    if not (lc and product and retrieval):
        raise SystemExit("need a LangChain run, a product record run and a pipeline retrieval run")
    a = json.loads((product[-1] / "run.json").read_text())["metrics"]
    r = json.loads((retrieval[-1] / "run.json").read_text())["metrics"]
    a = {**a, "passage_hit": r["passage_hit"], "right_filing_rate": r["right_filing_rate"]}
    b = json.loads((lc[-1] / "run.json").read_text())["metrics"]
    recorded = [p for p in lc if "-record-" in p.name]  # replays have no real latency or cost
    if recorded:
        timing = json.loads((recorded[-1] / "run.json").read_text())["metrics"]
        b = {**b, "latency_ms": timing["latency_ms"], "tokens": timing["tokens"]}
    lines = ["| | Hand-built (product) | LangChain |", "|---|---|---|"]
    for label, key in ROWS:
        lines.append(f"| {label} | {a[key]:.2f} | {b[key]:.2f} |")
    for label, key in (("Mean latency (s)", "latency_ms"), ("Mean tokens per answer", "tokens")):
        scale = 1000 if key == "latency_ms" else 1
        lines.append(f"| {label} | {a[key]['mean'] / scale:.1f} | {b[key]['mean'] / scale:.1f} |")
    lines.append(f"| Model calls | {a['model_calls']} | {b['model_calls']} |")
    lines.append(f"| Runs | `{product[-1].name}` | `{lc[-1].name}` |")
    lines += [
        "",
        "\\* The product checks every figure and retries; its 0.03 is one answer caught and fixed "
        "before it was shown. The LangChain chain has no check; its figure is counted afterwards "
        "with the product's checker.",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--split", choices=["tune", "holdout"], default="tune")
    parser.add_argument("--mode", choices=["live", "record", "replay"], default="replay")
    parser.add_argument("--backend", choices=["claude_sdk", "anthropic_api", "gemini"])
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    if args.compare:
        sections = []
        for split in ("tune", "holdout"):
            try:
                sections.append(f"## {split.capitalize()} split\n\n{compare(split)}")
            except SystemExit:
                continue  # that split has not been run yet
        text = "\n\n".join(sections)
        print(text)
        if args.write:
            OUT.write_text(
                "# Hand-built vs LangChain\n\nGenerated by `python -m experiments.lc_compare.run "
                "--compare --write` from the saved runs (same verified questions, same model, same "
                "passages and embeddings). The holdout split was run once.\n\n" + text + "\n",
                encoding="utf-8",
            )
        return 0
    run(args.split, args.mode, args.backend)
    return 0


if __name__ == "__main__":
    sys.exit(main())
