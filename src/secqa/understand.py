"""Question understanding in plain code, no model call (brief: Question understanding).

``understand(question, catalog)`` turns a question into a ``Query``: which companies, which
filings, which sections, what kind of question, and whether to refuse before any model call.

- Companies: names, aliases and tickers from companies.yaml, matched on word boundaries.
  Aliases that are ordinary words (Apple, Target, Ford) count only when capitalised or next to
  a cue ("Inc", "stock", "10-K", a possessive): "What is Target's market?" counts, "the target
  market" does not.
- Years: "fiscal 2024" / "FY2024" / "2024" pick that fiscal year; "latest", "this year" pick the
  newest filing; "last year" the second newest; "both years" both; nothing means the newest.
- Sections: words such as "risk" or "lawsuit" hint at items (risk -> 1A); no hint, no filter.
- Refusals decided here, from one list of patterns: investment advice, forecasts, a company that
  is not indexed, a year that is not indexed (listing what is), and off-topic questions.

The ``catalog`` lists each company's indexed filings (newest first); ``load_catalog`` reads it
from the filings table. ``fallback`` is the optional model call for questions where no company
was found and no refusal matched; it is injected so this module never calls a model itself.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from typing import Literal

from pydantic import BaseModel, Field

from secqa.companies import Company, load_companies

RefusalReason = Literal[
    "company_not_indexed",
    "year_not_indexed",
    "forward_looking",
    "investment_advice",
    "not_in_filings",
    "off_topic",
]


class FilingInfo(BaseModel):
    ticker: str
    company: str
    fiscal_year: int
    period_end: date
    url: str


Catalog = dict[str, list[FilingInfo]]  # ticker -> indexed filings, newest first


class Query(BaseModel):
    companies: list[str] = Field(default_factory=list)  # tickers, in question order
    years: list[int] = Field(default_factory=list)  # fiscal years asked for; empty = latest
    items: list[str] = Field(default_factory=list)  # item hints, e.g. ["1A"]
    intent: Literal["single", "compare", "numeric", "other"] = "single"
    refuse: RefusalReason | None = None
    targets: list[tuple[str, int]] = Field(default_factory=list)  # (ticker, fiscal_year)
    notes: list[str] = Field(default_factory=list)  # what was detected, for the understanding line
    used_fallback: bool = False

    def understanding_line(self) -> str:
        return " · ".join(self.notes)


# --- patterns (one list each, every entry tested) ------------------------------------------

# Aliases that are also ordinary English words.
ORDINARY_WORD_ALIASES = {"apple", "target", "ford", "coke"}
# Words next to an ordinary-word alias that show it means the company.
COMPANY_CUES = (
    r"inc\.?",
    r"corp\.?",
    r"corporation",
    r"company",
    r"stock",
    r"shares",
    r"10-k",
    r"annual report",
    r"filings?",
    r"'s",
)
# A ticker on its own: only multi-letter tickers in capitals ("F" alone is too common).
MIN_TICKER_LEN = 2

ADVICE_PATTERNS = (
    r"\bshould i (buy|sell|hold|invest|short)\b",
    r"\b(good|great|bad) (stock|investment|buy)\b",
    r"\bbetter investment\b",
    r"\bworth (buying|investing)\b",
    r"\bbuy or sell\b",
    r"\binvest in\b",
)
FORECAST_PATTERNS = (
    r"\bforecast",
    r"\bpredict",
    r"\bprice target\b",
    r"\bexpected to be worth\b",
    r"\bwill\b.*\bnext (year|quarter)\b",
    r"\bnext (year|quarter)'s\b",
)
# A capitalised name with a corporate suffix or "stock": looks like a company.
COMPANY_SHAPE = re.compile(
    r"\b((?:[A-Z][\w&.-]*\s){0,3}[A-Z][\w&.-]*)\s+(?:Inc|Corp|Corporation|Co|Company|Holdings|"
    r"Wholesale|stock|shares)\b"
)
# A capitalised possessive ("Tesla's"): a company only if no indexed company was found.
POSSESSIVE_SHAPE = re.compile(r"\b([A-Z][a-zA-Z]+)'s\b")
LISTED_WITH = re.compile(r"(?:\band|\bor|\bvs\.?|\bversus|\bwith|,)\s*$", re.IGNORECASE)
NOT_COMPANY_WORDS = {
    "what", "that", "it", "who", "where", "there", "here", "today", "let", "he", "she",
    "this", "how", "which", "when", "why", "department", "court", "government", "america",
    "u.s", "us", "world", "nasdaq", "nyse", "sec", "irs", "ftc", "doj", "fy", "fiscal",
}  # fmt: skip

# Capitalised words that start a question rather than a company name.
LEADING_WORDS = NOT_COMPANY_WORDS | {"compare", "tell", "show", "is", "does", "did", "do", "and"}

ITEM_HINTS: tuple[tuple[str, str], ...] = (
    (r"\brisks?\b|\bthreats?\b|\bexposure\b", "1A"),
    (
        r"\bcompetition\b|\bcompetitors?\b|\bcompete\b|\bcompetitive\b|\bstrategy\b|"
        r"\bbusiness model\b|"
        r"\bsegments?\b|\bemployees?\b|\bworkforce\b|\bheadcount\b",
        "1",
    ),
    (
        r"\brevenues?\b|\bsales\b|\bgrowth\b|\bmargins?\b|\bprofits?\b|\bcosts?\b|"
        r"\bliquidity\b|\bcash flows?\b|\bresults\b|\boutlook\b|\bearnings\b",
        "7",
    ),
    (
        r"\binterest rates?\b|\bcurrenc(y|ies)\b|\bforeign exchange\b|\bcommodit(y|ies)\b|"
        r"\bmarket risk\b",
        "7A",
    ),
    (r"\blawsuits?\b|\blitigation\b|\blegal\b|\binvestigations?\b|\bsued\b|\bsuing\b", "3"),
    (r"\bcybersecurity\b|\bdata breach(es)?\b|\bsecurity incidents?\b", "1C"),
)
# Words that make a question about filings even when no company is named.
FILING_TOPIC = re.compile(
    r"\b10-k\b|\bannual report\b|\bfilings?\b|\bsec\b|\bfiscal\b|"
    + "|".join(p for p, _ in ITEM_HINTS),
    re.IGNORECASE,
)
COMPARE_WORDS = re.compile(
    r"\bcompare\b|\bcomparison\b|\bversus\b|\bvs\.?\b|\bdiffer\b|\bdifference between\b|\bboth\b",
    re.IGNORECASE,
)
NUMERIC_WORDS = re.compile(
    r"\bhow much\b|\bhow many\b|\bwhat was\b|\bpercent(age)?\b|%|\bgrowth rate\b|\bby how much\b",
    re.IGNORECASE,
)

LATEST_WORDS = re.compile(
    r"\blatest\b|\bmost recent\b|\bcurrent(ly)?\b|\bthis year\b|\bnow\b", re.IGNORECASE
)
PREVIOUS_WORDS = re.compile(r"\blast year\b|\bprevious year\b|\bprior year\b", re.IGNORECASE)
BOTH_WORDS = re.compile(r"\bboth years\b|\blast two years\b|\bover time\b", re.IGNORECASE)
YEAR = re.compile(r"\b(?:fy\s?|fiscal (?:year )?)?((?:19|20)\d{2})\b", re.IGNORECASE)
# "the 2025 restructuring plan" names a plan; the year is not the period asked about.
YEAR_AS_NAME = re.compile(
    r"^\s+(?:restructuring|plan|program|programme|notes|agreement|act|senior)\b", re.IGNORECASE
)


# --- detection ------------------------------------------------------------------------------


def _alias_hits(question: str, company: Company) -> list[int]:
    """Positions where the company is named."""
    hits = []
    for alias in sorted(company.aliases, key=len, reverse=True):
        ordinary = alias.lower() in ORDINARY_WORD_ALIASES
        flags = 0 if alias.isupper() else re.IGNORECASE
        for m in re.finditer(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", question, flags):
            text = m.group(0)
            if ordinary and not text[0].isupper():
                after = question[m.end() : m.end() + 20].lower()
                if not any(re.match(rf"\s*{cue}(?![\w])", after) for cue in COMPANY_CUES):
                    continue  # "the target market", "an apple a day"
            hits.append(m.start())
    ticker = company.ticker
    if len(ticker) >= MIN_TICKER_LEN:
        hits += [m.start() for m in re.finditer(rf"(?<![\w$]){ticker}(?!\w)", question)]
    hits += [m.start() for m in re.finditer(rf"\${ticker}\b|\({ticker}\)", question)]
    return hits


def find_companies(question: str, companies: list[Company]) -> list[str]:
    found = []
    for company in companies:
        hits = _alias_hits(question, company)
        if hits:
            found.append((min(hits), company.ticker))
    return [ticker for _, ticker in sorted(found)]


def _unindexed_company(question: str, companies: list[Company], found: list[str]) -> str | None:
    known = {a.lower() for c in companies for a in c.aliases} | {
        c.ticker.lower() for c in companies
    }

    def is_known(name: str) -> bool:
        words = name.lower().split()
        return any(" ".join(words[i:]) in known or words[i] in known for i in range(len(words)))

    for m in COMPANY_SHAPE.finditer(question):
        words = m.group(1).split()
        while words and words[0].lower() in LEADING_WORDS:
            words = words[1:]  # "Compare Costco Wholesale Corp" -> "Costco"
        name = " ".join(words)
        if not name:
            continue
        if name.lower() not in NOT_COMPANY_WORDS and not is_known(name):
            return name
    for m in POSSESSIVE_SHAPE.finditer(question):
        name = m.group(1)
        if name.lower() in NOT_COMPANY_WORDS or is_known(name):
            continue
        # Beside an indexed company, only a name listed with it counts ("Apple and Tesla's"),
        # not any capitalised possessive ("the Justice Department's lawsuit").
        if not found or LISTED_WITH.search(question[: m.start()]):
            return name
    return None


def find_items(question: str) -> list[str]:
    return [item for pattern, item in ITEM_HINTS if re.search(pattern, question, re.IGNORECASE)]


def find_years(question: str) -> tuple[list[int], str | None]:
    """Explicit fiscal years, and a relative word ("latest", "previous", "both") if any."""
    years = []
    for m in YEAR.finditer(question):
        if YEAR_AS_NAME.match(question[m.end() :]):
            continue
        years.append(int(m.group(1)))
    relative = None
    if BOTH_WORDS.search(question):
        relative = "both"
    elif PREVIOUS_WORDS.search(question):
        relative = "previous"
    elif LATEST_WORDS.search(question):
        relative = "latest"
    return sorted(set(years)), relative


def matches_any(patterns: tuple[str, ...], question: str) -> bool:
    return any(re.search(p, question, re.IGNORECASE) for p in patterns)


def _period(f: FilingInfo) -> str:
    return f"year ending {f.period_end:%b} {f.period_end.day} {f.period_end.year}"


def _short_name(company: Company) -> str:
    return company.aliases[0]


# --- the pipeline step ----------------------------------------------------------------------


def understand(
    question: str,
    catalog: Catalog,
    companies: list[Company] | None = None,
    fallback: Callable[[str], Query | None] | None = None,
    chosen_companies: list[str] | None = None,
    chosen_years: list[int] | None = None,
    chosen_period: Literal["latest", "previous", "both"] | None = None,
) -> Query:
    """``chosen_companies``, ``chosen_years`` and ``chosen_period`` come from the UI's filters
    and override what the question says; the understanding line says so. A period applies to
    each company's own filings, whose fiscal years can differ."""
    companies = companies or load_companies()
    by_ticker = {c.ticker: c for c in companies}
    q = Query()

    if matches_any(ADVICE_PATTERNS, question):
        q.refuse = "investment_advice"
        q.notes.append("Refused: investment advice")
        return q
    if matches_any(FORECAST_PATTERNS, question):
        q.refuse = "forward_looking"
        q.notes.append("Refused: asks for a prediction")
        return q

    q.companies = find_companies(question, companies)
    if chosen_companies:
        q.companies = [t for t in chosen_companies if t in by_ticker]
    stranger = _unindexed_company(question, companies, q.companies)
    if stranger:
        q.refuse = "company_not_indexed"
        names = ", ".join(_short_name(c) for c in companies)
        q.notes.append(f"Refused: {stranger} is not indexed (indexed: {names})")
        return q

    years, relative = find_years(question)
    if chosen_years:
        years, relative = sorted(set(chosen_years)), None
    elif chosen_period:
        years, relative = [], chosen_period
    newest = max((f.fiscal_year for fs in catalog.values() for f in fs), default=None)
    if newest and any(y > newest for y in years) and re.search(r"\bwill\b", question, re.I):
        q.refuse = "forward_looking"  # "What will Microsoft's revenue be in 2028?"
        q.notes.append("Refused: asks about a year that has not happened")
        return q

    q.items = find_items(question)
    if not q.companies:
        if not FILING_TOPIC.search(question):
            q.intent = "other"
            q.refuse = "off_topic"
            q.notes.append("Refused: not about the indexed filings")
            return q
        if fallback:
            guess = fallback(question)
            if guess is not None and guess.companies:
                q.companies = [t for t in guess.companies if t in by_ticker]
                q.used_fallback = True
                q.notes.append("Companies found by the model fallback")
        if not q.companies:
            q.intent = "other"
            q.notes.append("No company found")
            return q

    # Years -> (ticker, fiscal_year) targets, refusing a year a company does not have.
    for ticker in q.companies:
        filings = catalog.get(ticker, [])
        available = [f.fiscal_year for f in filings]
        if years:
            missing = [y for y in years if y not in available]
            if missing:
                q.refuse = "year_not_indexed"
                listed = ", ".join(f"FY{y}" for y in sorted(available))
                q.notes.append(
                    f"Refused: {_short_name(by_ticker[ticker])} FY{missing[0]} is not indexed "
                    f"(indexed: {listed})"
                )
                return q
            chosen = years
        elif relative == "both":
            chosen = available[:2]
        elif relative == "previous":
            chosen = available[1:2] or available[:1]
        else:
            chosen = available[:1]
        q.targets += [(ticker, y) for y in chosen]
    q.years = years or sorted({y for _, y in q.targets})

    if len(q.companies) > 1 or COMPARE_WORDS.search(question):
        q.intent = "compare"
    elif NUMERIC_WORDS.search(question):
        q.intent = "numeric"
    else:
        q.intent = "single"

    filings = {(f.ticker, f.fiscal_year): f for fs in catalog.values() for f in fs}
    q.notes.insert(0, "Companies: " + ", ".join(_short_name(by_ticker[t]) for t in q.companies))
    periods = [
        (f"{_short_name(by_ticker[t])} {_period(filings[(t, y)])}" if len(q.companies) > 1
         else _period(filings[(t, y)]))
        for t, y in q.targets
        if (t, y) in filings
    ]  # fmt: skip
    q.notes.insert(1, "Period: " + "; ".join(periods))
    q.notes.insert(2, "Sections: " + (", ".join(f"Item {i}" for i in q.items) or "any"))
    mode = {"compare": "comparison", "numeric": "figure", "single": "single company"}[q.intent]
    q.notes.insert(3, f"Mode: {mode}")
    if chosen_companies or chosen_years or chosen_period:
        q.notes.append("Filters chosen by you override the question")
    return q


def load_catalog(conn) -> Catalog:
    """Each company's indexed filings, newest first, from the filings table."""
    rows = conn.execute(
        """SELECT f.ticker, f.company, f.fiscal_year, f.period_end, f.url FROM filings f
           WHERE EXISTS (SELECT 1 FROM chunks c WHERE c.filing_id = f.id)
           ORDER BY f.ticker, f.fiscal_year DESC"""
    ).fetchall()
    catalog: Catalog = {}
    for ticker, company, fiscal_year, period_end, url in rows:
        catalog.setdefault(ticker, []).append(
            FilingInfo(
                ticker=ticker,
                company=company,
                fiscal_year=fiscal_year,
                period_end=period_end,
                url=url,
            )
        )
    return catalog
