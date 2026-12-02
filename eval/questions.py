"""The eval question set (brief: Question set): loading, validation and mechanical checks.

eval/questions.yaml holds 60 questions: 25 single, 15 compare, 10 numeric, 10 refuse; 40 tune
and 20 holdout, split once with a fixed seed. Every question starts ``verified: false`` and only
counts in reported metrics after the owner checks it against the real filing.

Each answerable question carries ``evidence``: the exact quote that answers it, with its ticker,
fiscal year and item. ``check`` confirms mechanically that every quote is really in the parsed
filing and every gold number is really in a quote, so the owner's check is confirming a quote,
not searching a 100-page report.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

QUESTIONS_PATH = Path(__file__).resolve().parent / "questions.yaml"
PARSED_DIR = Path(__file__).resolve().parents[1] / "data" / "parsed"
REFUSAL_REASONS = (
    "company_not_indexed",
    "year_not_indexed",
    "forward_looking",
    "investment_advice",
    "not_in_filings",
    "off_topic",
)
TYPE_COUNTS = {"single": 25, "compare": 15, "numeric": 10, "refuse": 10}
# Per type (tune, holdout): 40 tune / 20 holdout overall, each type split about 2:1.
SPLIT_COUNTS = {"single": (17, 8), "compare": (10, 5), "numeric": (7, 3), "refuse": (6, 4)}
SPLIT_SEED = 42


class Evidence(BaseModel):
    ticker: str
    fiscal_year: int
    item: str
    quote: str


class Question(BaseModel):
    id: str
    type: Literal["single", "compare", "numeric", "refuse"]
    split: Literal["tune", "holdout"] | None = None
    verified: bool = False
    question: str
    companies: list[str] = Field(default_factory=list)
    years: list[int] = Field(default_factory=list)
    gold_items: list[str] = Field(default_factory=list)
    must_contain_all: list[str] = Field(default_factory=list)
    must_contain_any: list[str] | dict[str, list[str]] = Field(default_factory=list)
    gold_numbers: list[str] = Field(default_factory=list)
    expected_refusal: str | None = None
    evidence: list[Evidence] = Field(default_factory=list)
    notes: str | None = None

    def gold_targets(self) -> set[tuple[str, int, str]]:
        """(ticker, fiscal_year, item) triples that count as a correct retrieval."""
        return {(e.ticker, e.fiscal_year, e.item) for e in self.evidence}

    def gold_filings(self) -> set[tuple[str, int]]:
        return {(e.ticker, e.fiscal_year) for e in self.evidence}


def load_questions(path: Path = QUESTIONS_PATH) -> list[Question]:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [Question(**q) for q in data["questions"]]


def _item_text(ticker: str, fiscal_year: int, item: str, parsed_dir: Path) -> str | None:
    for path in (parsed_dir / ticker).glob("*.json"):
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if parsed["fiscal_year"] == fiscal_year:
            found = parsed["items"].get(item)
            return found["text"] if found else None
    return None


def check(questions: list[Question], parsed_dir: Path = PARSED_DIR) -> list[str]:
    """Problems with the set; an empty list means every mechanical check passed."""
    problems: list[str] = []
    ids = [q.id for q in questions]
    for dup in {i for i in ids if ids.count(i) > 1}:
        problems.append(f"duplicate id {dup}")
    counts = {t: sum(q.type == t for q in questions) for t in TYPE_COUNTS}
    if counts != TYPE_COUNTS:
        problems.append(f"type counts {counts}, expected {TYPE_COUNTS}")
    for q in questions:
        where = f"{q.id}:"
        if q.type == "refuse":
            if q.expected_refusal not in REFUSAL_REASONS:
                problems.append(f"{where} expected_refusal {q.expected_refusal!r} is not a reason")
            continue
        if q.expected_refusal is not None:
            problems.append(f"{where} answerable question has an expected_refusal")
        if not q.evidence:
            problems.append(f"{where} no evidence")
        quotes = []
        for ev in q.evidence:
            text = _item_text(ev.ticker, ev.fiscal_year, ev.item, parsed_dir)
            if text is None:
                problems.append(f"{where} no Item {ev.item} for {ev.ticker} FY{ev.fiscal_year}")
            elif ev.quote not in text:
                problems.append(
                    f"{where} quote not found in {ev.ticker} FY{ev.fiscal_year} Item {ev.item}"
                )
            quotes.append(ev.quote)
        for number in q.gold_numbers:
            if not any(number in quote for quote in quotes):
                problems.append(f"{where} gold number {number!r} is not in its evidence")
        phrases = (
            {t: p for t, p in q.must_contain_any.items()}
            if isinstance(q.must_contain_any, dict)
            else {None: q.must_contain_any}
        )
        for ticker, wanted in phrases.items():
            pool = " ".join(e.quote for e in q.evidence if ticker in (None, e.ticker)).lower()
            others = " ".join(e.quote for e in q.evidence if ticker not in (None, e.ticker))
            for phrase in wanted:
                p = phrase.lower()
                if p not in pool:
                    problems.append(f"{where} phrase {phrase!r} is not in its evidence")
                if p in q.question.lower():
                    # a wrong answer that restates the question would pass
                    problems.append(f"{where} phrase {phrase!r} repeats the question")
                if ticker and p in others.lower():
                    # the other company's half of the answer would satisfy this company's check
                    problems.append(
                        f"{where} {ticker} phrase {phrase!r} is in another company's evidence"
                    )
        all_quotes = " ".join(quotes).lower()
        for phrase in q.must_contain_all:
            if phrase.lower() not in all_quotes:
                problems.append(f"{where} required phrase {phrase!r} is not in its evidence")
            if phrase.lower() in q.question.lower():
                problems.append(f"{where} required phrase {phrase!r} repeats the question")
        if q.type == "compare" and len(set(q.companies)) < 2:
            problems.append(f"{where} a comparison needs two companies")
        if q.type == "compare" and {e.ticker for e in q.evidence} != set(q.companies):
            problems.append(f"{where} needs evidence for every compared company")
        if q.type == "numeric" and not q.gold_numbers:
            problems.append(f"{where} numeric question without gold_numbers")
    return problems
