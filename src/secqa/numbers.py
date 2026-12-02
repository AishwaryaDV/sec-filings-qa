"""Find the numbers in a text and normalise them, for the number check (brief: Validation 4).

``extract_numbers`` finds dollar amounts, percentages and plain numbers, including scale words
("$1.9 billion", "306,000", "2.6 percent", "41%"), and turns each into a decimal value in base
units ("$1.9 billion" -> 1900000000). It skips what is not a figure: four-digit years, citation
markers such as [1] or [E2], list numbers at the start of a line, and digits inside a word or code
("10-K", "GLP-1", "Item 1A", "Q4", "E1").

Two numbers match when their values are equal ignoring sign (filings print losses as "(5,076)"
or "negative 131.8%"), so "$1,900 million" matches "$1.9 billion".
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal

from pydantic import BaseModel

SCALES = {
    "thousand": Decimal(10) ** 3,
    "k": Decimal(10) ** 3,
    "million": Decimal(10) ** 6,
    "mn": Decimal(10) ** 6,
    "m": Decimal(10) ** 6,
    "billion": Decimal(10) ** 9,
    "bn": Decimal(10) ** 9,
    "b": Decimal(10) ** 9,
    "trillion": Decimal(10) ** 12,
}

NUMBER = re.compile(
    r"""
    (?P<dollar>\$\s?)?
    (?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)
    (?:\s?(?P<pct>%|percent\b|per\ cent\b|percentage\ points?\b))?
    (?:\s?(?P<scale>thousand|million|billion|trillion|mn|bn)\b|(?P<abbr>[kKmMbB])\b)?
    """,
    re.VERBOSE | re.IGNORECASE,
)
MONTH_BEFORE = re.compile(
    r"\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+$", re.IGNORECASE
)
CITATION = re.compile(r"\[(?:E)?\d+(?:\s*,\s*(?:E)?\d+)*\]")
LIST_NUMBER = re.compile(r"^\s*\d+[.)]\s", re.MULTILINE)


class Mention(BaseModel):
    raw: str
    value: Decimal
    percent: bool
    scaled: bool  # written with a dollar sign, a scale word or a percent sign
    start: int
    table_scales: tuple[Decimal, ...] = (Decimal(1),)  # see evidence_figures


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = CITATION.sub(lambda m: " " * len(m.group(0)), text)
    return LIST_NUMBER.sub(lambda m: " " * len(m.group(0)), text)


def extract_numbers(text: str) -> list[Mention]:
    clean = _clean(text)
    found = []
    for m in NUMBER.finditer(clean):
        before = clean[m.start() - 1] if m.start() else " "
        after = clean[m.end()] if m.end() < len(clean) else " "
        if before.isalpha() or before in "-_/" or after.isalpha() or after == "-":
            continue  # part of a word or code: 10-K, GLP-1, Q4, E1, 1A
        if m.group("abbr") and m.group("abbr").lower() != "k" and not m.group("dollar"):
            continue  # "1B", "7A": an item number, not a billion
        num = Decimal(m.group("num").replace(",", ""))
        has_unit = m.group("dollar") or m.group("pct") or m.group("scale") or m.group("abbr")
        if not has_unit and re.fullmatch(r"(19|20)\d{2}", m.group("num")):
            continue  # a year
        if not has_unit and MONTH_BEFORE.search(clean[max(0, m.start() - 12) : m.start()]):
            continue  # a day of the month: "December 31"
        scale = (m.group("scale") or m.group("abbr") or "").lower()
        value = num * SCALES.get(scale, Decimal(1))
        found.append(
            Mention(
                raw=m.group(0).strip(),
                value=value,
                percent=bool(m.group("pct")),
                scaled=bool(has_unit),
                start=m.start(),
            )
        )
    return found


def same_number(a: Decimal, b: Decimal) -> bool:
    return abs(a) == abs(b)


DECLARED_UNIT = re.compile(r"\bin\s+(thousands|millions|billions)\b", re.IGNORECASE)
UNIT_SCALES = {
    "thousands": SCALES["thousand"],
    "millions": SCALES["million"],
    "billions": SCALES["billion"],
}


def evidence_figures(text: str) -> list[Mention]:
    """The figures in an evidence chunk. A bare figure may carry its table's unit: the unit the
    chunk declares ("in thousands"), or else millions, the usual 10-K table unit (a long table
    is often split from its "(Dollars in millions)" header). One unit only, never every scale,
    so an answer 1,000 times off ("$4,235 billion" for a table's 4,235) is still caught."""
    declared = {UNIT_SCALES[m.group(1).lower()] for m in DECLARED_UNIT.finditer(text)}
    scales = (Decimal(1), *sorted(declared or {SCALES["million"]}))
    return [
        m if m.scaled else m.model_copy(update={"table_scales": scales})
        for m in extract_numbers(text)
    ]


def supported_by(figure: Decimal, source: Mention) -> bool:
    """Whether a figure in an answer is the source figure (see evidence_figures)."""
    if source.scaled:
        return same_number(figure, source.value)
    return any(same_number(figure, source.value * s) for s in source.table_scales)


def rounds_to(answer: Decimal, exact: Decimal) -> bool:
    """True when ``answer`` is ``exact`` rounded to the answer's own decimal places."""
    places = max(-int(answer.as_tuple().exponent), 0)
    return abs(exact).quantize(Decimal(1).scaleb(-places)) == abs(answer)


def normalise_text(text: str) -> str:
    """Lower case, accents removed, "percent" as "%": for matching expected phrases."""
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).lower()
    text = re.sub(r"\s?(percent|per cent)\b", "%", text)
    return re.sub(r"\s+", " ", text)
