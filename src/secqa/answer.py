"""Answers: one model call over the retrieved evidence, then validation in code (brief: Answers).

``answer_question`` is the whole pipeline:
1. ``understand()``; a refusal decided there returns now, with no model call.
2. ``retrieve()``: evidence per (company, year) target; no evidence -> not_in_filings.
3. One model call with prompts/answer.md, the evidence as [E1], [E2]... and the JSON schema for a
   single answer or a comparison. The model may call ``calculate`` (calc.py) for arithmetic.
4. Validation, in the brief's order: the JSON parses and matches the schema; every cited
   evidence number is one that was retrieved; a single answer has a citation, every comparison
   cell has one and every company has a column; every number in a statement appears in a chunk
   that statement cites, or is a calculator result (otherwise ``unsupported_number``).
5. On a failure, one retry with the errors added; a second failure returns a not_in_filings
   refusal and the failure is logged with the evidence ids.

The model cites evidence numbers; code maps them to chunk ids, so the response sent on carries
chunk ids (the brief's contract) and a cited id can only be one that was retrieved. Refusal
sentences are written here, never by the model.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from secqa import retrieve as retrieval
from secqa.calc import CALCULATE_TOOL, CalcError, Calculation, calculate
from secqa.companies import Company, load_companies
from secqa.config import RetrievalConfig
from secqa.llm_client import CacheMiss, LLMClient, QuotaExceeded, SchemaViolation
from secqa.numbers import evidence_figures, extract_numbers, rounds_to, supported_by
from secqa.retrieve import Evidence
from secqa.understand import Catalog, Query, understand

logger = logging.getLogger("secqa.answer")

PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "answer.md"
MAX_TOOL_ROUNDS = 3
REASONS = [
    "company_not_indexed",
    "year_not_indexed",
    "forward_looking",
    "investment_advice",
    "not_in_filings",
    "off_topic",
]
REFUSAL_TEXT = {
    "company_not_indexed": "I only have these companies: {companies}.",
    "year_not_indexed": "For that company I have these fiscal years: {years}.",
    "forward_looking": (
        "I can't predict future results. I can tell you what the filings say about outlook "
        "and risks."
    ),
    "investment_advice": (
        "I can't give investment advice. I can summarise what the filings say about the company."
    ),
    "not_in_filings": "The sections I searched don't contain an answer to that.",
    "off_topic": "I answer questions about the indexed companies' annual reports.",
}
MARKER = re.compile(r"\[E?(\d{1,2})\]")  # [1] or [E1]; "[2023]" is a year, not a citation
MARKER_GROUP = re.compile(r"(?:\s*\[E?\d{1,2}\])+")


def prompt_text() -> str:
    return PROMPT_PATH.read_text(encoding="utf-8")


def prompt_hash() -> str:
    return hashlib.sha256(prompt_text().encode()).hexdigest()[:12]


# --- contracts ------------------------------------------------------------------------------

_REASON_OR_NULL = {"anyOf": [{"type": "string", "enum": REASONS}, {"type": "null"}]}


def single_schema() -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "answerable": {"type": "boolean"},
            "answer": {"type": "string"},
            "citations": {"type": "array", "items": {"type": "integer"}},
            "refusal_reason": _REASON_OR_NULL,
        },
        "required": ["answerable", "answer", "citations", "refusal_reason"],
        "additionalProperties": False,
    }


def compare_schema(tickers: list[str]) -> dict[str, Any]:
    cell = {
        "type": "object",
        "properties": {
            "text": {"type": "string"},
            "evidence": {"type": "array", "items": {"type": "integer"}},
        },
        "required": ["text", "evidence"],
        "additionalProperties": False,
    }
    row = {
        "type": "object",
        "properties": {
            "topic": {"type": "string"},
            "cells": {
                "type": "object",
                "properties": {t: cell for t in tickers},
                "required": list(tickers),
                "additionalProperties": False,
            },
        },
        "required": ["topic", "cells"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {
            "answerable": {"type": "boolean"},
            "summary": {"type": "string"},
            "rows": {"type": "array", "items": row},
            "refusal_reason": _REASON_OR_NULL,
        },
        "required": ["answerable", "summary", "rows", "refusal_reason"],
        "additionalProperties": False,
    }


class AnswerResult(BaseModel):
    """Everything about one answer: what the API sends, the eval scores and the answers table
    stores."""

    question: str
    query: Query
    evidence: list[Evidence] = Field(default_factory=list)
    kind: Literal["single", "compare", "refusal"]
    response: dict[str, Any]  # the final JSON, with chunk ids
    refusal_reason: str | None = None
    calculations: list[Calculation] = Field(default_factory=list)
    errors: list[list[str]] = Field(default_factory=list)  # validation errors per attempt
    unsupported_number: bool = False  # any attempt failed the number check
    attempts: int = 0
    model_calls: int = 0
    latency_ms: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    backend: str | None = None
    model: str | None = None
    prompt_hash: str = Field(default_factory=prompt_hash)

    @property
    def failed_validation(self) -> bool:
        """Refused because both attempts failed the checks: possibly a one-off, so it is
        stored for review but never served again for the same question."""
        return self.kind == "refusal" and len(self.errors) == 2 and all(self.errors)

    def answer_text(self) -> str:
        """All answer text, for scoring: the answer, or the summary plus every cell."""
        r = self.response
        if self.kind == "compare":
            cells = [c["text"] for row in r.get("rows", []) for c in row["cells"].values()]
            return "\n".join([r.get("summary", ""), *cells])
        return r.get("answer") or r.get("message", "")

    def company_text(self, ticker: str) -> str:
        """One company's column of a comparison (its cells), for per-company scoring."""
        rows = self.response.get("rows", [])
        return "\n".join(row["cells"][ticker]["text"] for row in rows if ticker in row["cells"])


# --- refusals -------------------------------------------------------------------------------


def refusal(
    question: str,
    query: Query,
    reason: str,
    catalog: Catalog,
    companies: list[Company],
    evidence: list[Evidence] | None = None,
    **extra: Any,
) -> AnswerResult:
    names = ", ".join(c.aliases[0] for c in companies)
    years = "; ".join(
        f"{c.aliases[0]}: "
        + ", ".join(f"FY{y}" for y in sorted(f.fiscal_year for f in catalog[c.ticker]))
        for c in companies
        if c.ticker in query.companies and c.ticker in catalog
    )
    message = REFUSAL_TEXT[reason].format(companies=names, years=years or "none")
    response = {"answerable": False, "refusal_reason": reason, "message": message}
    if reason == "not_in_filings" and evidence:
        response["searched"] = sorted({e.label for e in evidence})
    return AnswerResult(
        question=question,
        query=query,
        evidence=evidence or [],
        kind="refusal",
        response=response,
        refusal_reason=reason,
        **extra,
    )


# --- validation -----------------------------------------------------------------------------


def _statements(text: str) -> list[tuple[str, list[int]]]:
    """Split answer text into statements, each ending at its citation markers."""
    out, last = [], 0
    for m in MARKER_GROUP.finditer(text):
        out.append((text[last : m.start()], [int(n) for n in MARKER.findall(m.group(0))]))
        last = m.end()
    if text[last:].strip():
        out.append((text[last:], []))
    return out


def check_numbers(
    statements: list[tuple[str, list[int]]],
    evidence: list[Evidence],
    calculations: list[Calculation],
    declared: list[int] | None = None,
) -> list[str]:
    """unsupported_number errors: a figure not in a chunk its statement cites, and not a
    calculator result. A statement without markers is checked against ``declared``, the
    evidence the answer lists in its citations field."""
    errors = []
    for text, marked in statements:
        cited = marked or list(declared or [])
        pool = [
            m
            for n in cited
            if 1 <= n <= len(evidence)
            for m in evidence_figures(evidence[n - 1].text)
        ]
        for m in extract_numbers(text):
            if any(supported_by(m.value, source) for source in pool):
                continue
            if any(rounds_to(m.value, c.result) for c in calculations):
                continue
            if cited:
                where = "evidence " + ", ".join(f"[{n}]" for n in cited)
                errors.append(
                    f"unsupported_number: '{m.raw}' is not in {where}, which that sentence cites; "
                    "quote figures exactly as the evidence writes them and cite where they appear"
                )
            else:
                errors.append(
                    f"unsupported_number: '{m.raw}' is in a sentence with no citation; end each "
                    "sentence that states a figure with the [n] of the evidence it comes from"
                )
    return errors


def check_calculations(calculations: list[Calculation], evidence: list[Evidence]) -> list[str]:
    """Calculator inputs must be figures from the evidence (in any unit scale)."""
    pool = [m for e in evidence for m in evidence_figures(e.text)]
    errors = []
    for c in calculations:
        for value in (c.a, c.b):
            scaled = [value * 10**k for k in (0, 3, 6, 9)]
            if not any(supported_by(s, source) for s in scaled for source in pool):
                errors.append(f"unsupported_number: calculate input {value} is not in the evidence")
    return errors


def validate_single(
    data: dict[str, Any], evidence: list[Evidence], calculations: list[Calculation]
) -> list[str]:
    n = len(evidence)
    cited = set(data["citations"]) | {int(x) for x in MARKER.findall(data["answer"])}
    errors = [
        f"evidence [{c}] was not retrieved (there are {n})"
        for c in sorted(cited)
        if not 1 <= c <= n
    ]
    if not data["answerable"]:
        return errors
    if not cited:
        errors.append("an answerable answer needs at least one citation")
    errors += check_numbers(_statements(data["answer"]), evidence, calculations, sorted(cited))
    return errors + check_calculations(calculations, evidence)


def validate_compare(
    data: dict[str, Any],
    evidence: list[Evidence],
    calculations: list[Calculation],
    tickers: list[str],
) -> list[str]:
    n = len(evidence)
    errors: list[str] = []
    if not data["answerable"]:
        return errors
    if not data["rows"]:
        errors.append("a comparison needs at least one row")
    all_cited: set[int] = set()
    for row in data["rows"]:
        for t in tickers:
            cell = row["cells"].get(t)
            if cell is None:
                errors.append(f"row '{row['topic']}' has no column for {t}")
                continue
            cited = set(cell["evidence"]) | {int(x) for x in MARKER.findall(cell["text"])}
            all_cited |= cited
            bad = [c for c in sorted(cited) if not 1 <= c <= n]
            errors += [f"evidence [{c}] was not retrieved (there are {n})" for c in bad]
            if not cited:
                errors.append(f"row '{row['topic']}', {t}: a cell needs at least one citation")
            elif any(1 <= c <= n and evidence[c - 1].ticker != t for c in cited):
                errors.append(f"row '{row['topic']}', {t}: cites another company's evidence")
            errors += check_numbers([(cell["text"], sorted(cited))], evidence, calculations)
    errors += check_numbers([(data["summary"], sorted(all_cited))], evidence, calculations)
    return errors + check_calculations(calculations, evidence)


# --- the model call -------------------------------------------------------------------------


def format_evidence(evidence: list[Evidence]) -> str:
    return "\n\n".join(f"[E{i}] {e.text}" for i, e in enumerate(evidence, 1))


def user_message(
    question: str, query: Query, evidence: list[Evidence], names: dict[str, str]
) -> str:
    lines = [f"Question: {question}", f"Understood as: {query.understanding_line()}"]
    if query.intent == "compare" and len(query.companies) > 1:
        columns = ", ".join(f"{t} ({names[t]})" for t in query.companies)
        lines.append(f"Answer as a comparison with one column per company: {columns}.")
    lines += ["", "Evidence:", "", format_evidence(evidence)]
    return "\n".join(lines)


class _Call(BaseModel):
    data: dict[str, Any] | None = None
    raw: str | None = None
    error: str | None = None


def _run_model(
    llm: LLMClient,
    messages: list[dict[str, Any]],
    schema: dict[str, Any],
    calculations: list[Calculation],
    stats: dict[str, Any],
) -> _Call:
    """One answer attempt: the model, any calculate rounds, then the final JSON."""
    for _ in range(MAX_TOOL_ROUNDS + 1):
        try:
            result = llm.generate(messages, tools=[CALCULATE_TOOL], response_schema=schema)
        except SchemaViolation as exc:
            stats["model_calls"] += 1
            return _Call(error=f"the JSON did not match the schema: {exc}")
        stats["model_calls"] += 1
        stats["latency_ms"] += result.latency_ms
        stats["input_tokens"] += result.usage.input_tokens
        stats["output_tokens"] += result.usage.output_tokens
        stats["backend"], stats["model"] = result.backend, result.model
        if not result.tool_calls:
            try:
                return _Call(data=json.loads(result.text or ""), raw=result.text)
            except json.JSONDecodeError as exc:
                return _Call(raw=result.text, error=f"the reply was not JSON: {exc}")
        blocks: list[dict[str, Any]] = (
            [{"type": "text", "text": result.text}] if result.text else []
        )
        outputs = []
        for call in result.tool_calls:
            block = {"type": "tool_use", "id": call.id, "name": call.name, "input": call.arguments}
            if call.signature:
                block["signature"] = call.signature
            blocks.append(block)
            try:
                if call.name != "calculate":
                    raise CalcError(f"unknown tool {call.name!r}")
                calc = calculate(**call.arguments)
                calculations.append(calc)
                content = json.dumps({"result": str(calc.result), "formula": calc.formula})
            except (CalcError, TypeError) as exc:
                content = json.dumps({"error": str(exc)})
            outputs.append({"type": "tool_result", "tool_use_id": call.id, "content": content})
        messages = [*messages, {"role": "assistant", "content": blocks}]
        messages.append({"role": "user", "content": outputs})
    return _Call(error="too many calculate rounds without a final answer")


def generate_answer(
    llm: LLMClient,
    question: str,
    query: Query,
    evidence: list[Evidence],
    catalog: Catalog,
    companies: list[Company],
) -> AnswerResult:
    names = {c.ticker: c.aliases[0] for c in companies}
    is_compare = query.intent == "compare" and len(query.companies) > 1
    schema = compare_schema(query.companies) if is_compare else single_schema()
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": prompt_text()},
        {"role": "user", "content": user_message(question, query, evidence, names)},
    ]
    stats: dict[str, Any] = dict(model_calls=0, latency_ms=0, input_tokens=0, output_tokens=0)
    errors: list[list[str]] = []
    for attempt in (1, 2):
        calculations: list[Calculation] = []
        call = _run_model(llm, messages, schema, calculations, stats)
        if call.error:
            problems = [call.error]
        elif is_compare:
            problems = validate_compare(call.data, evidence, calculations, query.companies)
        else:
            problems = validate_single(call.data, evidence, calculations)
        errors.append(problems)
        if not problems:
            return _accepted(
                question,
                query,
                evidence,
                call.data,
                calculations,
                is_compare,
                errors,
                attempt,
                stats,
            )
        if attempt == 1:  # one retry, with what went wrong
            feedback = {
                "role": "user",
                "content": "Your answer failed these checks:\n- "
                + "\n- ".join(problems)
                + "\nFix them and return the JSON again.",
            }
            # A reply rejected before it reached us (schema violation, too many calculator
            # rounds) has no text; an empty assistant turn is rejected by the Anthropic API.
            replied = [{"role": "assistant", "content": call.raw}] if call.raw else []
            messages = [*messages, *replied, feedback]
    logger.warning(
        "answer failed validation twice; evidence ids %s; errors %s",
        [e.chunk_id for e in evidence],
        errors,
    )
    return refusal(
        question,
        query,
        "not_in_filings",
        catalog,
        companies,
        evidence,
        errors=errors,
        unsupported_number=any(e.startswith("unsupported_number") for es in errors for e in es),
        attempts=2,
        prompt_hash=prompt_hash(),
        **stats,
    )


def _accepted(question, query, evidence, data, calculations, is_compare, errors, attempt, stats):
    ids = [e.chunk_id for e in evidence]
    unsupported = any(e.startswith("unsupported_number") for es in errors for e in es)
    common = dict(
        question=question,
        query=query,
        evidence=evidence,
        calculations=calculations,
        errors=errors,
        unsupported_number=unsupported,
        attempts=attempt,
        **stats,
    )
    if not data["answerable"]:
        reason = data["refusal_reason"] or "not_in_filings"
        extra = {k: v for k, v in common.items() if k not in ("question", "query", "evidence")}
        return refusal(question, query, reason, {}, [], evidence, **extra)
    calcs = [
        {"op": c.op, "a": str(c.a), "b": str(c.b), "result": str(c.result), "formula": c.formula}
        for c in calculations
    ]
    if is_compare:
        response = {
            "answerable": True,
            "summary": data["summary"],
            "rows": [
                {
                    "topic": row["topic"],
                    "cells": {
                        t: {
                            "text": cell["text"],
                            "chunk_ids": [
                                ids[n - 1]
                                for n in sorted(
                                    set(cell["evidence"])
                                    | {int(x) for x in MARKER.findall(cell["text"])}
                                )
                            ],
                        }
                        for t, cell in row["cells"].items()
                    },
                }
                for row in data["rows"]
            ],
            "refusal_reason": None,
            "calculations": calcs,
        }
        return AnswerResult(kind="compare", response=response, **common)
    cited = sorted(set(data["citations"]) | {int(x) for x in MARKER.findall(data["answer"])})
    response = {
        "answerable": True,
        "answer": data["answer"],
        "citations": [{"n": n, "chunk_id": ids[n - 1]} for n in cited],
        "refusal_reason": None,
        "calculations": calcs,
    }
    return AnswerResult(kind="single", response=response, **common)


# --- the pipeline ---------------------------------------------------------------------------


def model_fallback(llm: LLMClient, companies: list[Company]):
    """understand()'s fallback: ask the model which indexed companies a question is about.
    Used only when plain code found no company and no refusal; cached and budgeted like any
    other call, and logged."""
    listing = "\n".join(f"{c.ticker}: {c.name} ({', '.join(c.aliases)})" for c in companies)
    schema = {
        "type": "object",
        "properties": {
            "companies": {
                "type": "array",
                "items": {"type": "string", "enum": [c.ticker for c in companies]},
            }
        },
        "required": ["companies"],
        "additionalProperties": False,
    }

    def fallback(question: str) -> Query | None:
        logger.info("understanding fallback used for %r", question)
        messages = [
            {
                "role": "system",
                "content": "Which of these companies is the question about? Answer with their "
                "tickers, or an empty list if none.\n" + listing,
            },
            {"role": "user", "content": question},
        ]
        try:
            result = llm.generate(messages, response_schema=schema)
            return Query(companies=json.loads(result.text or "{}").get("companies", []))
        except (CacheMiss, QuotaExceeded):
            raise  # a replay miss or an empty budget must stop the run, not be swallowed
        except Exception:
            logger.exception("understanding fallback failed")
            return None

    return fallback


def answer_question(
    question: str,
    conn,
    embedder,
    llm: LLMClient,
    catalog: Catalog,
    settings: RetrievalConfig | None = None,
    companies: list[Company] | None = None,
    use_fallback: bool = True,
    chosen_companies: list[str] | None = None,
    chosen_years: list[int] | None = None,
) -> AnswerResult:
    started = time.monotonic()
    companies = companies or load_companies()
    query = understand(
        question,
        catalog,
        companies,
        fallback=model_fallback(llm, companies) if use_fallback else None,
        chosen_companies=chosen_companies,
        chosen_years=chosen_years,
    )
    if query.refuse:
        return refusal(question, query, query.refuse, catalog, companies)
    if not query.targets:  # no company even after the fallback
        return refusal(question, query, "not_in_filings", catalog, companies)
    found = retrieval.retrieve(conn, query, question, embedder.embed_query(question), settings)
    if not found.evidence:
        return refusal(question, query, "not_in_filings", catalog, companies)
    result = generate_answer(llm, question, query, found.evidence, catalog, companies)
    result.latency_ms = max(result.latency_ms, int((time.monotonic() - started) * 1000))
    return result
