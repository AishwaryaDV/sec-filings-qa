"""Answer metrics (brief: Metrics), computed from saved answers; no model needed.

- Answer correctness: an answerable question answered (not refused) whose answer contains every
  must_contain_all phrase and one must_contain_any phrase (for a comparison, one per company, in
  that company's column) and, for a numeric question, every gold number.
- Numeric exact match: every gold number appears in the answer, normalised ("$1.9 billion" =
  "$1,900 million", "2.6%" = "2.6 percent").
- Refusal accuracy: refusal questions refused with the right reason, others not refused.
- Unsupported-number rate: share of answers that reached the model and failed the number check
  at least once (the retry may have fixed it).
- Latency and tokens: mean and 95th percentile.
Each is also reported by question type.
"""

from __future__ import annotations

import math
import re
from typing import Any

from eval.questions import Question
from secqa.numbers import extract_numbers, normalise_text, same_number


def phrase_present(phrase: str, text: str) -> bool:
    """Case-, accent- and "%"-insensitive; a phrase with figures also matches the same values
    written differently ("$32.2 billion" in "$32,200 million")."""
    p, t = normalise_text(phrase), normalise_text(text)
    if p in t:
        return True
    wanted = extract_numbers(phrase)
    if not wanted:
        return False
    have = [m.value for m in extract_numbers(text)]
    if not all(any(same_number(w.value, h) for h in have) for w in wanted):
        return False
    words = re.findall(r"[a-z]{3,}", re.sub(r"\b(thousand|million|billion|percent)\b", "", p))
    return all(re.search(rf"\b{w}", t) for w in words)


def answer_texts(record: dict[str, Any]) -> tuple[str, dict[str, str]]:
    """(the whole answer, each company's column) from a saved response."""
    r = record["response"]
    if record["kind"] == "compare":
        columns: dict[str, list[str]] = {}
        for row in r.get("rows", []):
            for ticker, cell in row["cells"].items():
                columns.setdefault(ticker, []).append(cell["text"])
        cells = [t for texts in columns.values() for t in texts]
        whole = "\n".join([r.get("summary", ""), *cells])
        return whole, {t: "\n".join(texts) for t, texts in columns.items()}
    return r.get("answer") or r.get("message", ""), {}


def score_answer(q: Question, record: dict[str, Any]) -> dict[str, Any]:
    refused = record["kind"] == "refusal"
    reason = record["response"].get("refusal_reason")
    if q.type == "refuse":
        return {"refusal_ok": refused and reason == q.expected_refusal}
    whole, columns = answer_texts(record)
    out: dict[str, Any] = {"refusal_ok": not refused}
    all_ok = all(phrase_present(p, whole) for p in q.must_contain_all)
    if isinstance(q.must_contain_any, dict):
        any_ok = all(
            any(phrase_present(p, columns.get(t, whole)) for p in phrases)
            for t, phrases in q.must_contain_any.items()
        )
    else:
        any_ok = not q.must_contain_any or any(phrase_present(p, whole) for p in q.must_contain_any)
    if q.gold_numbers:
        out["numeric_ok"] = not refused and all(phrase_present(n, whole) for n in q.gold_numbers)
    out["correct"] = not refused and all_ok and any_ok and out.get("numeric_ok", True)
    return out


def _mean(values: list[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]


def aggregate(records: list[dict[str, Any]]) -> dict[str, Any]:
    def share(rows: list[dict[str, Any]], key: str) -> float:
        return _mean([float(r[key]) for r in rows if key in r])

    modelled = [r for r in records if r["model_calls"] > 0]
    by_type = {}
    for qtype in ("single", "compare", "numeric", "refuse"):
        group = [r for r in records if r["type"] == qtype]
        if group:
            entry = {"n": len(group), "refusal_accuracy": share(group, "refusal_ok")}
            if qtype != "refuse":
                entry["correctness"] = share(group, "correct")
            by_type[qtype] = entry
    return {
        "questions": len(records),
        "answer_correctness": share(records, "correct"),
        "numeric_exact_match": share(records, "numeric_ok"),
        "refusal_accuracy": share(records, "refusal_ok"),
        "unsupported_number_rate": _mean([float(r["unsupported_number"]) for r in modelled]),
        "retried": sum(r["attempts"] > 1 for r in records),
        "model_calls": sum(r["model_calls"] for r in records),
        "latency_ms": {
            "mean": _mean([r["latency_ms"] for r in modelled]),
            "p95": _p95([r["latency_ms"] for r in modelled]),
        },
        "tokens": {
            "mean": _mean([r["input_tokens"] + r["output_tokens"] for r in modelled]),
            "p95": _p95([r["input_tokens"] + r["output_tokens"] for r in modelled]),
        },
        "by_type": by_type,
    }
